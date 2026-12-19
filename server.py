"""04 · local-only image workbench. Run with the bundled Windows Python."""
from __future__ import annotations

import sys
def offline_guard(event,args):
    """Disallow non-loopback lookups and outgoing TCP from this Python process."""
    if event not in ("socket.connect","socket.getaddrinfo","socket.gethostbyname","socket.sendto"):
        return
    if event in ("socket.connect","socket.sendto"):
        address=args[1]
        host=address[0] if isinstance(address,tuple) else ""
    else:
        host=args[0]
    if host not in ("127.0.0.1","::1","localhost",None):
        raise PermissionError("本机离线运行，已拒绝对外网络请求。")

if __name__=="__main__":
    sys.addaudithook(offline_guard)

import argparse
import csv
import io
import json
import os
from contextlib import contextmanager
from pathlib import Path
import socket
import sqlite3
from time import perf_counter
import webbrowser

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
import uvicorn

from engine import Engine, request_key
from ingest import FIELDS, MAX_BODY, MAX_FILES, SOURCES
from rules import DEFAULT_THRESHOLD, VERSION
from store import Conflict, NotFound, Store
from pipeline import Models, DEFAULT_PROFILE, DEFAULT_FIGHT, validate_profile, PROFILES
from vision import ROOT, WeightError

WEB = ROOT / "web"
ASSETS = {"ui.js":"text/javascript","dialogs.js":"text/javascript","app.js":"text/javascript",
          "theme.css":"text/css","icon.svg":"image/svg+xml"}


def csv_bytes(rows):
    output=io.StringIO(newline="")
    writer=csv.writer(output)
    for row in rows:
        safe=[("'"+value if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")) else value)
              for value in row]
        writer.writerow(safe)
    return ("\ufeff"+output.getvalue()).encode("utf-8")


def export_rows(run):
    labels={"clear":"未触发","uncertain":"证据不足","quality":"画质不足","one":"仅单人",
            "empty":"未检出人","alert":"疑似提示","candidate":"单图候选"}
    yield ["批次","运行方式","请求编号","规则版本","规则阈值","图片来源","来源说明","组别","帧号","点位编号","点位名称",
           "时钟","时间","是否模拟","文件名","SHA256","人数","规则分","状态","判据","事件号","触发帧",
           "前图数","后图数","复核结论","复核备注","新推理","模型毫秒","单图处理毫秒","整批毫秒",
           "模型组合","fight阈值","fight峰值","fight有效框（原图xyxy和置信度）","图段","连续性","关联证据"]
    for f in run["frames"]:
        profile=run["snapshot"]["profile"]
        branch=f["vision"].get("fight")
        cut=run["snapshot"]["fight_threshold"] if branch else None
        linked=["%s/%+d"%(e["id"],e["slots"].index(f["idx"])-5)
                for e in run["events"] if f["idx"] in e["slots"]]
        events=[e for e in run["events"] if e["id"] in f["event_ids"]]
        for event in events or [None]:
            review=event["review"] if event else None
            yield [run["id"],run["mode"],f["request_id"],run["version"],f["decision"]["threshold"],SOURCES[run["source"]],
                   run["note"],f["sequence_id"],f["frame_id"],f["site_id"],f["site_name"],f["time_source"],f["captured_at"],
                   "是" if f["simulated"] else "否",f["name"],f["sha"],len(f["vision"]["people"]) if profile!="shared" else "",
                   f["decision"]["score"],labels[f["decision"]["status"]]," / ".join(f["decision"]["reasons"]),
                   event["id"] if event else "",run["frames"][event["k"]]["frame_id"] if event else "",
                   event["before"] if event else "",event["after"] if event else "",
                   review["decision"] if review else ("待复核" if event else ""),review["note"] if review else "",
                   "是" if f["timing"]["new_inference"] else "否",f["timing"]["vision"],f["timing"]["processing"],run["total_ms"],
                   profile,cut,branch["peak"] if branch else None,
                   json.dumps([d for d in branch["candidates"] if d["score"]>cut],ensure_ascii=False) if branch else "",
                   f["segment"],f["boundary"]," | ".join(linked)]


async def files_and_meta(request,allowed):
    if not request.headers.get("content-type","").lower().startswith("multipart/form-data"):
        raise ValueError("请以 multipart/form-data 上传图片。")
    data=[]
    params={}
    async with request.form(max_files=MAX_FILES+1,max_fields=8,max_part_size=2048) as form:
        for key,val in form.multi_items():
            if key=="files" and isinstance(val,UploadFile):
                content=await val.read()
                data.append((val.filename or "", content))
            elif key in allowed and isinstance(val,str) and key not in params:
                params[key]=val
            else:
                raise ValueError("输入含重复字段、额外标签或不支持的附件。仅允许图片与必要元数据。")
    if not data:
        raise ValueError("尚未选择静态图片。")
    return data,params


async def payload(request,keys):
    if int(request.headers.get("content-length","0"))>4096:
        raise ValueError("请求文本过长。")
    try:
        d=await request.json()
    except (ValueError,UnicodeDecodeError) as exc:
        raise ValueError("请发送正确的 JSON 对象。") from exc
    if not isinstance(d,dict) or set(d)-set(keys):
        raise ValueError("只允许本操作所需的参数。")
    return d


def make_app(folder,models):
    store=Store(folder)
    model=Models(models)
    engine=Engine(store,model)
    app=FastAPI(title="04 图片复核台",docs_url=None,redoc_url=None,openapi_url=None)
    app.state.engine=engine

    @app.middleware("http")
    async def local(request,call_next):
        host=request.headers.get("host","").lower()
        origin=request.headers.get("origin")
        if host.split(":")[0] not in ("127.0.0.1","localhost") or (
                origin and origin!=f"http://{host}") or request.headers.get("sec-fetch-site")=="cross-site":
            return JSONResponse({"error":"只接受本机同源请求。"},403)
        if request.method in ("POST","PUT","PATCH"):
            length=request.headers.get("content-length","")
            if not length.isdigit():
                return JSONResponse({"error":"需要明确的请求长度。"},411)
            if len(length)>10 or int(length)>MAX_BODY+512*1024:
                return JSONResponse({"error":"每批上传上限为 96 MB。"},413)
        response=await call_next(request)
        response.headers.update({
            "Cache-Control":"no-store",
            "X-Content-Type-Options":"nosniff",
            "Referrer-Policy":"no-referrer",
            "X-Frame-Options":"DENY",
            "Permissions-Policy":"camera=(), microphone=(), geolocation=(), payment=()",
            "Cross-Origin-Resource-Policy":"same-origin",
            "Content-Security-Policy":("default-src 'none'; script-src 'self'; connect-src 'self'; "
                                       "img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self'; "
                                       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")})
        return response

    @app.exception_handler(ValueError)
    async def invalid(_,exc):
        return JSONResponse({"error":str(exc)},409 if isinstance(exc,Conflict) else 400)

    @app.exception_handler(NotFound)
    async def absent(_,exc):
        return JSONResponse({"error":str(exc)},404)

    @app.exception_handler(WeightError)
    async def unavailable(_,exc):
        return JSONResponse({"error":str(exc)},503)

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    async def storage(_,exc):
        return JSONResponse({"error":"本机读取或写入失败。操作未完整保存，请检查数据目录权限及磁盘空间。"},507)

    @app.exception_handler(Exception)
    async def unexpected(_,exc):
        return JSONResponse({"error":"本次操作失败，结果未完整保存。请检查依赖及输入后重试。"},500)

    @app.get("/")
    def index():
        return FileResponse(WEB/"index.html",media_type="text/html")

    @app.get("/assets/{filename}")
    def asset(filename:str):
        if filename not in ASSETS:
            raise NotFound("资源不存在。")
        return FileResponse(WEB/filename,media_type=ASSETS[filename])

    @app.get("/api/health")
    def health(profile:str=DEFAULT_PROFILE):
        validate_profile(profile,DEFAULT_FIGHT)
        return dict(order="04",version=VERSION,model=model.info(profile),threshold=DEFAULT_THRESHOLD,
                    database=store.path.name,max_files=MAX_FILES,profile=DEFAULT_PROFILE,profiles=PROFILES,
                    offline_guard=(__name__=="__main__"))

    @app.get("/api/template")
    def template():
        rows=[FIELDS,["A01",1,"001.jpg","2026-12-19T10:05:00+08:00","S01","模拟走廊","模拟时钟"],
              ["A01",2,"002.jpg","2026-12-19T10:05:00.250+08:00","S01","模拟走廊","模拟时钟"]]
        return Response(csv_bytes(rows),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=manifest.csv"})

    @app.post("/api/analyze")
    async def analyze(request:Request):
        started=perf_counter()
        data,params=await files_and_meta(request,{"source","threshold","note","request_id","profile","fight_threshold"})
        return await run_in_threadpool(engine.analyze,files=data,source=params.get("source",""),
                    threshold=params.get("threshold",DEFAULT_THRESHOLD),note=params.get("note",""),
                    key=params.get("request_id",""),start=started,profile=params.get("profile"),
                    fight_threshold=params.get("fight_threshold"))

    @app.post("/api/runs/{run_id}/append")
    async def append(run_id:str,request:Request):
        started=perf_counter()
        data,params=await files_and_meta(request,{"request_id"})
        return await run_in_threadpool(engine.analyze,files=data,key=params.get("request_id",""),
                                       mode="append",parent=run_id,start=started)

    @app.post("/api/runs/{run_id}/rerun")
    async def rerun(run_id:str,request:Request):
        started=perf_counter()
        params=await payload(request,("threshold","mode","request_id","profile","fight_threshold"))
        if params.get("mode") not in ("force","recompute"):
            raise ValueError("请选择强制重新推理或只复算规则。")
        return await run_in_threadpool(engine.analyze,threshold=params.get("threshold",DEFAULT_THRESHOLD),
                    mode=params["mode"],parent=run_id,key=params.get("request_id"),start=started,
                    profile=params.get("profile"),fight_threshold=params.get("fight_threshold"))

    @app.get("/api/progress/{key}")
    def progress(key:str):
        return store.progress(request_key(key))

    @app.get("/api/runs")
    def runs(q:str="",status:str="",limit:int=100):
        return store.history(q,status,min(300,max(1,limit)))

    @app.get("/api/runs/{run_id}")
    def detail(run_id:str):
        return store.detail(run_id)

    @app.get("/api/runs/{run_id}/images/{idx}")
    def get_media(run_id:str,idx:int,thumb:bool=False):
        mime,content=store.media(run_id,idx,thumb)
        return Response(content,media_type=mime)

    @app.post("/api/events/{event_id}/review")
    async def review(event_id:str,request:Request):
        params=await payload(request,("decision","note","request_id"))
        return await run_in_threadpool(store.review,event_id,params.get("decision"),params.get("note",""),
                                       request_key(params.get("request_id")))

    @app.delete("/api/runs/{run_id}")
    def remove(run_id:str,confirm:str=""):
        if run_id!=confirm:
            raise ValueError("请确认要清理的批次编号。")
        return engine.remove(run_id)

    @app.get("/api/runs/{run_id}/export")
    def export(run_id:str,format:str="csv"):
        data=store.detail(run_id)
        if format=="json":
            content=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8")
            mime="application/json"
        elif format=="csv":
            content=csv_bytes(export_rows(data))
            mime="text/csv"
        else:
            raise ValueError("只支持 CSV 或 JSON。")
        return Response(content,media_type=mime,headers={"Content-Disposition":f"attachment; filename=SAIG04-{run_id}.{format}"})

    return app


def local_socket(preferred):
    for port in ([preferred,0] if preferred else [0]):
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        if os.name=="nt":
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try:
            sock.bind(("127.0.0.1",port))
            sock.listen(128)
            return sock
        except OSError:
            sock.close()
    raise RuntimeError("无法分配本机端口。")


@contextmanager
def own_folder(folder:Path):
    """A second launcher cannot mark the first one's ongoing analysis as interrupted."""
    folder.mkdir(exist_ok=True,parents=True)
    with (folder/".instance").open("a+b") as pin:
        pin.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(pin.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(pin.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise SystemExit("该数据目录正被另一窗口使用。请使用原窗口中的地址，或关闭原窗口后再运行。") from exc
        yield


def main():
    parser=argparse.ArgumentParser(description="04 本机冲突姿态复核工作台")
    parser.add_argument("--port",type=int,default=8004)
    parser.add_argument("--data",type=Path,default=ROOT/"local")
    parser.add_argument("--models",type=Path,default=ROOT/"models")
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    if not 0<=args.port<=65535:
        parser.error("端口应在 0 至 65535 范围内。")
    with own_folder(args.data),local_socket(args.port) as sock:
        port=sock.getsockname()[1]
        app=make_app(args.data,args.models)
        info=app.state.engine.model.info()
        if not info["ready"]:
            print("模型未加载 · "+info["error"],flush=True)
        url=f"http://127.0.0.1:{port}/"
        print(f"04 · 冲突识别复核工作台  {url}",flush=True)
        print("只处理静态图片。限导师席私下验收。关闭窗口或按 Ctrl+C 停止服务。",flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        cfg=uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False,
                            proxy_headers=False,server_header=False,ws="none",limit_concurrency=48,
                            timeout_keep_alive=4)
        uvicorn.Server(cfg).run(sockets=[sock])


if __name__=="__main__":
    try:
        main()
    except (OSError,sqlite3.Error) as exc:
        raise SystemExit("无法打开程序或数据库。请确认已完整解压，目录可写且有足够空间。"+str(exc)) from exc
