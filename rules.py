"""Geometric, semantic and adjacent-frame evidence. No file names, IDs or labels are inputs."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import hypot
from statistics import mean
from uuid import uuid4

POINT = .27
DEFAULT_THRESHOLD = 68
MAX_GAP_S = 2.0
VERSION = "04.2"
ACTION_NAMES = {"strike": "挥击姿态", "shove": "推挡姿态", "struggle": "拉扯姿态",
                "hug": "拥抱", "play": "嬉闹", "dance": "舞蹈", "stage": "舞台表演",
                "greeting": "招呼或击掌", "neutral": "交谈或同行", "sport": "运动练习"}
POSITIVE = ("strike", "shove", "struggle")
NEGATIVE = ("hug", "play", "dance", "stage", "greeting", "neutral", "sport")


def ramp(v, low, high):
    return min(1., max(0., (v-low)/(high-low)))


def metric_point(points, left, right):
    available = [points[i] for i in (left, right) if points[i][2] >= POINT]
    if not available:
        return None
    return (mean(p[0] for p in available), mean(p[1] for p in available))


@dataclass
class Body:
    idx: int
    box: list
    joints: list
    shoulder: tuple
    hip: tuple
    height: float
    tilt: float
    spread: float
    quality: float

    @property
    def center(self):
        return ((self.hip[0]+self.shoulder[0])/2, (self.hip[1]+self.shoulder[1])/2)


def bodies(frame):
    out = []
    if not frame or frame["quality"]:
        return out
    for idx, person in enumerate(frame["people"]):
        points, box = person["joints"], person["box"]
        sh, hip = metric_point(points, 0, 1), metric_point(points, 6, 7)
        if not sh or not hip or person["valid"] < 5 or box[3]-box[1] < 42:
            continue
        torso = hypot(hip[0]-sh[0], hip[1]-sh[1])
        if torso < .08 * (box[3]-box[1]):
            continue
        height = .72 * (box[3] - box[1]) + .28 * torso * 3.4
        spread = max([abs(points[i][0] - points[i+1][0]) / height
                      for i in [8, 10] if min(points[i][2], points[i+1][2]) >= POINT] or [0])
        out.append(Body(idx, box, points, sh, hip, height, (sh[0]-hip[0])/height,
                        spread, person["score"] * min(1., person["valid"]/9)))
    return out


def segment_distance(point, p, q):
    dx, dy = q[0]-p[0], q[1]-p[1]
    u = min(1., max(0., ((point[0]-p[0])*dx+(point[1]-p[1])*dy)/max(1,dx*dx+dy*dy)))
    return hypot(point[0]-p[0]-u*dx, point[1]-p[1]-u*dy)


def arm_data(me, other):
    side = 1 if other.center[0] > me.center[0] else -1
    arms = []
    for k in (0, 1):
        wrist, elbow = me.joints[k+4], me.joints[k+2]
        if wrist[2] < POINT or elbow[2] < POINT:
            continue
        reach = (wrist[0]-me.shoulder[0])*side/me.height
        ey = (elbow[1] - me.shoulder[1])/me.height
        wy = (wrist[1] - me.shoulder[1])/me.height
        far = (wrist[0]-other.shoulder[0])*side/other.height
        gap = segment_distance(wrist, (other.shoulder[0],other.shoulder[1]-.09*other.height),
                               (other.hip[0],other.hip[1]-.02*other.height)) / other.height
        guard = -.22 <= wy <= .055 and ey > wy + .060 and reach > -.04
        upper = -.15 <= wy <= .225 and -.18 <= (wrist[1]-other.shoulder[1])/other.height <= .31
        aligned = (elbow[0] - me.shoulder[0])*side > -.04*me.height
        arms.append(dict(reach=reach, gap=gap, guard=guard, high=wy < -.085, wrap=far > -.025,
                         active=upper and aligned and reach > .092, xy=wrist[:2]))
    return arms


def legs_reaching(me, other):
    for k in (0, 1):
        foot, knee = me.joints[10+k], me.joints[8+k]
        if min(foot[2], knee[2]) < POINT:
            continue
        lifted = foot[1] < me.hip[1] + .13*me.height and knee[1] < me.hip[1] + .16*me.height
        toward = abs(foot[0] - other.center[0]) < abs(me.hip[0] - other.center[0]) - .19*me.height
        if lifted and toward and segment_distance(foot, other.shoulder, other.hip) < .27*other.height:
            return True
    return False


def shape(a, b):
    h = (a.height + b.height) * .5
    left, right = arm_data(a,b), arm_data(b,a)
    arms = left + right
    active = [v for v in arms if v["active"]]
    dx = abs(a.center[0]-b.center[0])
    dy = abs(a.center[1]-b.center[1])
    return dict(distance=hypot(dx, dy)/h, vertical=dy/h,
                hips=abs(a.hip[0]-b.hip[0])/h, shoulders=abs(a.shoulder[0]-b.shoulder[0])/h,
                reach=max([v["reach"] for v in active] or [0]), gap=min([v["gap"] for v in active] or [1]),
                raised=int(any(v["high"] for v in left))+int(any(v["high"] for v in right)),
                wrap=int(any(v["wrap"] for v in left))+int(any(v["wrap"] for v in right)),
                guards=sum(v["guard"] for v in arms),
                arms=len(active), arms_seen=len(arms), spread=max(a.spread,b.spread),
                tilt=max(abs(a.tilt), abs(b.tilt)), kick=legs_reaching(a,b) or legs_reaching(b,a))


def previous_pair(a,b,prior,frame,previous):
    """One-step same-group geometric assignment. No appearance, identity or retained track."""
    if len(prior) < 2:
        return None
    sx, sy = frame["width"]/previous["width"], frame["height"]/previous["height"]
    if abs(sx/sy - 1) > .07:
        return None
    def error(body, old):
        if not .58 <= old.height*sy/body.height <= 1.65:
            return 1e6
        return hypot(body.center[0] - sx*old.center[0], body.center[1] - sy*old.center[1]) / body.height
    options = sorted((error(a,x)+error(b,y),x.idx,y.idx,x,y)
                     for x in prior for y in prior if x.idx != y.idx)
    if not options:
        return None
    dist,_,_,x,y = options[0]
    if max(error(a,x),error(b,y)) > .34 or (len(options)>1 and options[1][0]-dist < .045):
        return None
    return shape(x,y)


def pair_score(a,b,frame,previous,prior,fight_threshold):
    p = shape(a,b)
    old = previous_pair(a,b,prior,frame,previous)
    extension = max(0., p["reach"] - old["reach"]) if old else 0.
    recoil = max(0., p["shoulders"] - old["shoulders"]) if old else 0.
    tilt_jump = max(0., p["tilt"] - old["tilt"]) if old else 0.
    approach = max(0., old["distance"]-p["distance"]) if old else 0.
    motion = max(extension, recoil, tilt_jump, approach*.36)
    region = next((r for r in frame.get("regions", []) if a.idx in r["indices"] and b.idx in r["indices"]), None)
    sims = region["scores"] if region else {}
    winner = max(sims, key=sims.get) if sims else None
    margin = max(sims[k] for k in POSITIVE)-max(sims[k] for k in NEGATIVE) if sims else 0.
    context = ACTION_NAMES[winner] if winner else "未启用"
    ratio = min(a.height,b.height)/max(a.height,b.height)
    tilt, dist = p["tilt"], p["distance"]
    reach, gap = p["reach"], p["gap"]
    kick = p["kick"]
    reason, hold = [], []
    # Require evidence from both geometry and action. Neither proximity nor a text match is sufficient.
    contact = p["arms"] >= 1 and gap < .305 and reach > .115
    guarded = p["guards"] >= 2 and p["spread"] > .16 and margin >= .006 and dist < .78
    grapple = p["arms"] >= 1 and gap < .16 and margin > .009 and (tilt > .045 or p["spread"] > .2)
    arm_signal = contact or guarded or grapple or kick
    if dist > .95 or p["vertical"] > .51 or ratio < .52:
        hold.append("间距、垂直位置或尺度差异较大，不合并为接触动作")
    if p["arms_seen"] < 1 and not kick:
        hold.append("手腕与肘部缺乏成对可见点")
    if not arm_signal:
        hold.append("手臂未明显伸向对方躯干，也缺少挥击或抬腿证据")
    if p["raised"] == 2 and tilt < .13 and not kick and (p["guards"] < 2 or margin < .012):
        hold.append("双侧手腕均高举，接近击掌或同步动作")
    if (old and old["hips"] < .30 and (old["wrap"] or old["distance"] < .22)
            and recoil > .018 and tilt < .105 and not kick):
        hold.append("前图近距环抱，当前为松开分离，缺少独立冲击证据")
    if (p["hips"] < .285 and (p["wrap"] >= 1 or winner == "hug" or p["distance"] < .20)
            and not kick and not grapple):
        hold.append("髋部近距且手臂环抱或身体重叠，缺少独立冲击证据")
    if winner in ("dance","hug","stage","sport","greeting","play") and margin < -.003:
        hold.append(f"图像语义更接近{context}，抑制疑似提示")
    if margin < -.012 and not kick:
        hold.append("正常互动语义占优")
    if dist < .075 or min(a.quality,b.quality) < .18:
        hold.append("双人分离度或关键点质量不足")
    if winner in ("dance","stage") and tilt < .09 and margin <= 0:
        hold.append("同步或表演线索占优，缺少躯干失衡")
    # Normalized, auditable evidence components. Their sum is not a probability.
    score_parts = {
        "空间": 5 + 10*ramp(dist, .94, .38),
        "指向": max(16*ramp(reach,.08,.29), 14*int(guarded), 17*int(kick)),
        "接触": max(14*ramp(gap,.37,.045), 8*int(guarded), 13*int(kick)),
        "姿态": max(15*ramp(tilt,.013,.105), 13*ramp(p["spread"],.12,.32), 16*int(kick)),
        "双臂": 6*min(1., max(p["arms"],p["guards"])/2),
        "变化": 15*ramp(motion,.012,.105),
        "语义": 24*ramp(margin,-.009,.015) if sims else 0,
    }
    if grapple:
        score_parts["拉扯"] = 8
    if recoil >= .035 and extension >= .028 and contact:
        score_parts["回摆"] = 8
    if old and recoil >= .024 and (extension > .020 or tilt_jump > .021) and contact and p["arms"]>=2:
        score_parts["协同"] = 8
    if not old and arm_signal and margin >= .006 and (p["spread"]>.14 or p["guards"] or tilt>.05):
        score_parts["姿态互证"] = 9
    roi = [min(a.box[0],b.box[0]), min(a.box[1],b.box[1]), max(a.box[2],b.box[2]), max(a.box[3],b.box[3])]
    match = max((v["score"] for v in frame.get("fight",{}).get("candidates",[])
                 if v["label"]=="fight" and iou(roi,v["box"])>.17),default=0.)
    confirmed_reach = (match>fight_threshold and reach>.20 and margin>0 and p["arms"]>=1)
    if (contact and gap > .145 and tilt < .07 and not (kick or guarded or confirmed_reach)
            and not (extension>.022 and recoil>.024)):
        hold.append("尚有明显间隔，缺少独立检测互证或同步躯干回摆")
    if match > fight_threshold and arm_signal:
        score_parts["检测互证"] = round(8+12*match,1)
        reason.append(f"YOLO26m 的 fight 候选与人体交互框重合，检测分 {match:.3f}")
    p["matched_detector"]=match
    score = min(100, round(sum(score_parts.values())))
    if hold:
        score = min(score, 44)
    if kick:
        reason.append("腿部抬高并向对方躯干方向伸展")
    if contact:
        reason.append(f"手腕指向另一躯干，最近投影间隔 {gap:.2f} 倍身高")
    if guarded:
        reason.append("屈肘抬腕伴随较宽站距，语义同时支持对抗姿态")
    if grapple:
        reason.append("腕部与躯干重合，伴有大幅侧倾或跨步及拉扯语义")
    if tilt > .042:
        reason.append(f"肩髋水平偏移 {tilt:.2f} 倍身高，存在侧倾")
    if old and motion > .024:
        reason.append(f"相邻图伸臂增量 {extension:.2f}，肩间距增量 {recoil:.2f} 倍身高")
    if sims:
        reason.append(f"区域语义最接近{context}，相似度差 {margin:+.3f}")
    if not old:
        reason.append("没有可靠的前序位置匹配，只依据当前姿态")
    if not reason:
        reason.append("当前几何变化不足")
    p.update(matched=bool(old), motion=motion, extension=extension, recoil=recoil, margin=margin,
             semantic=winner, ratio=ratio, eligible=not hold)
    features = {k:round(v,4) if isinstance(v,float) else v for k,v in p.items()}
    return dict(pair=[a.idx,b.idx], region=roi, score=score, features=features, reasons=hold+reason,
                parts={k:round(v,1) for k,v in score_parts.items()}, blocked=bool(hold), holds=hold)


def detector_only(frame, threshold, is_sequence):
    raw=frame["fight"]
    found=[]
    for candidate in sorted(raw["candidates"],key=lambda d:-d["score"]):
        if candidate["label"]!="fight" or candidate["score"]<=threshold:
            continue
        if any(iou(v["region"],candidate["box"])>.35 for v in found):
            continue
        reason=f"fight 检测分 {candidate['score']:.3f} 超过 {threshold:.2f}，保留原图坐标供复核"
        found.append(dict(region=candidate["box"],pair=[],score=round(candidate["score"]*100,2),
                          model_score=candidate["score"],features={},parts={},holds=[],blocked=False,
                          reasons=[reason]))
    reasons=[found[0]["reasons"][0] if found else f"fight 峰值 {raw['peak']:.6f} 未超过阈值 {threshold:.2f}",
             "对照模式只测目标检测器，没有独立的多人姿态与动作语义复核。"]
    if not is_sequence:
        reasons.append("单图只给姿态候选，不能补齐前后抓拍。")
    return dict(status=("alert" if is_sequence else "candidate") if found else "clear",
                score=None,threshold=None,hit=bool(found),candidates=found,best=found[0] if found else None,
                reasons=reasons,abstain=False,pair_count=0,detector_threshold=threshold)


def decide(frame, previous=None, threshold=DEFAULT_THRESHOLD, is_sequence=True,fight_threshold=.30):
    """Return strongest pair and all spatially distinct eligible candidates."""
    if not 50 <= threshold <= 95:
        raise ValueError("规则阈值请设为 50 至 95 的整数。")
    result = dict(status="uncertain", score=None, threshold=threshold, hit=False, candidates=[], best=None,
                  reasons=[], abstain=True, pair_count=0)
    if frame["quality"]:
        return dict(result,status="quality",reasons=list(frame["quality"])+["请使用更清晰的图片。"])
    if frame.get("profile")=="shared":
        return detector_only(frame,fight_threshold,is_sequence)
    if not frame["people"]:
        return dict(result,status="empty",reasons=["未检出达到阈值的人体。请确认人物清晰入画。"])
    if len(frame["people"]) == 1:
        return dict(result,status="one",reasons=["只检出一个人体，无法核对双人互动。"])
    prior, current = bodies(previous), bodies(frame)
    if len(current)<2:
        return dict(result,reasons=["可用肩髋及肢体关键点不足，无法稳定分离两人。"])
    pairs = [pair_score(a,b,frame,previous,prior,fight_threshold) for a,b in combinations(current,2)]
    pairs.sort(key=lambda item:item["score"],reverse=True)
    best = pairs[0]
    for p in pairs:
        if p["blocked"] or p["score"]<threshold:
            continue
        if any(set(other["pair"]) & set(p["pair"]) or iou(other["region"],p["region"])>.45
               for other in result["candidates"]):
            continue
        result["candidates"].append(p)
    hit = bool(result["candidates"])
    state = ("alert" if is_sequence else "candidate") if hit else "clear"
    if not hit and all(p["features"]["arms_seen"] < 1 and not p["features"]["kick"] for p in pairs):
        state = "uncertain"
    reasons = list(best["reasons"])
    if not is_sequence:
        reasons.insert(0,"单图只能提供姿态候选，缺少动作过程和前后抓拍。")
    if not hit and not best["blocked"] and state == "clear":
        reasons.insert(0, f"规则分 {best['score']} 低于阈值 {threshold}，动作证据不足。")
    if frame["raw"].get("overflow"):
        reasons.append(f"仅处理检测分最高的 {frame['raw']['used']} 人，可能遗漏边缘互动。")
    return dict(result, status=state, score=best["score"], hit=hit, reasons=reasons, best=best,
                abstain=state=="uncertain",pair_count=len(pairs))


def iou(a,b):
    w,h = (max(0,min(a[i+2],b[i+2])-max(a[i],b[i])) for i in (0,1))
    # Temporal matching uses normalized boxes. Their union is often much smaller
    # than one square unit, even when the two regions coincide exactly.
    union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-w*h
    return w*h/union if union>0 else 0.


class EventAssembler:
    """Incremental k±5 windows. Input order and segment boundaries are validated upstream."""
    def __init__(self):
        self.events = []
        self.frames = []

    def add(self, record, decision, single=False):
        index = len(self.frames)
        self.frames.append(record)
        current = []
        for candidate in decision["candidates"]:
            box = [v/(record["width"] if i%2==0 else record["height"]) for i,v in enumerate(candidate["region"])]
            matches = [(iou(e["recent_region"],box),e) for e in reversed(self.events)
                       if e["segment"]==record["segment"] and e["id"] not in current
                       and index-e["last"]<=4 and record["seconds"]-e["last_s"]<=2.0]
            match = max(matches, key=lambda pair:pair[0],default=(0,None))
            if match[0] >= .20:
                event = match[1]
                event.update(last=index,last_s=record["seconds"],recent_region=box,
                             peak=max(event["peak"],candidate["score"]))
            else:
                event = dict(id="E-"+uuid4().hex[:12].upper(),k=index,segment=record["segment"],
                             kind="candidate" if single else "event",last=index,last_s=record["seconds"],
                             recent_region=box,peak=candidate["score"],trigger=candidate,slots=[])
                self.events.append(event)
            current.append(event["id"])
        for event in self.events:
            if event["slots"] and index>event["k"]+5:
                continue
            k = event["k"]
            event["slots"] = [pos if 0<=pos<len(self.frames) and self.frames[pos]["segment"]==event["segment"] else None
                              for pos in range(k-5,k+6)]
        return current
