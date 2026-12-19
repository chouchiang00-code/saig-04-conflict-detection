"""Request lifecycle, image inference, replay and incremental event persistence."""
from __future__ import annotations

import hashlib
from io import BytesIO
import json
import re
import threading
from time import perf_counter
from uuid import uuid4

from PIL import Image

from ingest import clean, Input, MAX_FILES, prepare, Row
from rules import decide, EventAssembler, MAX_GAP_S, VERSION
from store import Store, Conflict, dump
from vision import decode, elapsed
from pipeline import Models,validate_profile,DEFAULT_PROFILE,DEFAULT_FIGHT


def request_key(value=""):
    value = value or uuid4().hex
    if not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9_\-]{8,80}",value):
        raise ValueError("请求编号应为 8 至 80 位字母、数字、下划线或连字符。")
    return value


def threshold_value(value):
    if type(value) not in (str,int) or not re.fullmatch("[0-9]{2}",str(value)) or not 50<=int(value)<=95:
        raise ValueError("规则阈值应为 50 至 95 的整数。")
    return int(value)


def make_thumbnail(image):
    im=image.copy()
    im.thumbnail((300,205),Image.Resampling.LANCZOS)
    output=BytesIO()
    im.save(output,format="JPEG",quality=87)
    return output.getvalue()


def signature_of(files,*params):
    """For idempotency only. No fingerprint is passed to a model or rule."""
    dig=hashlib.sha256(dump(params).encode("utf8"))
    for name,data in files:
        dig.update(dump([name,len(data)]).encode("utf8"))
        dig.update(hashlib.sha256(data).digest())
    return dig.hexdigest()


def model_identity(snapshot):
    """Persistent identity excludes load time, hardware details and call counters."""
    keys=("file","sha256","model","version","names","task","revision")
    return [{k:entry.get(k) for k in keys} for entry in snapshot["vision"]["models"]]


class Engine:
    def __init__(self,store:Store,vision:Models):
        self.store=store
        self.model=vision
        self.operation=threading.Lock()

    def analyze(self,files=(),source="",threshold=68,note="",key="",mode="infer",parent=None,start=None,
                profile=None,fight_threshold=None):
        start=start if start is not None else perf_counter()
        threshold=threshold_value(threshold)
        key=request_key(key)
        note=clean(note,"来源说明",240,True)
        if mode not in ("infer","append","force","recompute"):
            raise ValueError("未知分析入口。")
        signature=signature_of(files,source,threshold,note,mode,parent,profile,fight_threshold)
        duplicate=self.store.check_request(key,signature)
        if duplicate:
            return dict(self.store.detail(duplicate),duplicate=True)
        if not self.operation.acquire(blocking=False):
            raise Conflict("已有本地分析正在进行，请稍后重试。")
        try:
            duplicate=self.store.check_request(key,signature)
            if duplicate:
                return dict(self.store.detail(duplicate),duplicate=True)
            run_id="R-"+uuid4().hex[:12].upper()
            events=EventAssembler()
            previous=None
            old_outputs=[]
            configuration={}
            if mode=="infer":
                if source=="public" and not note:
                    raise ValueError("请注明公开图片的来源与许可。")
                profile,fight_threshold=validate_profile(profile if profile is not None else DEFAULT_PROFILE,
                                         fight_threshold if fight_threshold is not None else DEFAULT_FIGHT)
                inputs,group,warnings=prepare(files,source)
                title=inputs[0].row.sequence_id if group else inputs[0].row.name
            else:
                saved=self.store.detail(parent)
                if saved["status"]!="done":
                    raise Conflict("原批次未完整保存。请重新导入。")
                group,source,note,title=saved["is_sequence"],saved["source"],saved["note"],saved["title"]
                warnings=saved["warnings"]
                original_profile=saved["snapshot"].get("profile","pose")
                profile,fight_threshold=validate_profile(profile if profile is not None else original_profile,
                            fight_threshold if fight_threshold is not None else saved["snapshot"].get("fight_threshold",DEFAULT_FIGHT))
                if mode!="force" and profile!=original_profile:
                    raise Conflict("切换模型后需要重新推理，不能复用另一模型的输出。")
                raws=self.store.raw_inputs(parent)
                if mode=="append":
                    if not group or saved["mode"]=="recompute":
                        raise Conflict("只能给已完成真实推理的图片组补充后图。")
                    if saved["version"]!=VERSION:
                        raise Conflict("规则版本已经变化，请完整重新推理。")
                    run_id=parent
                    threshold=saved["threshold"]
                    events=self.store.assembler(parent)
                    last=Row(**events.frames[-1])
                    prior=(last,self.store.media(parent,len(raws)-1)[1])
                    inputs,_,extra_warnings=prepare(files,source,prior,[f["pixels"] for f in raws])
                    if len(inputs)+len(raws)>MAX_FILES:
                        raise ValueError(f"补图后总数不能超过 {MAX_FILES} 张。")
                    warnings=warnings+extra_warnings
                    previous=json.loads(raws[-1]["vision"])
                else:
                    inputs=[Input(Row(**json.loads(r["metadata"])), b"", r["sha"],r["pixels"],r["mime"],0,None)
                            for r in raws]
                    old_outputs=[json.loads(r["vision"]) for r in raws]
                    if mode=="recompute":
                        configuration=dict(saved["snapshot"],threshold=threshold,rule_version=VERSION,
                                           source_run=parent,model_calls="复用原始输出，本轮未调用视觉模型")
            if mode!="recompute":
                self.model.load(profile)
                configuration=dict(threshold=threshold,rule_version=VERSION,max_gap=MAX_GAP_S,
                                   before=5,after=5,vision=self.model.info(profile),model_calls="逐图新推理")
                if mode=="append" and model_identity(saved["snapshot"])!=model_identity(configuration):
                    raise Conflict("权重版本与已归档批次不一致，请完整重新推理。")
            configuration.update(profile=profile,fight_threshold=fight_threshold)
            offset=len(events.frames)
            self.store.begin(run_id,key,signature,mode,parent,source,note,group,title,len(inputs)+offset,
                             warnings,configuration,elapsed(start))
            evidence_ms=0.
            try:
                for j,item in enumerate(inputs):
                    idx=offset+j
                    t=perf_counter()
                    row=item.row
                    if row.boundary:
                        previous=None
                    thumb=b""
                    if mode=="recompute":
                        raw=old_outputs[j]
                        decode_ms=0.
                    else:
                        if mode=="force":
                            data=self.store.media(parent,idx)[1]
                            if hashlib.sha256(data).hexdigest()!=item.sha:
                                raise ValueError("历史原图校验失败，请重新导入。")
                        else:
                            data=item.data
                        image=item.image if item.image is not None else decode(data)[0]
                        decode_ms=elapsed(t)
                        raw=self.model.infer(image,profile)
                        if item.data:
                            thumb=make_thumbnail(image)
                    t_rule=perf_counter()
                    decision=decide(raw,previous,threshold,group,fight_threshold)
                    rule_ms=elapsed(t_rule)
                    previous=raw
                    t_evidence=perf_counter()
                    ids=events.add(row.dump(),decision,single=not group)
                    assembly_ms=elapsed(t_evidence)
                    timing=dict(new_inference=mode!="recompute",validation=item.decode_ms,decode=decode_ms,
                                rules=rule_ms,window=assembly_ms,processing=round(elapsed(t)+item.decode_ms,2),
                                vision=raw["ms"]["vision"] if mode!="recompute" else 0)
                    self.store.save_frame(run_id,idx,item,thumb,raw,decision,timing,ids,events.events,key,elapsed(start))
                    evidence_ms+=elapsed(t_evidence)
                self.store.finish(run_id,"done",elapsed(start),round(evidence_ms,2))
            except Exception:
                self.store.finish(run_id,"failed",elapsed(start),round(evidence_ms,2),
                                  "分析中断或本地写入失败。未完成部分未保存，请检查空间、权重并重试。")
                raise
            return self.store.detail(run_id)
        finally:
            self.operation.release()

    def remove(self,run_id):
        if not self.operation.acquire(False):
            raise Conflict("分析中无法清理，请稍后重试。")
        try:
            return self.store.remove(run_id)
        finally:
            self.operation.release()
