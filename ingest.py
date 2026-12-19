"""Bounded still-image import. CSV describes order, camera site and capture times only."""
from __future__ import annotations

import csv
import hashlib
import io
import math
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import PurePosixPath
import re
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

from vision import decode, MAX_IMAGE, elapsed
from rules import MAX_GAP_S

MAX_FILES = 80
MAX_BODY = 96 * 1024**2
FIELDS = ("sequence_id","frame_id","relative_path","captured_at","site_id","site_name","time_source")
SOURCES = {"synthetic": "AI / 三维合成", "public": "已授权公开图片", "consent": "经同意的自摄图片"}
MIMES = {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp",".bmp":"image/bmp"}
SIM_TIME = {"模拟","模拟时钟","合成","合成时钟","synthetic","simulation","simulated","relative","模拟秒","相对秒"}
BAD_CHARS = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def clean(text, field, size=100, optional=False):
    if not isinstance(text,str):
        raise ValueError(f"字段 {field} 必须为文本。")
    value = text.strip()
    if (not optional and not value) or len(value)>size or BAD_CHARS.search(value):
        raise ValueError(f"字段 {field} 为空、超过 {size} 字符或含控制字符。")
    return value


def safe_name(raw):
    name=clean(raw,"图片相对路径",360).replace("\\","/")
    if name.startswith("/") or ":" in name or any(p in ("",".","..") for p in name.split("/")):
        raise ValueError("仅支持图组目录内的相对路径，不能含绝对路径或上级目录。")
    return name


@dataclass
class Row:
    name: str
    sequence_id: str
    frame_id: int
    captured_at: str
    site_id: str
    site_name: str
    time_source: str
    seconds: float
    simulated: bool
    segment: int = 0
    boundary: str = ""
    width: int = 0
    height: int = 0

    def dump(self):
        return asdict(self)


@dataclass
class Input:
    row: Row
    data: bytes
    sha: str
    pixels: str
    mime: str
    decode_ms: float
    image: Image.Image | None


def timestamp(value, source):
    """Either explicitly simulated relative seconds, or an ISO timestamp with timezone."""
    simulated = source.lower() in SIM_TIME or source.startswith("模拟")
    if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?",value):
        if not simulated:
            raise ValueError("相对秒必须把 time_source 明确写为“模拟时钟”。真实采集时间应包含时区。")
        seconds = float(value)
        if not math.isfinite(seconds) or seconds > 31_536_000:
            raise ValueError("模拟秒超出支持范围。")
        return seconds, True
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)",value):
            raise ValueError
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError
        return dt.timestamp(), simulated
    except (ValueError, OverflowError, OSError) as exc:
        raise ValueError("采集时间需带时区，例如 2026-12-19T10:05:32+08:00。模拟秒请标注模拟时钟。") from exc


def parse_manifest(blob, names, source):
    if not blob or len(blob) > 192*1024:
        raise ValueError("图组 CSV 为空或超过 192 KB。")
    try:
        text=blob.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("请将图组 CSV 另存为 UTF-8。") from exc
    reader=csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if sorted(reader.fieldnames or [])!=sorted(FIELDS):
        raise ValueError("CSV 只允许七个表头。请下载模板，不要附加标签、真值框或答案。")
    seen_paths, seen_frames = set(), set()
    last = {}
    rows=[]
    for n, raw in enumerate(reader, start=2):
        try:
            if None in raw:
                raise ValueError("列数与模板不符。")
            seq=clean(raw["sequence_id"],"sequence_id",64)
            site=clean(raw["site_id"],"site_id",64)
            site_name=clean(raw["site_name"],"site_name",72)
            clock=clean(raw["time_source"],"time_source",48)
            captured=clean(raw["captured_at"],"captured_at",48)
            f=clean(raw["frame_id"],"frame_id",10)
            if not re.fullmatch(r"[0-9]{1,9}", f):
                raise ValueError("frame_id 必须为非负整数。")
            frame_id=int(f)
            name=safe_name(raw["relative_path"])
            if name not in names:
                raise ValueError(f"缺少对应图片 {name}。请核对相对路径及大小写。")
            if name in seen_paths or (seq,site,frame_id) in seen_frames:
                raise ValueError("图片路径或同点位帧号重复。")
            seen_paths.add(name)
            seen_frames.add((seq,site,frame_id))
            seconds, simulated=timestamp(captured,clock)
            earlier=last.get((seq,site))
            if earlier and (frame_id<=earlier.frame_id or seconds<=earlier.seconds):
                raise ValueError("同组同点位的时间和帧号必须严格递增。请核对采集次序。")
            if earlier and (earlier.time_source!=clock or earlier.site_name!=site_name):
                raise ValueError("同组同点位的时钟来源或名称不一致，请分别设组。")
            row = Row(name,seq,frame_id,captured,site,site_name,clock,seconds,simulated or source=="synthetic")
            rows.append(row)
            last[(seq,site)]=row
        except ValueError as exc:
            raise ValueError(f"CSV 第 {n} 行 · {exc}") from exc
    if not rows or seen_paths != names:
        raise ValueError("图组 CSV 必须逐一列出全部导入图片，不能包含未列明的文件。")
    return rows


def descriptor(image):
    """Ephemeral low-resolution perimeter statistics for detecting accidental scene cuts."""
    mini=cv2.resize(np.asarray(image),(10,8),interpolation=cv2.INTER_AREA)
    return np.concatenate([mini[0],mini[-1],mini[1:-1,0],mini[1:-1,-1]]).astype(np.float32)


def split_reason(prev,row,before,after):
    if prev is None:
        return "图组起点"
    if prev.sequence_id!=row.sequence_id:
        return "切换图组"
    if prev.site_id!=row.site_id:
        return "切换点位"
    if prev.time_source!=row.time_source:
        return "切换时钟"
    if row.frame_id!=prev.frame_id+1:
        return f"帧号中断（{prev.frame_id} → {row.frame_id}）"
    gap=row.seconds-prev.seconds
    if not 0 < gap <= MAX_GAP_S:
        return f"采集间隔 {gap:.3f} 秒超出连续范围"
    if abs((row.width * prev.height) / (row.height * prev.width) - 1) > .09:
        return "画幅比例突变"
    delta=np.abs(after-before).mean(axis=1)
    if float(delta.mean())>46 and float(np.mean(delta>36))>.62:
        return "画面边缘大范围变化，按新场景处理"
    return ""


def prepare(files, source, previous=None, forbidden_pixels=()):
    """Preflight the entire batch before writing any business state.

    previous is a pair (last row, original bytes) only for explicitly appended image groups.
    """
    if source not in SOURCES:
        raise ValueError("请先确认图片来源和使用许可。真实监控图片及视频截帧不可导入。")
    if not 1 <= len(files) <= MAX_FILES+1 or sum(len(data) for _,data in files)>MAX_BODY:
        raise ValueError(f"每批最多 {MAX_FILES} 张，文件合计不超过 96 MB。")
    manifest=None
    images={}
    for filename,data in files:
        name=safe_name(filename)
        ext=PurePosixPath(name).suffix.lower()
        if ext==".csv":
            if manifest is not None:
                raise ValueError("一个批次只能包含一份 CSV。")
            manifest=data
        elif ext in MIMES:
            if name in images:
                raise ValueError("图片路径重复，请核对目录。")
            if not 0<len(data)<=MAX_IMAGE:
                raise ValueError("图片为空或超过 16 MB。")
            images[name]=data
        else:
            raise ValueError("只接受 JPG、PNG、WebP、BMP 静态图片和一份 CSV，禁止导入视频。")
    if not images or len(images)>MAX_FILES:
        raise ValueError(f"请选择 1 至 {MAX_FILES} 张静态图片。")
    if manifest is None:
        if len(images)!=1 or previous:
            raise ValueError("连续图组需要 CSV 提供顺序、采集时间和点位。单图可直接导入。")
        rows=[Row(next(iter(images)), "单图", 1, "", "—", "未提供点位", "无采集时基", 0., source=="synthetic")]
    else:
        try:
            rows=parse_manifest(manifest, set(images), source)
        except csv.Error as exc:
            raise ValueError("无法读取图组 CSV，请核对逗号、引号和字段。") from exc
    prev, before = None, None
    if previous:
        prev, data=previous
        first=rows[0]
        if (prev.sequence_id,prev.site_id,prev.site_name,prev.time_source)!=(first.sequence_id,first.site_id,first.site_name,first.time_source):
            raise ValueError("补充图片必须与原图组、点位及时间来源一致。")
        if first.frame_id <= prev.frame_id or first.seconds <= prev.seconds:
            raise ValueError("补充图片的时间和序号必须晚于最后一张。")
        before=descriptor(decode(data)[0])
    prepared=[]
    seen=set(forbidden_pixels)
    warnings=[]
    for row in rows:
        t=perf_counter()
        data=images[row.name]
        try:
            im,mime=decode(data)
        except ValueError as exc:
            raise ValueError(f"{row.name} · {exc}") from exc
        if MIMES[PurePosixPath(row.name).suffix.lower()]!=mime:
            raise ValueError(f"{row.name} 的扩展名与图片内容不符。")
        row.width,row.height=im.size
        digest=hashlib.sha256(f"{row.width}x{row.height}:".encode())
        digest.update(np.asarray(im))
        pixels=digest.hexdigest()
        if pixels in seen:
            raise ValueError(f"{row.name} 与同一批次中的图片像素完全相同，不能重复充当抓拍。")
        seen.add(pixels)
        after=descriptor(im)
        row.boundary=split_reason(prev,row,before,after)
        row.segment=0 if not prev else prev.segment+int(bool(row.boundary))
        if prev and row.boundary:
            warnings.append(f"{row.sequence_id} 第 {row.frame_id} 张 · {row.boundary}，重置关联和证据窗口")
        if previous and (row.sequence_id!=prev.sequence_id or row.site_id!=prev.site_id):
            raise ValueError("一次补充只能延续最后一个图组及点位。")
        prepared.append(Input(row,data,hashlib.sha256(data).hexdigest(),pixels,mime,elapsed(t),
                              im if len(rows)==1 else None))
        prev,before=row,after
    return prepared, manifest is not None, warnings
