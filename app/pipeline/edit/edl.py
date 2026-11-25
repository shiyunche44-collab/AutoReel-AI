"""时间线(EDL):把分镜 + 旁白字级时间 + 素材,编成一份 Remotion 能直接合成的 JSON。

这里全是纯计算(取材通过注入的 `pick` 回调),配单测。时间一律是**全片绝对秒**。

剪辑规则(对标剪映「图文成片」/ 抖音信息类竖屏):

1. **刀口跟着话走，节奏快慢交替**(`Pacing`,对标讲解片的刀长分布，见 targets.py):
   带数字的分句是重音(`accent_starts`),目标刀长附近有重音开口就落在它上面，让数字和新画面
   一起出来;没有就吸到最近的分句开口(下一分句第一个字念出的时刻，用 `char_t`;没量过按字数
   比例),再没有才在句中下刀。目标刀长按 `Pacing.rhythm` 的循环取，只决定"大概多长";
   换章第一刀、压着整屏数据的拍不快切;静图一刀不超过 `Pacing.still_max`;整体随 pace 伸缩。
   成片里刀口再吸配乐拍点(`snap_cuts`,project 里做)。
2. **每刀按它那半句取材**:`pick` 拿到的是这一刀时间内念到的原文，取材时用它做细节匹配
   (`library.fill(detail=...)`),不再整拍共用一组背景。分句标点换成空格再交给取材：刀口
   已经在这里定了，别让取材再按逗号把长镜头拆开。
3. **开头 `HOOK_SECONDS` 秒是钩子**:每刀约 `Pacing.hook_shot` 秒 + 大标题，首刀白闪。
4. **转场克制**:章内一律硬切(含进出概念动画 / 机构画面);只有换章用一刀甩切(whip);
   首刀硬切，不闪白。
5. **非实拍不连着霸屏**(`break_long_runs`):概念动画 / 机构画面连续超过 `NON_FOOTAGE_MAX`
   秒，就在分句开口切出去约 `CUTAWAY` 秒实拍(按那半句取材),再切回动画接着放。
6. **运镜克制**:视频保留原生运动，只加 ≤3% 的缓推;静图朝主体慢推。

包装(博主风,对标抖音头部说车号,见 docs/edit-v2.md「包装」;剪辑重构阶段 1 起只有这一套):
满屏实拍;关键数字 / 判断句上左上角粗斜体大字(`headline`),由分镜里核对过的数据挑,
相邻至少 `HEADLINE_GAP` 秒、每拍至多一条;参数多的面板拍改成整屏图表;换章出
`CHAPTER_CARD_SECONDS` 秒的章节卡;视频只做 ≤3% 的缓推(`drift`)、静图朝主体慢推(`push_slow`)。
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import Any

#: 一刀里拼接的几段素材,每段至少这么长;更短的尾巴并进前一段
MIN_PIECE = 0.5
#: 钩子段:开头多少秒(每刀多长见 `Pacing.hook_shot`)
HOOK_SECONDS = 3.0
#: 这些版式用逐拍渲染好的成品整段放(代码画的卡片 / 动画,不需要再取材)
PRERENDERED = frozenset(("card", "concept", "mech"))
#: 这几种数据卡改由 Remotion 画(素材带上压一张玻璃卡),不再用逐拍渲染的整屏卡
REMOTION_CARDS = frozenset(("spec", "compare", "bars", "timeline"))
#: 分句断点:在这些标点之后下刀
CLAUSE_BREAKS = "，。！？；：、,.!?;:"
#: 章节卡停留多久
CHAPTER_CARD_SECONDS = 1.0
#: 大字:相邻两条(含钩子、大数字)至少隔多久;每条停留的上下限
HEADLINE_GAP = 6.0
HEADLINE_MIN = 1.2
HEADLINE_MAX = 4.0
#: 面板拍至少这么多行数据才改成整屏图表,更少的挑一行上大字
CHART_MIN_ROWS = 3
#: 非实拍(概念动画 / 机构画面 / 逐拍兜底)连续上屏最长多少秒，超过就切出去一刀实拍
NON_FOOTAGE_MAX = 6.0
#: 切出去的实拍多长(落在分句开口上，允许在这个范围里浮动)
CUTAWAY = 2.0
CUTAWAY_RANGE = (1.5, 2.8)
#: 切回动画后剩下不到这么长，就不切回(实拍一直放到这一拍结束)
CUTAWAY_TAIL = 1.0
#: 运镜:视频缓推、静图朝主体慢推(Remotion 里都是缓动曲线)
MOTION_VIDEO = "drift"
MOTION_STILL = "push_slow"

Pick = Callable[[Any, float, str, str], list[Mapping[str, Any]]]


# --------------------------------------------------------------------------
# 数据结构
# --------------------------------------------------------------------------
@dataclass
class Clip:
    """视频轨上的一刀。`src` 是本地文件路径(合成前由 render 换成 public 里的文件名)。"""
    start: float
    dur: float
    kind: str  # video / still / beat(逐拍成品,整屏放)
    src: str
    src_in: float = 0.0
    motion: str = "none"
    transition: str = "cut"  # cut / whip(换章);老时间线里的 flash / zoom 按硬切画
    crop_edge: float = 0.0
    crop_bottom: float = 0.0
    beat: int = -1
    text: str = ""
    item_id: str = ""
    #: 这半句点到了可看的东西(视角 / 部件),应当对题
    need: bool = False
    #: 对上题的依据:view / detail;空 = 没对上(或不需要)
    match: str = ""
    #: 怎么挑出来的:rank(排序第一)/ llm(文字模型复选)/ fallback(逐拍成品兜底)
    via: str = ""
    #: 这一刀的取材键「拍号:第几刀」:同一刀拼的几段共用。重排时间线按它复用 / 换掉取材
    key: str = ""
    #: 使用记录(materials_used / 来源声明 / 复盘特征都从时间线派生,见 explainer.footage)
    source_url: str = ""
    platform: str = ""
    license_status: str = ""
    third_party: bool = False
    #: 竖屏裁切窗口定死的中心(占原片宽度):窗口外有主持人,不平移、不按画面重算(`person_crop`)。
    #: -1 = 自动(`reframe.plan`)
    lock: float = -1.0


@dataclass
class Overlay:
    start: float
    dur: float
    #: hook / headline / stat / card / chapter_card
    type: str
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class Timeline:
    width: int
    height: int
    fps: int
    duration: float
    title: str = ""
    accent: str = "#FF5A1F"
    clips: list[Clip] = field(default_factory=list)
    overlays: list[Overlay] = field(default_factory=list)
    captions: list[dict[str, Any]] = field(default_factory=list)
    chapters: list[dict[str, Any]] = field(default_factory=list)
    #: 视觉包配色 / 字幕样式(looks.Look → Remotion),见 project.theme_of
    theme: dict[str, Any] = field(default_factory=dict)
    #: 配乐编排(`edit/music.plan` 的结果,可 JSON 化);不进 Remotion props,只给混音用
    music: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @classmethod
    def from_props(cls, d: Mapping[str, Any]) -> Timeline:
        """`to_props()` 的逆(edit_timeline.json 读回来重合成用;多余的键忽略)。"""
        clip_keys = set(Clip.__dataclass_fields__)
        return cls(
            width=int(d["width"]), height=int(d["height"]), fps=int(d["fps"]),
            duration=float(d["duration"]), title=str(d.get("title") or ""),
            accent=str(d.get("accent") or "#FF5A1F"),
            clips=[Clip(**{k: v for k, v in c.items() if k in clip_keys}) for c in d.get("clips") or []],
            overlays=[Overlay(float(o["start"]), float(o["dur"]), str(o["type"]), dict(o.get("props") or {}))
                      for o in d.get("overlays") or []],
            captions=list(d.get("captions") or []), chapters=list(d.get("chapters") or []),
            theme=dict(d.get("theme") or {}), music=dict(d.get("music") or {}),
            notes=list(d.get("notes") or []))

    def to_props(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("notes", None)
        return d

    def match_stats(self) -> dict[str, Any]:
        """对题率:半句点到了可看东西的那些刀里,有几刀画面对上了。
        取不到素材、退回逐拍成品的刀(fallback)不计入,单独计数。"""
        need = [c for c in self.clips if c.need]
        hit = [c for c in need if c.match]
        return {"need": len(need), "hit": len(hit),
                "rate": round(len(hit) / len(need), 3) if need else None,
                "claude": sum(1 for c in self.clips if c.via == "claude"),
                "fallback": sum(1 for c in self.clips if c.via == "fallback")}

    def cut_times(self) -> list[float]:
        return [c.start for c in self.clips[1:]]

    def transitions_at(self, kinds: Sequence[str]) -> list[float]:
        return [c.start for c in self.clips if c.transition in kinds and c.start > 0]


# --------------------------------------------------------------------------
# 配乐对拍(见 edit/music.py)
# --------------------------------------------------------------------------
#: 钩子收尾那一刀:在 HOOK_SECONDS 前后这个范围里找
HOOK_CUT_WINDOW = (-0.5, 1.5)


def hook_cut(tl: Timeline) -> float:
    """钩子收尾的那个切点(配乐 drop、开场音效都对它):HOOK_SECONDS 附近最近的一刀,
    附近没有切点就用 HOOK_SECONDS 本身(片子更短时取片长)。"""
    lo, hi = HOOK_SECONDS + HOOK_CUT_WINDOW[0], HOOK_SECONDS + HOOK_CUT_WINDOW[1]
    near = [t for t in tl.cut_times() if lo <= t <= hi]
    if near:
        return min(near, key=lambda t: abs(t - HOOK_SECONDS))
    return min(HOOK_SECONDS, tl.duration)


def snap_cuts(tl: Timeline, beats: Sequence[float], tol: float,
              kinds: Sequence[str] | None = None) -> list[tuple[float, float]]:
    """切点吸到 ±`tol` 秒内最近的拍点上(原地改时间线),返回 [(原时刻, 新时刻)]。
    `kinds`:只吸这几种转场的切点(None = 全部)。

    前一刀跟着伸缩,和这一刀同时起的叠加层(章节卡、章节首拍的大字)一起挪、结尾不动;
    旁白和字幕不动(画面早 / 晚零点一几秒换,听感上是正常的 J / L 切)。
    整屏成品(`beat`)和取不到素材时退回的逐拍成品切片(`via="fallback"`)长度正好到文件尾,
    不往后拉长;后一刀往前拉长时入点跟着往前挪,
    入点不够挪就不吸(往后挪时入点也往后,画面和旁白的对位不变)。
    吸完前后两刀都至少留 `MIN_PIECE` 秒。"""
    import bisect

    beats = sorted(float(b) for b in beats)
    moved: list[tuple[float, float]] = []
    if not beats:
        return moved
    for i in range(1, len(tl.clips)):
        cur, prev = tl.clips[i], tl.clips[i - 1]
        if kinds is not None and cur.transition not in kinds:
            continue
        if abs(prev.start + prev.dur - cur.start) > 0.01:
            continue
        t = cur.start
        k = bisect.bisect_left(beats, t)
        near = [beats[j] for j in (k - 1, k) if 0 <= j < len(beats)]
        target = min(near, key=lambda b: abs(b - t))
        d = round(target - t, 3)
        if abs(d) < 0.01 or abs(d) > tol:
            continue
        if d > 0 and (prev.kind == "beat" or prev.via == "fallback"):
            continue  # 整屏成品 / 逐拍成品切片往后拉长会放到文件外面
        if d < 0 and cur.kind != "still" and cur.src_in < -d - 1e-6:
            continue  # 入点前面没有素材可补
        if prev.dur + d < MIN_PIECE or cur.dur - d < MIN_PIECE:
            continue
        prev.dur = round(prev.dur + d, 3)
        cur.start, cur.dur = round(target, 3), round(cur.dur - d, 3)
        if cur.kind != "still":
            cur.src_in = round(max(0.0, cur.src_in + d), 3)
        for o in tl.overlays:
            if abs(o.start - t) < 0.01 and o.dur - d > 0.2:
                o.start, o.dur = round(target, 3), round(o.dur - d, 3)
        moved.append((round(t, 3), round(target, 3)))
    return moved


def snap_whips(tl: Timeline, beats: Sequence[float], tol: float) -> list[tuple[float, float]]:
    """只吸换章 whip 的切点(`snap_cuts` 的特例)。"""
    return snap_cuts(tl, beats, tol, kinds=("whip",))


# --------------------------------------------------------------------------
# 字级时间
# --------------------------------------------------------------------------
def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def char_time(cue: Any, i: int) -> float:
    """cue 原文第 i 个字念出的全片绝对秒。没量过(`char_t` 缺失或长度不符)按字数比例。"""
    start, end = float(_get(cue, "start")), float(_get(cue, "end"))
    text = str(_get(cue, "text") or "")
    ct = _get(cue, "char_t")
    if ct and len(ct) == len(text) and 0 <= i < len(text):
        return start + float(ct[i])
    n = max(1, len(text))
    return start + (end - start) * max(0, min(i, n)) / n


def clause_starts(cue: Any) -> list[float]:
    """一句里每个分句开口的时刻(含句首)。"""
    text = str(_get(cue, "text") or "")
    out = [float(_get(cue, "start"))]
    for i, ch in enumerate(text[:-1]):
        if ch in CLAUSE_BREAKS:
            # 小数点、千分位不是断点
            if ch in ".,:" and i > 0 and text[i - 1].isdigit() and text[i + 1].isdigit():
                continue
            out.append(char_time(cue, i + 1))
    return out


def accent_starts(cue: Any) -> list[float]:
    """重音分句的开口:分句里有数字(参数、价格、时间)的，刀口落在它上面，数字和新画面一起出来。"""
    text = str(_get(cue, "text") or "")
    starts = [0] + [i + 1 for i, ch in enumerate(text[:-1]) if ch in CLAUSE_BREAKS
                    and not (ch in ".,:" and i > 0 and text[i - 1].isdigit()
                             and text[i + 1].isdigit())]
    out = []
    for k, i in enumerate(starts):
        j = starts[k + 1] if k + 1 < len(starts) else len(text)
        if any(ch.isdigit() for ch in text[i:j]):
            out.append(char_time(cue, i))
    return out


#: 切点做过 3 位小数取整:比较时留这点余量,免得刀口那个字被算进上一刀
_EPS = 0.005


def spoken_between(cues: Sequence[Any], a: float, b: float) -> str:
    """[a, b) 之间念到的原文。"""
    parts: list[str] = []
    for c in cues:
        s, e = float(_get(c, "start")), float(_get(c, "end"))
        if e <= a or s >= b:
            continue
        text = str(_get(c, "text") or "")
        chars = [ch for i, ch in enumerate(text) if a - _EPS <= char_time(c, i) < b - _EPS]
        parts.append("".join(chars))
    return "".join(parts).strip(CLAUSE_BREAKS + " ")


# --------------------------------------------------------------------------
# 下刀
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Pacing:
    """下刀节奏(秒)。默认值对标讲解 4 条(targets.py:正片每刀 p10 0.75 / 中位 1.7 / p90 3.5,
    19–32% 的镜头短于 1.2 秒;钩子段每刀 1.4–3.1)。快慢交替，不是匀速。

    `rhythm`:正片刀长的目标循环，全片接着数(不按拍重来);排序后 p10 0.8 / 中位 1.7 / p90 4.0,
    3/10 短于 1.2 秒。拍尾截断、静图切开会把分布往短处拉：真实分镜 + 假取材(1/5 静图)试排
    三条片，正片 p10 0.8 / 中位 1.7–1.8 / p90 3.2–3.6,22–25% 短于 1.2 秒。

    同章、同视角的相邻实拍拍连成一段下刀(`_joins`),长镜头可以跨过拍界：横屏一拍中位才
    2.6–3.0 秒，按拍切的话 p90 只到 2.8。"""
    rhythm: tuple[float, ...] = (1.8, 0.8, 0.7, 2.6, 1.6, 4.2, 0.9, 1.5, 2.2, 3.8)
    #: 钩子段每刀：开头 HOOK_SECONDS 秒里的钩子拍不到它就一刀，长一些切两刀(对标钩子段
    #: 中位 2.8,前 5 秒多是 2 个镜头;计划里写的 0.6–1.2 秒快切在对标片里找不到)
    hook_shot: float = 2.5
    #: 换章后第一刀至少这么长(章节卡压在上面，别在卡上闪切)
    chapter_open: float = 2.2
    #: 压着整屏数据(大数字 / 图表)的拍，下面的实拍每刀至少这么长
    calm: float = 2.0
    #: 静图一刀最长(更长的切开，后半段另取一刀);不随 pace 伸缩
    still_max: float = 2.5
    #: 刀长下限(pace 再快也不低于它)
    floor: float = 0.6
    #: 拍尾剩不到这么长就并进上一刀(拍尾的碎刀不是节奏,是截断)
    tail: float = 1.2
    #: 吸分句开口的容差 = 目标刀长 × 它,至少 `snap_min` 秒
    snap: float = 0.35
    snap_min: float = 0.2

    def scaled(self, pace: float) -> Pacing:
        """按 pace 旋钮伸缩(`knobs.piece_seconds()` ÷ mid 的值):刀长目标都乘上它,
        下限、静图上限、吸附容差不变。"""
        pace = max(0.3, float(pace))
        if abs(pace - 1.0) < 1e-6:
            return self
        return Pacing(rhythm=tuple(max(self.floor, round(x * pace, 3)) for x in self.rhythm),
                      hook_shot=max(self.floor, round(self.hook_shot * pace, 3)),
                      chapter_open=round(self.chapter_open * pace, 3),
                      calm=round(self.calm * pace, 3), still_max=self.still_max,
                      floor=self.floor, tail=self.tail, snap=self.snap, snap_min=self.snap_min)


def rhythm_cuts(start: float, end: float, candidates: Sequence[float], pacing: Pacing,
                phase: int, *, first_min: float = 0.0, calm: bool = False,
                accents: Sequence[float] = ()) -> tuple[list[tuple[float, float]], int]:
    """在 [start, end) 里按内容下刀，目标刀长按 `pacing.rhythm` 的循环(从第 `phase` 个接着数)。

    每刀目标 T:[0.6T, 1.5T] 里有重音开口(`accents`,带数字的分句)就落在第一个上;否则离目标
    ±max(snap_min, snap×T) 内有分句开口(`candidates`)就落在最近的开口上;都没有才在句中按 T
    下刀。剩下不到 T + tail 的整段给最后一刀(拍尾不切碎刀)。
    `first_min`:第一刀至少这么长(换章);`calm`:每刀至少 `pacing.calm`。返回 (刀, 新 phase)。"""
    if end - start <= 0:
        return [], phase
    floor, tail = pacing.floor, max(pacing.floor, pacing.tail)
    cands = sorted(t for t in candidates if start + floor <= t <= end - tail + 1e-6)
    hot = sorted(t for t in accents if start + floor <= t <= end - tail + 1e-6)
    out: list[tuple[float, float]] = []
    a = start
    while True:
        t = pacing.rhythm[phase % len(pacing.rhythm)]
        phase += 1
        if not out and first_min:
            t = max(t, first_min)
        if calm:
            t = max(t, pacing.calm)
        want = a + t
        if want >= end - tail - 1e-6:
            out.append((a, end))
            break
        lo = a + max(floor, 0.6 * t)
        acc = [c for c in hot if lo - 1e-6 <= c <= a + 1.5 * t]
        tol = max(pacing.snap_min, pacing.snap * t)
        near = [c for c in cands if c >= a + floor - 1e-6 and abs(c - want) <= tol]
        if acc:
            b = acc[0]
        else:
            b = min(near, key=lambda c: abs(c - want)) if near else want
        out.append((a, b))
        a = b
    return [(round(x, 3), round(y, 3)) for x, y in out], phase


def plan_cuts(start: float, end: float, candidates: Sequence[float], *,
              min_shot: float, max_shot: float) -> list[tuple[float, float]]:
    """在 [start, end) 里挑切点:优先落在 `candidates`(分句开口),每刀 [min, max] 秒(钩子段用)。

    贪心:离上一刀满 `min_shot` 的第一个候选就下刀;两候选之间超过 `max_shot` 的段均分。
    最后一刀不足 `min_shot` 时并进前一刀。
    """
    if end - start <= 0:
        return []
    cands = sorted(t for t in candidates if start + min_shot <= t <= end - min_shot + 1e-6)
    cuts = [start]
    for t in cands:
        if t - cuts[-1] >= min_shot:
            cuts.append(t)
    cuts.append(end)
    out: list[tuple[float, float]] = []
    for a, b in zip(cuts, cuts[1:], strict=False):
        n = max(1, math.ceil((b - a) / max_shot - 1e-9))
        step = (b - a) / n
        out += [(a + k * step, a + (k + 1) * step) for k in range(n)]
    if len(out) > 1 and out[-1][1] - out[-1][0] < min_shot - 1e-6:
        last = out.pop()
        out[-1] = (out[-1][0], last[1])
    return [(round(a, 3), round(b, 3)) for a, b in out]


# --------------------------------------------------------------------------
# 叠加层
# --------------------------------------------------------------------------
def _rows(ov: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for r in ov.get("rows") or []:
        if not isinstance(r, Mapping):
            continue
        vals = r.get("values") or [r.get("value", "")]
        rows.append({"label": str(r.get("label") or ""), "value": str(vals[0] if vals else ""),
                     "basis": str(r.get("basis") or ""),
                     "at": float(r["at"]) if isinstance(r.get("at"), (int, float)) else None})
    return rows


def remotion_card(spec: Any) -> bool:
    return spec.layout == "card" and (spec.card or {}).get("kind") in REMOTION_CARDS \
        and bool((spec.card or {}).get("rows"))


def _num(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))
    return float(m.group(0)) if m else None


def card_overlay(spec: Any, start: float, dur: float) -> Overlay:
    """核对过事实的数据卡(cards.ground 的产物)→ Remotion 卡片层。柱状图预先解析出数值。"""
    card = spec.card or {}
    rows = []
    for r in card.get("rows") or []:
        vals = [str(v) for v in (r.get("values") or [])]
        rows.append({"label": str(r.get("label") or ""), "values": vals,
                     "tag": str(r.get("tag") or ""),
                     "at": float(r["at"]) if isinstance(r.get("at"), (int, float)) else None,
                     "num": _num(vals[0]) if vals else None})
    return Overlay(start, dur, "card", {"kind": card["kind"], "title": str(card.get("title") or ""),
                                        "columns": [str(c) for c in card.get("columns") or []][:2],
                                        "rows": rows, "source": str(card.get("source") or "")})


def _row_at(row: Mapping[str, Any]) -> float | None:
    at = row.get("at")
    return float(at) if isinstance(at, (int, float)) else None


def panel_chart(ov: Mapping[str, Any], start: float, dur: float) -> Overlay:
    """面板拍(核对过的参数行)→ 整屏参数图表(和 `card_overlay` 同一形状,kind=spec)。"""
    rows = [{"label": r["label"], "values": [r["value"]], "tag": r["basis"], "at": r["at"],
             "num": _num(r["value"])} for r in _rows(ov)[:5]]
    return Overlay(start, dur, "card", {"kind": "spec", "title": str(ov.get("title") or ""),
                                        "columns": [], "rows": rows,
                                        "source": str(ov.get("source") or "")})


def _headline(start: float, end: float, at: float, lines: Sequence[str],
              kicker: str = "") -> Overlay | None:
    """一条大字:念到它时(拍内 `at` 秒)上屏,停到这拍结束,至多 `HEADLINE_MAX` 秒。"""
    shown = [str(x).strip() for x in lines if str(x).strip()][:2]
    a = round(start + max(0.0, at), 3)
    b = min(end, a + HEADLINE_MAX)
    if not shown or b - a < HEADLINE_MIN:
        return None
    return Overlay(a, round(b - a, 3), "headline", {"lines": shown, "kicker": kicker})


def beat_overlays(spec: Any, start: float, dur: float) -> list[Overlay]:
    """一拍的叠加层:大字 / 大数字 / 整屏图表(数据都在分镜阶段核对过,这里只挑和换形状)。

    - highlight:第一行上大字,第二行做副标;
    - stat:大数字压在压暗的实拍上(不再整屏纯黑);
    - panel:行数够就整屏图表,不够挑第一个带数字的行上大字(标签做眉题),念到它时上屏。"""
    ov = dict(spec.overlay or {})
    end = start + dur
    layout = spec.layout
    if layout == "highlight" and ov.get("lines"):
        h = _headline(start, end, 0.1, [str(x) for x in ov["lines"]])
        return [h] if h else []
    if layout == "stat" and ov.get("value"):
        at = float(ov["at"]) if isinstance(ov.get("at"), (int, float)) else 0.2
        return [Overlay(start, dur, "stat", {"label": str(ov.get("label") or ""),
                                             "value": str(ov["value"]),
                                             "note": str(ov.get("note") or ""),
                                             "at": round(min(at, max(0.0, dur - 0.6)), 3)})]
    if layout == "panel" and ov.get("rows"):
        rows = _rows(ov)
        if len(rows) >= CHART_MIN_ROWS:
            return [panel_chart(ov, start, dur)]
        for r in rows:
            if _num(r["value"]) is not None:
                at = _row_at(r)
                h = _headline(start, end, max(0.0, at - 0.15) if at is not None else 0.1,
                              [r["value"]], kicker=r["label"])
                return [h] if h else []
    return []


def space_headlines(overlays: Sequence[Overlay], gap: float = HEADLINE_GAP) -> list[Overlay]:
    """大字限流:钩子 / 大数字 / 图表都留着(那是这一拍的内容),
    大字和前后的大字、钩子、大数字至少隔 `gap` 秒;压在图表上的不要,章节卡没走就等它走。
    章节第一拍就是大数字 / 图表时不出章节卡(两层会叠在一起,换章的 whip 已经交代了换章)。"""
    full = [(o.start, o.start + o.dur) for o in overlays if o.type in ("stat", "card")]
    keep = [o for o in overlays if o.type != "headline"
            and not (o.type == "chapter_card"
                     and any(s0 < o.start + o.dur and o.start < e0 for s0, e0 in full))]
    marks = [o.start for o in keep if o.type in ("hook", "stat")]
    busy = [(o.start, o.start + o.dur) for o in keep if o.type in ("card", "chapter_card")]
    out = list(keep)
    for o in sorted((o for o in overlays if o.type == "headline"), key=lambda o: o.start):
        a, b = o.start, o.start + o.dur
        for s0, e0 in busy:
            if s0 - 0.05 <= a < e0:
                a = e0 + 0.05
        if b - a < HEADLINE_MIN or any(s0 < b and a < e0 for s0, e0 in busy):
            continue
        if any(abs(a - t) < gap for t in marks):
            continue
        marks.append(a)
        out.append(Overlay(round(a, 3), round(b - a, 3), o.type, o.props))
    return sorted(out, key=lambda o: o.start)


# --------------------------------------------------------------------------
# 组装
# --------------------------------------------------------------------------
def _chapters(specs: Sequence[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    t = 0.0
    for s in specs:
        name = s.chapter or s.section or "正片"
        if out and out[-1]["name"] == name:
            out[-1]["end"] = round(t + s.duration, 3)
        else:
            out.append({"name": name, "start": round(t, 3), "end": round(t + s.duration, 3)})
        t += s.duration
    return out


def _role(chapter_idx: int, n_chapters: int) -> str:
    if chapter_idx == 0:
        return "hook"
    return "ending" if chapter_idx == n_chapters - 1 else "body"


def _calm(spec: Any) -> bool:
    """这一拍压着整屏数据(大数字 / Remotion 图表 / 面板图表):下面的实拍不快切。"""
    ov = spec.overlay or {}
    if remotion_card(spec) or (spec.layout == "stat" and ov.get("value")):
        return True
    return spec.layout == "panel" and len(_rows(ov)) >= CHART_MIN_ROWS


def _joins(a: Any, b: Any) -> bool:
    """后一拍 b 能不能和前一拍 a 连成一段一起下刀(长镜头跨过拍界):同章、同视角(都标了)、
    都不压整屏数据。只看分镜,不看素材:回放 / 换刀时分段不变。"""
    name_a = a.chapter or a.section or "正片"
    name_b = b.chapter or b.section or "正片"
    return (name_a == name_b and bool(a.view) and a.view == b.view
            and not _calm(a) and not _calm(b))


_BREAKS_RE = re.compile(f"[{re.escape(CLAUSE_BREAKS)}]+")


def pick_text(text: str) -> str:
    """交给取材的半句:分句标点换成空格(刀口在这里定好了,取材别再按逗号拆开一刀)。"""
    return _BREAKS_RE.sub(" ", text).strip()


def _hook_lines(spec: Any, title: str) -> list[str]:
    ov = spec.overlay or {}
    lines = [str(x) for x in (ov.get("lines") or []) if str(x).strip()]
    if lines:
        return lines[:2]
    return [title] if title else []


#: 开场大字之后，同一拍的关键词贴纸至少还要留多久才上屏
AFTER_HOOK_MIN = 0.8


def _after_hook(own: list[Overlay], hook_end: float) -> list[Overlay]:
    """开场大字已经用了这一拍的关键词：同一拍的关键词贴纸挪到大字之后，剩得太短就不上。
    两层同时上屏会是一张贴纸压在同样的大字上(SU7 实测：「单挡够用」重影 3 秒)。"""
    if hook_end <= 0:
        return own
    out: list[Overlay] = []
    for o in own:
        if o.type not in ("keyword", "headline") or o.start >= hook_end:
            out.append(o)
            continue
        rest = o.start + o.dur - hook_end
        if rest >= AFTER_HOOK_MIN:
            out.append(Overlay(round(hook_end, 3), round(rest, 3), o.type, dict(o.props)))
    return out


def build_timeline(specs: Sequence[Any], cues: Sequence[Any], *, size: tuple[int, int],
                   fps: int, pick: Pick, beat_files: Mapping[int, str], title: str = "",
                   accent: str = "#FF5A1F", captions: Sequence[Mapping[str, Any]] = (),
                   outro: tuple[str, float] | None = None,
                   pacing: Pacing | None = None) -> Timeline:
    """分镜(已按 TTS 定好时长) + 旁白 cue → 时间线。

    `pick(spec, seconds, text, role)` 返回取材片段([{kind, path, start, length, ...}]),
    一刀可能拿到几段(池子里没有够长的),按顺序铺满这一刀。同一拍第 n 次调用 = 这一拍的
    第 n 刀(取材键「拍号:n」,见 `Clip.key`);静图超长切开时,后半段算新的一刀、再调一次。
    `beat_files`:拍号 → 逐拍渲染的成品(整屏卡片 / 概念动画 / 机构画面,以及取不到素材时兜底)。
    `pacing`:下刀节奏(默认 `Pacing()`;pace 旋钮由调用方 `Pacing.scaled` 好再传进来)。
    """
    pacing = pacing or Pacing()
    phase = 0
    beats = [s for s in specs if s.duration > 0]
    chapters = _chapters(beats)
    total = round(sum(s.duration for s in beats), 3)
    tl = Timeline(width=size[0], height=size[1], fps=fps, duration=total, title=title,
                  accent=accent, captions=list(captions), chapters=chapters)
    by_beat: dict[int, list[Any]] = {}
    for c in cues:
        by_beat.setdefault(int(_get(c, "shot_idx", -1)), []).append(c)
    bounds: list[tuple[float, float]] = []
    t = 0.0
    for s in beats:
        bounds.append((round(t, 3), round(t + s.duration, 3)))
        t += s.duration

    def footage(s: Any) -> bool:
        return not (s.layout in PRERENDERED and beat_files.get(s.idx) and not remotion_card(s))

    ch_idx = -1
    calls: dict[int, int] = {}
    i = 0
    while i < len(beats):
        s = beats[i]
        start, end = bounds[i]
        name = s.chapter or s.section or "正片"
        new_chapter = ch_idx < 0 or chapters[ch_idx]["name"] != name
        if new_chapter:
            ch_idx += 1
            if ch_idx > 0:
                tl.overlays.append(Overlay(start, min(CHAPTER_CARD_SECONDS, end - start),
                                           "chapter_card", {"n": ch_idx, "name": name,
                                                            "total": len(chapters) - 1}))
        role = _role(ch_idx, len(chapters))

        if not footage(s):
            tl.clips.append(Clip(start, round(end - start, 3), "beat", beat_files[s.idx],
                                 transition="whip" if tl.clips and new_chapter else "cut",
                                 beat=s.idx))
            i += 1
            continue

        # 同章、同视角的相邻实拍拍连成一段一起下刀:长镜头可以跨过拍界(钩子段不连)
        last = i
        if start >= HOOK_SECONDS:
            while (last + 1 < len(beats) and footage(beats[last + 1])
                   and _joins(beats[last], beats[last + 1])):
                last += 1
        run = list(range(i, last + 1))
        run_end = bounds[last][1]
        mine = [c for x in run for c in by_beat.get(beats[x].idx, [])]
        cands = [x for c in mine for x in clause_starts(c)] + [bounds[x][0] for x in run[1:]]
        accents = [x for c in mine for x in accent_starts(c)]
        hook_end = start  # 钩子段(开头 HOOK_SECONDS 秒)单独切,之后按节奏切
        if start < HOOK_SECONDS:
            hook_end = min(end, HOOK_SECONDS)
            if hook_end - start < pacing.hook_shot * 0.6:
                hook_end = start  # 钩子只剩一小截落在这一拍:不单切,这一拍直接按正片切
            elif end - hook_end < pacing.hook_shot:
                hook_end = end  # 钩子之后只剩一小截:并进钩子,别切出一闪而过的碎刀
        spans: list[tuple[float, float]] = []
        if hook_end > start:
            spans += plan_cuts(start, hook_end, [], min_shot=pacing.hook_shot * 0.6,
                               max_shot=pacing.hook_shot)
        if run_end > hook_end:
            body, phase = rhythm_cuts(hook_end, run_end, cands, pacing, phase,
                                      first_min=pacing.chapter_open if new_chapter and ch_idx > 0
                                      else 0.0, calm=_calm(s), accents=accents)
            spans += body
        first = True
        while spans:
            a, b = spans.pop(0)
            # 这一刀归刀头所在的那一拍(取材按它的分镜、取材键用它的拍号)
            o = next(x for x in reversed(run) if bounds[x][0] <= a + _EPS)
            own = beats[o]
            k = calls.get(own.idx, 0)
            calls[own.idx] = k + 1
            text = spoken_between(mine, a, b) or (own.narration_zh or "")
            got = [p for p in pick(own, b - a, pick_text(text), "hook" if a < HOOK_SECONDS else role)
                   if p.get("path")]
            if not got:
                # 取不到素材:退回逐拍成品对应的那一段(跨拍的刀按拍界分开取)
                parts = [(x, max(a, bounds[x][0]), min(b, bounds[x][1])) for x in run
                         if bounds[x][0] < b - _EPS and bounds[x][1] > a + _EPS]
                if all(beat_files.get(beats[x].idx) for x, _, _ in parts):
                    got = [{"kind": "beat_slice", "path": beat_files[beats[x].idx],
                            "start": pa - bounds[x][0], "length": pb - pa, "beat": beats[x].idx}
                           for x, pa, pb in parts]
                else:
                    tl.notes.append(f"第 {own.idx} 拍 {a:.1f}s 起没有素材")
                    continue
            cursor = a
            for j, p in enumerate(got):
                left = b - cursor
                if left <= 0.05:
                    break
                kind = str(p.get("kind") or "video")
                length = float(p.get("length") or left)
                d = left if j == len(got) - 1 else min(left, length)
                if left - d < MIN_PIECE and kind != "beat_slice":
                    # 后面只剩一小截:并进这一段(多放零点几秒同一素材),别切出一闪而过的碎刀
                    d = left
                rest = False
                if kind == "still" and d > pacing.still_max + 1e-6:
                    # 静图一刀不超过 still_max:均分;这是最后一段的话,后半段另取一刀
                    d = d / math.ceil(d / pacing.still_max - 1e-9)
                    rest = j == len(got) - 1
                trans = "whip" if first and j == 0 and new_chapter and tl.clips else "cut"
                key = f"{own.idx}:{k}"
                if kind == "beat_slice":
                    clip = Clip(round(cursor, 3), round(d, 3), "video", str(p["path"]),
                                src_in=round(float(p.get("start") or 0.0), 3), motion="none",
                                transition=trans, beat=int(p.get("beat", own.idx)), text=text,
                                need=bool(p.get("need")), via="fallback", key=key)
                else:
                    motion = MOTION_STILL if kind == "still" else MOTION_VIDEO
                    clip = Clip(round(cursor, 3), round(d, 3), "still" if kind == "still" else "video",
                                str(p["path"]), src_in=round(float(p.get("start") or 0.0), 3),
                                motion=motion, transition=trans,
                                crop_edge=float(p.get("crop_edge") or 0.0),
                                crop_bottom=float(p.get("crop_bottom") or 0.0),
                                beat=own.idx, text=text, item_id=str(p.get("item_id") or ""),
                                need=bool(p.get("need")), match=str(p.get("match") or ""),
                                via=str(p.get("via") or ""), key=key,
                                source_url=str(p.get("source_url") or ""),
                                platform=str(p.get("platform") or ""),
                                license_status=str(p.get("license_status") or ""),
                                third_party=bool(p.get("third_party")),
                                lock=float(p.get("focus") if p.get("focus") is not None else -1))
                tl.clips.append(clip)
                cursor += d
                if rest:
                    spans.insert(0, (round(cursor, 3), b))
                    break
            first = False
        for x in run:
            s, (start, end) = beats[x], bounds[x]
            hook_end = 0.0
            if start < HOOK_SECONDS and (s.layout == "hook" or s is beats[0]):
                lines = _hook_lines(s, title)
                if lines:
                    hook_end = min(end, HOOK_SECONDS + 0.5)
                    tl.overlays.append(Overlay(start, round(hook_end - start, 3),
                                               "hook", {"lines": lines}))
            own = beat_overlays(s, start, end - start)
            tl.overlays.extend(_after_hook(own, hook_end))
            if remotion_card(s):
                tl.overlays.append(card_overlay(s, start, end - start))
        i = last + 1

    tl.overlays = space_headlines(tl.overlays)
    tl.clips = break_long_runs(tl.clips, beats, by_beat, pick, calls)
    if outro:
        path, secs = outro
        tl.clips.append(Clip(total, round(float(secs), 3), "beat", str(path)))
        tl.duration = round(total + float(secs), 3)
    return tl


def _non_footage(c: Clip) -> bool:
    return c.kind == "beat" or c.via == "fallback"


def break_long_runs(clips: Sequence[Clip], beats: Sequence[Any], by_beat: Mapping[int, list[Any]],
                    pick: Pick, calls: dict[int, int], *,
                    limit: float = NON_FOOTAGE_MAX) -> list[Clip]:
    """非实拍连续上屏超过 `limit` 秒:在那一刀里找分句开口切出去约 `CUTAWAY` 秒实拍，再切回来。

    切出去的实拍按那半句取材(`pick`,取材键接着这一拍往下数);切回来的动画从切出时的进度
    往后接着放(`src_in` 跟着走),不倒回去重播。取不到实拍就不切。"""
    spec_of = {int(s.idx): s for s in beats}
    out: list[Clip] = []
    run = 0.0  # 当前非实拍已经连续了多久
    queue = list(clips)
    while queue:
        c = queue.pop(0)
        if not _non_footage(c):
            out.append(c)
            run = 0.0
            continue
        room = limit - run
        spec = spec_of.get(c.beat)
        end = c.start + c.dur
        if c.dur <= room + 1e-6 or c.kind != "beat" or spec is None:
            out.append(c)
            run += c.dur
            continue
        # 切出点:这一刀开始后 [room - 1.5, room] 秒里最晚的分句开口，没有就在 room 处;
        # 离刀尾至少留 CUTAWAY_RANGE[0](切出去的实拍不能只闪一下),必要时提前切。
        # 额度已经用完(room ≤ 0)就在这一刀开头直接切实拍
        cues = by_beat.get(c.beat, [])
        head_min = max(0.0, min(1.0, room))
        hi = min(c.start + max(head_min, room), end - CUTAWAY_RANGE[0])
        lo = min(c.start + max(head_min, room - 1.5), hi)
        if hi < c.start + head_min - 1e-6:
            # 这一刀太短，中间切不出像样的一刀:从开头就换成实拍(放完会超上限)
            x = c.start
        else:
            opens = [t for q in cues for t in clause_starts(q) if lo - 1e-6 <= t <= hi + 1e-6]
            x = max(opens) if opens else hi
        # 切回点:x + CUTAWAY 附近的分句开口;切回后剩下太短就不切回
        lo2, hi2 = x + CUTAWAY_RANGE[0], x + CUTAWAY_RANGE[1]
        back = [t for q in cues for t in clause_starts(q) if lo2 - 1e-6 <= t <= hi2 + 1e-6]
        y = min(back, key=lambda t: abs(t - (x + CUTAWAY))) if back else x + CUTAWAY
        if end - y < CUTAWAY_TAIL:
            y = end
        y = min(y, end)
        k = calls.get(c.beat, 0)
        calls[c.beat] = k + 1
        text = spoken_between(cues, x, y) or str(getattr(spec, "narration_zh", "") or "")
        got = [p for p in pick(spec, y - x, pick_text(text), "body")
               if p.get("path") and str(p.get("kind") or "video") != "beat_slice"]
        if not got:
            out.append(c)
            run += c.dur
            continue
        lead = c.transition  # 换章的甩切留给这一组的第一刀
        if x - c.start > 0.05:
            out.append(replace(c, dur=round(x - c.start, 3)))
            lead = "cut"
        else:
            x = c.start
        cursor = x
        for j, p in enumerate(got):
            left = y - cursor
            if left <= 0.05:
                break
            kind = "still" if str(p.get("kind") or "video") == "still" else "video"
            d = left if j == len(got) - 1 else min(left, float(p.get("length") or left))
            if left - d < MIN_PIECE:
                d = left
            out.append(Clip(round(cursor, 3), round(d, 3), kind, str(p["path"]),
                            src_in=round(float(p.get("start") or 0.0), 3),
                            motion=MOTION_STILL if kind == "still" else MOTION_VIDEO,
                            transition=lead if j == 0 else "cut",
                            crop_edge=float(p.get("crop_edge") or 0.0),
                            crop_bottom=float(p.get("crop_bottom") or 0.0),
                            beat=c.beat, text=text, item_id=str(p.get("item_id") or ""),
                            need=bool(p.get("need")), match=str(p.get("match") or ""),
                            via=str(p.get("via") or ""), key=f"{c.beat}:{k}",
                            source_url=str(p.get("source_url") or ""),
                            platform=str(p.get("platform") or ""),
                            license_status=str(p.get("license_status") or ""),
                            third_party=bool(p.get("third_party"))))
            cursor += d
        run = 0.0
        if y < end - 1e-6:
            # 动画接着切出前的进度往下放
            queue.insert(0, replace(c, start=round(y, 3), dur=round(end - y, 3),
                                    src_in=round(c.src_in + (y - c.start), 3), transition="cut"))
    return out
