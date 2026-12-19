"""One private SQLite database per instance. No absolute image paths or biometric data."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from ingest import Row, clean
from rules import EventAssembler

DECISIONS = ("需关注","误报","无法判断")
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
    id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,
    mode TEXT NOT NULL, parent_id TEXT, source TEXT NOT NULL, note TEXT NOT NULL,
    is_sequence INTEGER NOT NULL, title TEXT NOT NULL, total INTEGER NOT NULL,
    count INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
    warnings TEXT NOT NULL, total_ms REAL DEFAULT 0, evidence_ms REAL DEFAULT 0,
    preflight_ms REAL DEFAULT 0, first_prompt_ms REAL, request_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS params(
    run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    threshold INTEGER NOT NULL, version TEXT NOT NULL, snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS requests(
    request_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    signature TEXT NOT NULL, mode TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS images(
    sha TEXT PRIMARY KEY, mime TEXT NOT NULL, original BLOB NOT NULL, thumbnail BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS frames(
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, idx INTEGER NOT NULL,
    sequence_id TEXT NOT NULL, site_id TEXT NOT NULL, frame_id INTEGER NOT NULL, segment INTEGER NOT NULL,
    captured_at TEXT NOT NULL, sha TEXT NOT NULL REFERENCES images(sha), pixels TEXT NOT NULL,
    metadata TEXT NOT NULL, vision TEXT NOT NULL, decision TEXT NOT NULL, timing TEXT NOT NULL,
    event_ids TEXT NOT NULL, request_id TEXT NOT NULL,
    PRIMARY KEY(run_id,idx), UNIQUE(run_id,pixels)
);
CREATE TABLE IF NOT EXISTS events(
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, trigger_idx INTEGER NOT NULL, last_idx INTEGER NOT NULL,
    peak INTEGER NOT NULL, created TEXT NOT NULL, state TEXT NOT NULL,
    FOREIGN KEY(run_id,trigger_idx) REFERENCES frames(run_id,idx) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS evidence(
    event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL, offset INTEGER NOT NULL CHECK(offset BETWEEN -5 AND 5),
    frame_idx INTEGER NOT NULL, PRIMARY KEY(event_id,offset), UNIQUE(event_id,frame_idx),
    FOREIGN KEY(run_id,frame_idx) REFERENCES frames(run_id,idx) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS reviews(
    rev INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    created TEXT NOT NULL, decision TEXT NOT NULL, note TEXT NOT NULL,
    request_id TEXT NOT NULL, UNIQUE(event_id,request_id)
);
CREATE INDEX IF NOT EXISTS events_by_run ON events(run_id,trigger_idx);
CREATE INDEX IF NOT EXISTS recent_reviews ON reviews(event_id,rev DESC);
CREATE INDEX IF NOT EXISTS frames_by_image ON frames(sha);
"""


def now():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


class Store:
    def __init__(self,folder:Path):
        self.folder=Path(folder).resolve()
        self.folder.mkdir(exist_ok=True,parents=True)
        self.path=self.folder/"review04.sqlite3"
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("UPDATE runs SET status='failed',error='上次进程中断。已提交图片可查询，请重新导入完整图组。' WHERE status='running'")

    @contextmanager
    def db(self,write=False):
        conn=sqlite3.connect(self.path,timeout=12)
        conn.row_factory=sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("PRAGMA synchronous=NORMAL")
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def check_request(self, key, signature):
        with self.db() as db:
            r=db.execute("SELECT run_id,signature FROM requests WHERE request_id=?", (key,)).fetchone()
        if not r:
            return None
        if r["signature"]!=signature:
            raise Conflict("请求编号已用于其他内容。请使用新的请求编号。")
        return r["run_id"]

    def begin(self,run_id,request_id,signature,mode,parent,source,note,is_sequence,title,total,warnings,config,preflight_ms):
        timestamp=now()
        with self.db(True) as db:
            if mode=="append":
                db.execute("""UPDATE runs SET updated=?,status='running',total=?,warnings=?,request_id=?,
                           preflight_ms=preflight_ms+? WHERE id=?""",
                           (timestamp,total,dump(warnings),request_id,preflight_ms,run_id))
            else:
                db.execute("""INSERT INTO runs
                    (id,created,updated,mode,parent_id,source,note,is_sequence,title,total,status,warnings,preflight_ms,request_id)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (run_id,timestamp,timestamp,mode,parent,source,note,int(is_sequence),title,total,"running",
                     dump(warnings),preflight_ms,request_id))
                db.execute("INSERT INTO params VALUES (?,?,?,?)",
                           (run_id,config["threshold"],config["rule_version"],dump(config)))
            db.execute("INSERT INTO requests VALUES(?,?,?,?,?)",(request_id,run_id,signature,mode,timestamp))

    def save_frame(self,run_id,idx,item,thumbnail,vision,decision,timing,event_ids,events,request_id,millis):
        row=item.row
        with self.db(True) as db:
            if item.data:
                db.execute("INSERT OR IGNORE INTO images VALUES(?,?,?,?)",(item.sha,item.mime,item.data,thumbnail))
            db.execute("""INSERT INTO frames
                       (run_id,idx,sequence_id,site_id,frame_id,segment,captured_at,sha,pixels,metadata,
                        vision,decision,timing,event_ids,request_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (run_id,idx,row.sequence_id,row.site_id,row.frame_id,row.segment,row.captured_at,
                        item.sha,item.pixels,dump(row.dump()),dump(vision),dump(decision),dump(timing),dump(event_ids),request_id))
            for event in events:
                if event["last"]!=idx and event["k"]+5<idx:
                    continue
                db.execute("""INSERT INTO events VALUES(?,?,?,?,?,?,?,?)
                            ON CONFLICT(id) DO UPDATE SET
                            last_idx=excluded.last_idx, peak=excluded.peak, state=excluded.state""",
                           (event["id"],run_id,event["kind"],event["k"],event["last"],event["peak"],now(),dump(event)))
                for offset,frame_idx in enumerate(event["slots"],start=-5):
                    if frame_idx is not None:
                        db.execute("INSERT OR IGNORE INTO evidence VALUES(?,?,?,?)",
                                   (event["id"],run_id,offset,frame_idx))
            db.execute("""UPDATE runs SET count=?,updated=?,first_prompt_ms=coalesce(first_prompt_ms,?)
                       WHERE id=?""",(idx+1,now(),millis if event_ids else None,run_id))

    def finish(self,run_id,status,total_ms,evidence_ms,error=""):
        with self.db(True) as db:
            db.execute("""UPDATE runs SET status=?,total_ms=total_ms+?,evidence_ms=evidence_ms+?,updated=?,error=?
                        WHERE id=?""",(status,total_ms,evidence_ms,now(),error,run_id))

    def media(self,run_id,idx,thumb=False):
        field="thumbnail" if thumb else "original"
        with self.db() as db:
            row=db.execute(f"""SELECT i.mime, i.{field} AS data FROM frames f
                         JOIN images i ON i.sha=f.sha WHERE f.run_id=? AND f.idx=?""",(run_id,idx)).fetchone()
        if not row:
            raise NotFound("证据图片不存在或已清理。")
        return ("image/jpeg" if thumb else row["mime"]),row["data"]

    def raw_inputs(self,run_id):
        with self.db() as db:
            return [dict(r) for r in db.execute("""SELECT f.metadata,f.vision,f.sha,f.pixels,i.mime
                      FROM frames f JOIN images i USING(sha) WHERE run_id=? ORDER BY idx""",(run_id,))]

    def assembler(self,run_id):
        assembler=EventAssembler()
        with self.db() as db:
            assembler.frames=[json.loads(r[0]) for r in db.execute(
                "SELECT metadata FROM frames WHERE run_id=? ORDER BY idx",(run_id,))]
            assembler.events=[json.loads(r[0]) for r in db.execute(
                "SELECT state FROM events WHERE run_id=? ORDER BY trigger_idx",(run_id,))]
        return assembler

    def _run(self,db,run_id):
        r=db.execute("""SELECT r.*,p.snapshot,p.threshold,p.version FROM runs r JOIN params p ON p.run_id=r.id
                        WHERE r.id=?""",(run_id,)).fetchone()
        if not r:
            raise NotFound("找不到本次分析，可能已清理。")
        value=dict(r)
        value["warnings"]=json.loads(value["warnings"])
        value["snapshot"]=json.loads(value["snapshot"])
        value["is_sequence"]=bool(value["is_sequence"])
        return value

    def detail(self,run_id):
        with self.db() as db:
            db.execute("BEGIN")
            run=self._run(db,run_id)
            frames=[]
            for r in db.execute("""SELECT idx,metadata,sha,vision,decision,timing,event_ids,request_id FROM frames
                              WHERE run_id=? ORDER BY idx""",(run_id,)):
                row=dict(r)
                row.update(json.loads(row.pop("metadata")))
                for key in ("vision","decision","timing","event_ids"):
                    row[key]=json.loads(row[key])
                row["image"]=f"/api/runs/{run_id}/images/{r['idx']}"
                row["thumb"]=row["image"]+"?thumb=1"
                frames.append(row)
            events=[]
            for db_event in db.execute("SELECT state,created FROM events WHERE run_id=? ORDER BY trigger_idx,id",(run_id,)):
                event=json.loads(db_event["state"])
                event["created"]=db_event["created"]
                event["reviews"]=[dict(r) for r in db.execute(
                    "SELECT rev,created,decision,note FROM reviews WHERE event_id=? ORDER BY rev DESC",(event["id"],))]
                event["review"]=event["reviews"][0] if event["reviews"] else None
                slots=[None]*11
                for ref in db.execute("SELECT offset,frame_idx FROM evidence WHERE event_id=?",(event["id"],)):
                    slots[ref["offset"]+5]=ref["frame_idx"]
                event["slots"]=slots
                event["before"]=sum(x is not None for x in slots[:5])
                event["after"]=sum(x is not None for x in slots[6:])
                event["complete"]=event["before"]==event["after"]==5
                end=event["k"]+5
                if event["kind"]=="candidate":
                    event["evidence_status"]="单图无前后抓拍"
                elif event["complete"]:
                    event["evidence_status"]="已齐备"
                elif len(frames)<=end and frames[-1]["segment"]==event["segment"] and event["before"]==5:
                    event["evidence_status"]="待补齐 · 同组后图不足"
                else:
                    event["evidence_status"]="窗口不完整 · 起止边界或连续性中断"
                events.append(event)
            run.update(frames=frames,events=events)
            return run

    def progress(self,key):
        with self.db() as db:
            row=db.execute("""SELECT r.id,r.status,r.count,r.total,r.error,r.first_prompt_ms,
                               (SELECT count(*) FROM events WHERE run_id=r.id) AS events
                               FROM requests q JOIN runs r ON q.run_id=r.id WHERE q.request_id=?""",(key,)).fetchone()
        return dict(row) if row else dict(status="validating",count=0,total=0,events=0)

    def review(self,event_id,decision,note,key):
        if decision not in DECISIONS:
            raise ValueError("复核结论只能为需关注、误报或无法判断。")
        note=clean(note,"复核备注",400,True)
        with self.db(True) as db:
            row=db.execute("SELECT run_id FROM events WHERE id=?",(event_id,)).fetchone()
            if not row:
                raise NotFound("事件不存在或已被清理。")
            existing=db.execute("SELECT * FROM reviews WHERE event_id=? AND request_id=?",(event_id,key)).fetchone()
            if existing and (existing["decision"]!=decision or existing["note"]!=note):
                raise Conflict("此复核请求编号已提交其他结果。")
            latest=db.execute("SELECT * FROM reviews WHERE event_id=? ORDER BY rev DESC LIMIT 1",(event_id,)).fetchone()
            same=latest and latest["decision"]==decision and latest["note"]==note
            if not existing and not same:
                db.execute("INSERT INTO reviews(event_id,created,decision,note,request_id) VALUES(?,?,?,?,?)",
                           (event_id,now(),decision,note,key))
                db.execute("UPDATE runs SET updated=? WHERE id=?",(now(),row["run_id"]))
        return self.detail(row["run_id"])

    def history(self,query="",status="",limit=100):
        query=clean(query,"搜索词",100,True).casefold()
        if status not in ("","待复核","无提示",*DECISIONS):
            raise ValueError("未知审核状态。")
        clauses=["1=1"]
        args=[]
        if query:
            clauses.append("""(instr(lower(r.id || ' ' || r.title), ?) > 0
                     OR EXISTS (SELECT 1 FROM events q WHERE q.run_id=r.id AND instr(lower(q.id),?) > 0)
                     OR EXISTS (SELECT 1 FROM frames f WHERE f.run_id=r.id AND
                       instr(lower(f.sequence_id || ' ' || f.site_id || ' ' || f.metadata),?) > 0))""")
            args.extend([query]*3)
        if status=="无提示":
            clauses.append("NOT EXISTS (SELECT 1 FROM events e WHERE e.run_id=r.id)")
        elif status:
            clauses.append("""EXISTS (SELECT 1 FROM events e WHERE e.run_id=r.id AND
                     COALESCE((SELECT decision FROM reviews WHERE event_id=e.id ORDER BY rev DESC LIMIT 1),'待复核')=?)""")
            args.append(status)
        with self.db() as db:
            runs=[dict(r) for r in db.execute(f"""SELECT r.id,r.title,r.created,r.updated,r.status,r.mode,
                r.source,r.count,r.total,r.total_ms,r.is_sequence,p.threshold FROM runs r
                JOIN params p ON p.run_id=r.id WHERE {' AND '.join(clauses)}
                ORDER BY r.created DESC LIMIT ?""",(*args,limit))]
            for run in runs:
                run["events"]=[dict(r) for r in db.execute("""SELECT e.id,e.kind,e.trigger_idx,e.peak,
                    COALESCE((SELECT decision FROM reviews WHERE event_id=e.id ORDER BY rev DESC LIMIT 1),'待复核') AS decision
                    FROM events e WHERE run_id=? ORDER BY trigger_idx""",(run["id"],))]
            stats=dict(db.execute("""SELECT (SELECT count(*) FROM runs) AS batches, count(*) AS events,
                          sum(CASE WHEN NOT EXISTS(SELECT 1 FROM reviews r WHERE r.event_id=e.id) THEN 1 ELSE 0 END) AS pending
                          FROM events e""").fetchone())
            stats["pending"]=stats["pending"] or 0
        return dict(runs=runs,stats=stats)

    def remove(self,run_id):
        with self.db(True) as db:
            run=self._run(db,run_id)
            if run["status"]=="running":
                raise Conflict("分析仍在进行，请完成后清理。")
            db.execute("DELETE FROM runs WHERE id=?",(run_id,))
            deleted=db.execute("DELETE FROM images WHERE NOT EXISTS(SELECT 1 FROM frames WHERE frames.sha=images.sha)").rowcount
        with self.db() as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return dict(id=run_id,deleted_images=deleted)
