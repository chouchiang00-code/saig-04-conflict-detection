"""A/B model routing. Coordinate fusion is done in rules.py; never accept file/path metadata."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
from time import perf_counter
import threading

import onnxruntime as ort
from vision import Vision, WeightError, elapsed, check_quality

PROFILES = {"fusion":"联合研判","pose":"姿态与语义","shared":"YOLO26m 对照"}
DEFAULT_PROFILE = "fusion"
CORE_ONLY = (Path(__file__).resolve().parent/"core-only.flag").is_file()
if CORE_ONLY:
    PROFILES = {"pose":PROFILES["pose"]}
    DEFAULT_PROFILE = "pose"
DEFAULT_FIGHT = .30
CANDIDATE_FLOOR = .01


def validate_profile(profile,fight_threshold):
    if not isinstance(profile,str) or profile not in PROFILES:
        raise ValueError("请选择可用的模型组合。")
    try:
        value=float(fight_threshold)
        if not math.isfinite(value) or not .05<=value<=.95:
            raise ValueError
    except (TypeError,ValueError) as exc:
        raise ValueError("fight 置信度阈值应为 0.05 至 0.95 之间的数值。") from exc
    return profile,value


class Models:
    def __init__(self,root:Path):
        self.root=Path(root)
        self.local=Vision(root,threads=5)
        self.shared=None
        self.shared_calls=0
        self.lock=threading.RLock()
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="fight_cpu")

    def _load_shared(self):
        try:
            from shared_yolo import SharedDetector
            if self.shared is not None and self.shared._stat()==self.shared.stamp:
                return
            self.shared=SharedDetector(self.root/"falldown.onnx", threads=4)
        except Exception as exc:
            self.shared=None
            raise WeightError("YOLO26m 未加载。请准备 models/falldown.onnx 并检查校验值。") from exc

    def load(self,profile=DEFAULT_PROFILE):
        with self.lock:
            if profile!="pose":
                self._load_shared()
            if profile!="shared":
                self.local.load()

    def info(self,profile=DEFAULT_PROFILE):
        with self.lock:
            try:
                self.load(profile)
                error=""
            except (OSError,WeightError) as exc:
                error=str(exc)
            info=self.local.info() if profile!="shared" else dict(models=[],calls={},load_ms=0,
                             ort=ort.__version__,device="CPUExecutionProvider",threads=4)
            models=list(info["models"])
            calls=dict(info["calls"])
            if profile!="pose":
                calls["shared"]=self.shared_calls
                if self.shared is not None:
                    m=self.shared.info
                    models.insert(0,dict(**m,model=m["name"],input=m["size"]))
                    info["load_ms"]=round(info["load_ms"]+m["load_ms"],2)
                    info["names"]=m["names"]
            info.update(ready=not error,error=error,models=models,calls=calls,profile=profile,
                        profiles=PROFILES,fight_threshold=DEFAULT_FIGHT,candidate_floor=CANDIDATE_FLOOR)
            return info

    def _detect(self,image):
        try:
            det=self.shared.infer(image,label="fight",threshold=CANDIDATE_FLOOR)
        except RuntimeError as exc:
            raise WeightError("YOLO26m 推理失败，请检查已校验的 falldown.onnx。") from exc
        self.shared_calls+=1
        return det

    def infer(self,image,profile=DEFAULT_PROFILE):
        self.load(profile)
        t=perf_counter()
        if profile=="shared":
            frame=dict(width=image.width,height=image.height,people=[],quality=check_quality(image),
                       regions=[],raw={},ms=dict(detector=0,pose=0,semantics=0,transform=0))
            frame["fight"]=self._detect(image)
        elif profile=="pose":
            frame=self.local.infer(image)
        else:
            # Independent inference streams. Pose estimation runs only when there are people,
            # SigLIP only for near pairs. Image features are not passed across requests.
            job=self.worker.submit(self._detect,image)
            try:
                frame=self.local.infer(image)
            finally:
                shared=job.result()
            frame["fight"]=shared
        frame["profile"]=profile
        frame["ms"]["shared"]=frame.get("fight",{}).get("ms",0)
        frame["ms"]["vision"]=elapsed(t)
        return frame
