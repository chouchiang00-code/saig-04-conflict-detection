"""Local, image-only inference. The detector and pose network never receive path or ID."""
from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path
import threading
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
WEIGHTS = (
    ("yolox_s.onnx", "YOLOX-S · OpenCV Zoo 2022nov", "640 × 640 BGR",
     "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"),
    ("rtmpose-m.onnx", "RTMPose-m · body7 e48f03d0", "192 × 256 RGB",
     "5c0a4bf67953e6d2ac43ce15e77dc9d5d354ae18430a47d2c5963a7bc5683e3c"),
    ("siglip2-vision-uint8.onnx", "SigLIP 2 B/16 · dedd1e35", "224 × 224 RGB",
     "5f2b401c1a4fc095702a5d45348e17ad46c4f87064085365b43c6e8eaa5c0070"),
    ("action-text.npy", "动作文本向量 · 固定 40 条", "10 × 4 × 768",
     "36c207b2ed369f3561895b610a3c79d6f786d067bc4a6b994d5a58f2d0e011d1"),
    ("action-text.json", "动作文本 · 英文描述", "10 类 · 无图片",
     "b50d3134ee831132086b6e3e23af378bbe93059e60ea5ddd3f5ecc533fa53cee"),
)
MAX_IMAGE = 16 * 1024**2
MAX_PIXELS = 24_000_000
PERSON_THRESHOLD, IOU_THRESHOLD = .21, .55
MAX_PERSONS = 10
POINT_THRESHOLD = .27
cv2.setNumThreads(1)
cv2.ocl.setUseOpenCL(False)
ort.disable_telemetry_events()


def elapsed(t: float) -> float:
    return round((perf_counter() - t) * 1000, 2)


class WeightError(RuntimeError):
    pass


def decode(data: bytes) -> tuple[Image.Image, str]:
    """Allow only an individual still. Never invoke external decoders, codecs or paths."""
    if not 0 < len(data) <= MAX_IMAGE:
        raise ValueError("图片为空或超过 16 MB。请另选图片。")
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP", "BMP")) as im:
            if getattr(im, "n_frames", 1) != 1 or getattr(im, "is_animated", False):
                raise ValueError("不支持动图。仅接受单张静态图片和有序抓拍图片组。")
            if im.width * im.height > MAX_PIXELS or max(im.size) > 10000:
                raise ValueError("图片尺寸过大。请使用 2400 万像素以内且长边不超过 10000 像素的图片。")
            mime = im.get_format_mimetype()
            im.load()
            return ImageOps.exif_transpose(im).convert("RGB"), mime
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError, SyntaxError, TypeError) as exc:
        raise ValueError("无法解码图片。请检查文件内容，只能使用 JPG、PNG、WebP 或 BMP 静态图。") from exc


def nms(boxes: np.ndarray, scores: np.ndarray, threshold: float) -> list[int]:
    """Greedy person-only NMS, original-image xyxy coordinates."""
    if not len(boxes):
        return []
    order = np.argsort(-scores)
    area = np.prod(np.maximum(0, boxes[:, 2:] - boxes[:, :2]), axis=1)
    keep = []
    while order.size:
        top, rest = int(order[0]), order[1:]
        keep.append(top)
        lo = np.maximum(boxes[top, :2], boxes[rest, :2])
        hi = np.minimum(boxes[top, 2:], boxes[rest, 2:])
        overlap = np.maximum(hi - lo, 0).prod(axis=1)
        iou = overlap / np.maximum(area[top] + area[rest] - overlap, 1e-6)
        order = rest[iou <= threshold]
    return keep


def grid_strides():
    cells = []
    for step in [8, 16, 32]:
        side = 640 // step
        yy, xx = np.indices((side, side), dtype=np.float32)
        cells.append(np.stack([xx.ravel(), yy.ravel(), np.full(side**2, step, np.float32)], axis=1))
    return np.concatenate(cells)


GRID = grid_strides()
RGB_MEAN = np.array([123.675, 116.28, 103.53], np.float32)
RGB_STD = np.array([58.395, 57.12, 57.375], np.float32)


def check_quality(image):
    rgb=np.asarray(image,np.uint8)
    gray=cv2.cvtColor(cv2.resize(rgb,(256,256),interpolation=cv2.INTER_AREA),cv2.COLOR_RGB2GRAY)
    quality=[]
    if min(rgb.shape[:2]) < 96:
        quality.append("短边不足 96 像素")
    if float(gray.std()) < 6:
        quality.append("亮度变化过小")
    elif float(cv2.Laplacian(gray,cv2.CV_32F).var()) < 6:
        quality.append("轮廓模糊")
    return quality


class Vision:
    """One warm CPU session per network. Re-check files and fail closed if removed."""
    def __init__(self, root: Path = ROOT / "models", threads: int = 5):
        self.root = Path(root)
        self.threads = threads
        self.lock = threading.RLock()
        self.loaded = False
        self.cost = 0
        self.calls = {"detector": 0, "pose": 0, "semantics": 0}
        self.meta = [dict(file=f, model=m, input=s, sha256=h) for f, m, s, h in WEIGHTS]
        self.stamps = []

    def _check(self):
        stamps = []
        for entry in self.meta:
            file = self.root / entry["file"]
            try:
                st = file.stat()
                stamps.append((st.st_size, st.st_mtime_ns))
            except OSError as exc:
                self.loaded = False
                raise WeightError(f"未加载 {entry['file']}。请按 README 将模型文件放入 models 后重试。") from exc
        return stamps

    def load(self) -> None:
        with self.lock:
            stamps = self._check()
            if self.loaded and stamps == self.stamps:
                return
            self.loaded = False
            start = perf_counter()
            sessions = []
            for entry in self.meta:
                path = self.root / entry["file"]
                with path.open("rb") as fh:
                    digest = hashlib.file_digest(fh, "sha256").hexdigest()
                if digest != entry["sha256"]:
                    raise WeightError(f"{entry['file']} 校验失败。请按 README 准备同版本权重后重试。")
                if path.suffix == ".npy":
                    self.text = np.load(path, allow_pickle=False)
                    continue
                if path.suffix == ".json":
                    self.actions = list(json.loads(path.read_text("utf-8")))
                    continue
                opts = ort.SessionOptions()
                opts.intra_op_num_threads, opts.inter_op_num_threads = self.threads, 1
                opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
                opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
                opts.log_severity_level = 3
                try:
                    session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
                except Exception as exc:
                    raise WeightError(f"初始化 {entry['file']} 失败，请检查离线运行库或重启工作台。") from exc
                sessions.append(session)
            self.detector, self.pose, self.encoder = sessions
            self.cost = elapsed(start)
            self.stamps = stamps
            self.loaded = True

    def info(self):
        try:
            self.load()
            error = ""
        except (WeightError, OSError) as exc:
            error = str(exc)
        return dict(ready=self.loaded, error=error, models=self.meta, device="CPUExecutionProvider",
                    ort=ort.__version__, threads=self.threads, load_ms=self.cost,
                    calls=self.calls.copy(), detector_threshold=PERSON_THRESHOLD, iou=IOU_THRESHOLD,
                    max_people=MAX_PERSONS, point_threshold=POINT_THRESHOLD)

    def detect(self, rgb: np.ndarray):
        """Top-left letterbox, BGR 0..255, person score = objectness × person confidence."""
        h, w = rgb.shape[:2]
        scale = 640 / max(w, h)
        sw, sh = max(1, int(w * scale)), max(1, int(h * scale))
        image = np.full((640, 640, 3), 114, np.float32)
        image[:sh, :sw] = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_LINEAR)[:, :, ::-1]
        dinput = np.ascontiguousarray(image.transpose(2, 0, 1)[None])
        t = perf_counter()
        raw = self.detector.run(None, {self.detector.get_inputs()[0].name: dinput})[0][0]
        run_ms = elapsed(t)
        self.calls["detector"] += 1
        conf = raw[:, 4] * raw[:, 5]
        selected = conf >= PERSON_THRESHOLD
        p, g, scores = raw[selected], GRID[selected], conf[selected]
        factor = g[:, 2:] * np.array([w / sw, h / sh], np.float32)
        center = (p[:, :2] + g[:, :2]) * factor
        half = np.exp(np.clip(p[:, 2:4], -8, 8)) * (.5 * factor)
        boxes = np.column_stack((center - half, center + half))
        boxes = np.clip(boxes, 0, np.array([w, h, w, h], np.float32))
        big = ((boxes[:, 3] - boxes[:, 1]) > 18) & ((boxes[:, 2] - boxes[:, 0]) > 8)
        boxes, scores = boxes[big], scores[big]
        retained = nms(boxes, scores, IOU_THRESHOLD)
        indices = retained[:MAX_PERSONS]
        summary = dict(anchors=int(len(raw)), passed=int(selected.sum()), nms=len(retained),
                       peak=round(float(conf.max()), 4), used=len(indices), overflow=max(0, len(retained)-len(indices)),
                       resized=[sw, sh])
        return boxes[indices], scores[indices], summary, run_ms

    def keypoints(self, rgb: np.ndarray, boxes: np.ndarray):
        """Top-down affine and batched SimCC. Discard the five cranial channels immediately."""
        if not len(boxes):
            return [], 0
        centers = (boxes[:, :2] + boxes[:, 2:]) / 2
        widths, heights = (boxes[:, 2:] - boxes[:, :2]).T
        px = 1.25 * np.maximum(widths / 192, heights / 256)
        origins = centers - px[:, None] * np.array([96, 128], np.float32)
        crops = []
        for (x0, y0), s in zip(origins, px):
            inv = np.array([[s, 0, x0], [0, s, y0]], np.float32)
            crops.append(cv2.warpAffine(rgb, inv, (192, 256), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP))
        tensor = np.ascontiguousarray(((np.stack(crops) - RGB_MEAN) / RGB_STD).transpose(0, 3, 1, 2))
        t = perf_counter()
        logits = self.pose.run(["simcc_x", "simcc_y"], {"input": tensor})
        run_ms = elapsed(t)
        self.calls["pose"] += 1
        x, y = (arr[:, 5:17] for arr in logits)
        xy = np.stack((x.argmax(-1), y.argmax(-1)), axis=-1).astype(np.float32)
        xy = xy * (.5 * px[:, None, None]) + origins[:, None, :]
        scores = np.minimum(x.max(-1), y.max(-1))
        off = (xy[..., 0] < 0) | (xy[..., 1] < 0) | (xy[..., 0] >= rgb.shape[1]) | (xy[..., 1] >= rgb.shape[0])
        scores[off] = 0
        points = []
        for coords, conf in zip(xy, scores):
            points.append([[round(float(x), 1), round(float(y), 1), round(float(max(s, 0)), 4)]
                           for (x, y), s in zip(coords, conf)])
        return points, run_ms

    @staticmethod
    def regions(people, width, height):
        """Limit semantic inference to at most two disjoint group crops per image."""
        if len(people) < 2:
            return []
        groups = [{i} for i in range(len(people))]
        for i, p in enumerate(people):
            ax, ay, bx, by = p["box"]
            for j, q in enumerate(people[:i]):
                cx, cy, dx, dy = q["box"]
                h = ((by - ay) + (dy - cy)) * .5
                if abs(ax + bx - cx - dx) > 2.3*h or abs(ay + by - cy - dy) > 1.35*h:
                    continue
                group = groups[i] | groups[j]
                for k in group:
                    groups[k] = group
        regions = []
        for group in set(tuple(sorted(s)) for s in groups if len(s) >= 2):
            boxes = np.array([people[i]["box"] for i in group])
            x, y = boxes[:, :2].min(axis=0)
            r, b = boxes[:, 2:].max(axis=0)
            pad = .08 * max(r-x, b-y)
            bounds = [max(0, int(x-pad)), max(0, int(y-pad)), min(width, int(r+pad+1)), min(height, int(b+pad+1))]
            regions.append({"indices": list(group), "bounds": bounds})
        return sorted(regions, key=lambda item: (-len(item["indices"]), item["indices"][0]))[:2]

    def classify(self, image: Image.Image, people: list[dict]):
        """Only retain cosine similarities. Image embeddings are never saved."""
        regions = self.regions(people, *image.size)
        if not regions:
            return [], 0
        crops = [np.asarray(image.crop(item["bounds"]).resize((224, 224), Image.Resampling.BILINEAR))
                 for item in regions]
        tensor = np.ascontiguousarray((np.stack(crops).astype(np.float32) / 127.5 - 1).transpose(0, 3, 1, 2))
        t = perf_counter()
        values = self.encoder.run(["pooler_output"], {"pixel_values": tensor})[0]
        run_ms = elapsed(t)
        self.calls["semantics"] += 1
        values /= np.maximum(1e-8, np.linalg.norm(values, axis=1, keepdims=True))
        sims = np.matmul(values, self.text.reshape(-1, self.text.shape[-1]).T).reshape(len(values), -1, 4)
        scores = sims.mean(axis=-1)
        for item, vec in zip(regions, scores):
            item["scores"] = {key: round(float(v), 5) for key, v in zip(self.actions, vec)}
        return regions, run_ms

    def infer(self, image: Image.Image):
        """No result caching. Input is decoded pixels, never a filename or event label."""
        with self.lock:
            self.load()
            t = perf_counter()
            rgb = np.asarray(image, np.uint8)
            h, w = rgb.shape[:2]
            quality = check_quality(image)
            start = perf_counter()
            boxes, scores, summary, detect_ms = self.detect(rgb)
            dtime = elapsed(start)
            start = perf_counter()
            points, pose_ms = self.keypoints(rgb, boxes)
            ptime = elapsed(start)
            people = []
            for bbox, score, joints in zip(boxes, scores, points):
                people.append(dict(box=[round(float(x), 1) for x in bbox], score=round(float(score), 4),
                                   joints=joints, valid=sum(p[2] >= POINT_THRESHOLD for p in joints)))
            regions, semantic_ms = self.classify(image, people)
            vision_ms = elapsed(t)
            return dict(width=w, height=h, quality=quality, people=people, raw=summary, regions=regions,
                        ms=dict(detector=detect_ms, pose=pose_ms, semantics=semantic_ms,
                                transform=round(max(0,vision_ms-detect_ms-pose_ms-semantic_ms), 2), vision=vision_ms))
