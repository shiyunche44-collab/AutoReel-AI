"""每个项目的变体:开头怎么起、结尾怎么收、中段按什么顺序讲。

同一台车连做几条,片型(theme)之外,开头和结尾的写法也不该永远是「冲突 → 兑现 → 出处」
+「评论区说」。建项目时一次性挑好写进项目(`projects.variant`),之后脚本提示词、段落
铺展和 lint 都按它走:

- `opening` / `ending`:从片型允许的集合里挑,避开同品类最近几条用过的;
- `order_seed`:片型里标了 `movable` 的相邻段落按它重排(见 `CategoryProfile.order_blocks`);
- `seed`:留给画面节奏(转场、镜头运动)用。

挑选用项目 ID 派生的种子,同一个项目重算结果不变。没有 variant 的老项目 = 默认变体
(片型列表里的第一个开头 / 结尾),提示词与以前逐字相同。
"""
from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .. import config

#: 没声明 openings / endings 的片型用这一对:就是变体出现之前写死在提示词里的那套
DEFAULT_OPENING = "conflict"
DEFAULT_ENDING = "action"

#: 避开最近几条项目用过的开头 / 结尾
RECENT_WINDOW = 4



@dataclass(frozen=True)
class Opening:
    id: str
    label: str
    #: 提示词第 10 条标题的前半句
    title: str
    #: 第 10 条里的开头要求(每行以三个空格缩进,接在标题下面)
    rule: str
    #: 开场要不要是立场(stance_lint)。问句、场景冷开本来就不是判断句
    stance: bool = True


@dataclass(frozen=True)
class Ending:
    id: str
    label: str
    title: str
    rule: str
    #: 结尾 lint:每组至少命中一个词。空 = 不查(判决式结尾的检查由 thesis_lint 管)
    markers: tuple[tuple[str, ...], ...] = ()
    #: markers 没命中时的提示
    hint: str = ""
    #: 挂了栏目也不接「下期预告 + 关注」的栏目尾句:这种结尾问完就收
    solo: bool = False


#: 改写非默认变体时补的一句:段落说明里对开场 / 结尾的描述是按默认写法写的
_OVERRIDE = "\n     这一条优先于段落序列里对开场 / 结尾段的说明。"

OPENINGS: dict[str, Opening] = {o.id: o for o in (
    Opening(
        "conflict", "冲突三段式", "开头三段式",
        "   - 开头三段分开写,各司其职:① **先给冲突** —— 一句带判断的反常识话\n"
        "     (「看起来更贵的那台,反而更划算」这种),不是「XX 值不值得买」这种平的问题;\n"
        "     ② **立刻兑现** —— 把上一段抛出的那个数字或判断摆出来,不许绕;\n"
        "     ③ **建立可信度** —— 一句话说明每个数字都能查到出处,全片只说这一次。"),
    Opening(
        "question", "问题开场", "开头抛问题",
        "   - 第一句就是一个观众心里真实存在、自己也会去搜的问题(「冬天它到底能跑多远?」),\n"
        "     18 字以内,不许是「XX 值不值得买」这种空泛的问题;\n"
        "     第二句立刻给出答案或答案的方向,不许把答案拖到后面。" + _OVERRIDE,
        stance=False),
    Opening(
        "scene", "场景冷开", "开头用场景冷开",
        "   - 第一句是一个具体的用车画面:时间、地点、人在干什么(「周五晚上,服务区充电桩前排着队」),\n"
        "     不讲参数、不报车名以外的名词;场景里出现的数字同样要有事实支撑;\n"
        "     第二句把这个场景接到本期的判断上,让观众知道这期要回答什么。" + _OVERRIDE,
        stance=False),
    Opening(
        "myth", "破除说法", "开头先破一个说法",
        "   - 第一句复述一个流行说法(「都说增程是过渡技术」),只能说「网上 / 很多人 / 不少车主」,\n"
        "     不许编造具体是谁说的;第二句就用事实推翻或修正它,并引用那条事实。" + _OVERRIDE),
    Opening(
        "number", "硬数字开场", "开头砸一个硬数字",
        "   - 第一句就是全片最硬的那一个数字加一句判断(「10 分钟补 400 公里,才是它最贵的地方」),\n"
        "     这个数字必须引用事实;第二句说清这个数字对谁意味着什么。" + _OVERRIDE),
    # 对标「三分半看懂发布会」(analysis/参考视频拆解_三分半看懂发布会.md):20 秒内速报看点 + 争议 + 承诺时长,
    # 全片短句口语,中段穿插提问。这一条把「开头 + 全片口吻」放在一起,因为它们在对标片里是一套。
    Opening(
        "rundown", "卖点速报", "开头速报看点、全片口语短句",
        "   - 开头前 20 秒做「卖点速报」:① 第一句报全片最硬的价格或数字,加一句判断;\n"
        "     ② 接着用 3-5 个极短句(每句 12 字以内)连报本期最大的几个看点,每个都要引用事实;\n"
        "     ③ 再抛一个争议或悬念(「……这件事争议直接拉满」),说清观众为什么要看完;\n"
        "     ④ 最后一句按本片实际时长承诺范围(「今天三分半,咱们一次讲明白」),不要单独讲「每个数字都有出处」。\n"
        "   - 全片说人话:多数句子 14 字以内,段落之间用口语转场(「先看外观」「说到座椅」),\n"
        "     每段先给结论词再展开;大约在全片 1/3 和 2/3 处各安排一句向观众的提问\n"
        "     (「你们觉得香不香?」「如果是你,愿意花钱吗?」),提问必须围绕刚讲完的事实,不许编造网友说法。"
        + _OVERRIDE,
        stance=False),
    # 对标「一台车优缺点讲透」:第一句不抛问题,摆两件放在一起就让人想问为什么的事实
    Opening(
        "contrast", "反差开场", "开头摆一个反差",
        "   - 第一句 18 字以内,把两件都是事实、放在一起就让人想问「为什么」的事摆出来\n"
        "     (「海外卖了近 4 万台,国内却买不到」);句子里的数字必须引用事实,\n"
        "     不许编造谁「破防了」「慌了」这类没有出处的反应;\n"
        "     第二句不急着讲参数,先交代这台车的来历。" + _OVERRIDE,
        stance=False),
)}

#: 默认结尾的标记词:一句提问,或一句下期预告 / 互动引导
_ACTION_MARKERS = ("?", "？", "评论区", "留言", "私信", "下期", "下一期", "下一集",
                   "想看", "关注", "扣1", "打在评论区")

ENDINGS: dict[str, Ending] = {e.id: e for e in (
    Ending(
        "action", "提问或预告", "结尾给行动",
        "   - 结尾要给**行动**,不只给总结:最后一段必须有一句提问(「你在纠结哪款?评论区说」)\n"
        "     或一句下期预告(「下期做同价位横评」),让人知道下一步做什么。",
        markers=(_ACTION_MARKERS,),
        hint="结尾只有总结,没有下一步:补一句提问(你在纠结哪款?评论区说)"
             "或下期预告(下期做同价位横评)—— 评论区互动和连看都靠它"),
    Ending(
        "pick_side", "二选一", "结尾让观众站队",
        "   - 最后一句抛一个二选一给观众(「你选 A 还是 B?评论区说」):两个选项必须是片子里讲过的\n"
        "     两个版本 / 两台车 / 两种用法,不许出现片子里没讲过的东西。" + _OVERRIDE,
        markers=(("还是", "选哪", "选 A", "哪一个", "哪个"), ("?", "？", "评论区")),
        hint="结尾要抛一个二选一(你选 A 还是 B?评论区说),两个选项都得是片子里讲过的"),
    Ending(
        "next_episode", "下期预告", "结尾预告下期",
        "   - 最后一句绑定一个具体的下期(「下期把它和 XX 放一起,只比冬天续航」):下期内容要从本期\n"
        "     自然延伸出来、真的做得出来,不许只喊「关注我」。" + _OVERRIDE,
        markers=(("下期", "下一期", "下一集", "下次"),),
        hint="结尾要预告一个具体的下期(下期把它和 XX 放一起比 XX)"),
    Ending(
        "verdict", "一句判决", "结尾一句话判决",
        "   - 最后一句就是主论点原文,前面最多一句铺垫;不加提问、不加预告,干净收住。" + _OVERRIDE),
    Ending(
        "decision_card", "决策卡", "结尾给决策卡",
        "   - 结尾是一张能截图带走的决策卡:3 个最关键的数字(都要引用事实)、2 类适合的人、\n"
        "     1 个下单时机或等待理由(只能来自事实;没有就给不含时间的判断),一句一项,短句。" + _OVERRIDE,
        markers=(("适合", "如果你", "推荐"),),
        hint="决策卡结尾要点出适合哪两类人(适合……的人)"),
    Ending(
        "dispute", "争议提问", "结尾抛一个争议问题",
        "   - 最后一句向观众抛一个两边都说得通的问题(「加价也要买,还是等它便宜?评论区说」):\n"
        "     问题必须从本期讲过的优点和硬伤里来,不许引入没讲过的东西;\n"
        "     问完就收,不预告下期、不让观众报预算、不喊关注。" + _OVERRIDE,
        markers=(("?", "？"), ("评论区", "你觉得", "你怎么看", "你会", "还是")),
        hint="结尾要抛一个两边都说得通的问题(加价也要买,还是等它便宜?评论区说)",
        solo=True),
)}


def opening(variant: Mapping[str, Any] | None, theme=None) -> Opening:
    key = (variant or {}).get("opening") or default_opening(theme)
    return OPENINGS.get(str(key), OPENINGS[DEFAULT_OPENING])


def ending(variant: Mapping[str, Any] | None, theme=None) -> Ending:
    key = (variant or {}).get("ending") or default_ending(theme)
    return ENDINGS.get(str(key), ENDINGS[DEFAULT_ENDING])


def default_opening(theme=None) -> str:
    allowed = tuple(getattr(theme, "openings", ()) or ())
    return allowed[0] if allowed else DEFAULT_OPENING


def default_ending(theme=None) -> str:
    allowed = tuple(getattr(theme, "endings", ()) or ())
    return allowed[0] if allowed else DEFAULT_ENDING


def allowed_openings(theme) -> tuple[str, ...]:
    return tuple(getattr(theme, "openings", ()) or ()) or (DEFAULT_OPENING,)


def allowed_endings(theme) -> tuple[str, ...]:
    return tuple(getattr(theme, "endings", ()) or ()) or (DEFAULT_ENDING,)


def rule10(variant: Mapping[str, Any] | None, theme=None) -> str:
    """脚本提示词第 10 条:标题 + 开头要求 + 结尾要求。默认变体与旧版逐字相同。"""
    from . import series

    o, e = opening(variant, theme), ending(variant, theme)
    tail = series.script_rule(variant, host=_host_name(), outro=not e.solo,
                              tips=getattr(theme, "title_style", "") == "tips")
    return f"10. **{o.title},{e.title}**:\n{o.rule}\n{e.rule}" + (f"\n{tail}" if tail else "")


def _host_name() -> str:
    """栏目口播里怎么称呼自己:账号署名的前半(「柒哥&车」→「柒哥」)。"""
    from .. import config

    brand = config.COVER_BRAND
    return brand.split("&")[0].strip() if brand else ""


def parse(raw: Any) -> dict[str, Any]:
    """项目行里的 variant 列 → dict。空 / 坏数据 = {}(默认变体)。"""
    if isinstance(raw, Mapping):
        return dict(raw)
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _rng(project_id: str) -> random.Random:
    digest = hashlib.sha256(f"variety:{project_id}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


#: 复盘官的打法手册:`learned("opening")` → {写法: 权重}。命令行启动时由 `team.playbook.install` 挂上,
#: 没挂 / 没结论时挑法和以前逐字一样(不多抽一次随机数)
learned: Callable[[str], Mapping[str, float]] | None = None
#: 有手册时也留这么多比例随便挑(探索),不然效果差的写法永远没机会翻身
EXPLORE = 0.3

#: 复盘官下发的**配对实验计划**:`plan()` → {dimension, value}。
#: 统计要同一维度 3 条样本才下得了结论,而开头有五六种写法、均匀轮着挑的话要十几条
#: 作品才凑得出第一条结论。计划说「这轮固定用某个开头」,就照做:连发 3 条同一个开头,
#: 其余(结尾、视觉包)照常轮换 —— 一次只固定一个变量,才比得出是谁的功劳。
#: 命令行启动时由 `team.playbook.install` 挂上;没挂 / 计划做够了 → 照旧挑。
plan: Callable[..., Mapping[str, Any] | None] | None = None


def _weights(dimension: str) -> Mapping[str, float] | None:
    if learned is None:
        return None
    try:
        return learned(dimension) or None
    except Exception:  # noqa: BLE001 - 手册坏了不能挡住建项目
        return None


def _planned(dimension: str, allowed: tuple[str, ...]) -> str | None:
    """配对实验计划指定的取值(这一轮固定用它)。计划没挂 / 不是这个维度 / 做够了 → None。"""
    if plan is None:
        return None
    try:
        p = _ask(plan, dimension) or {}
    except Exception:  # noqa: BLE001 - 计划坏了不能挡住建项目
        return None
    if p.get("dimension") != dimension:
        return None
    value = p.get("value")
    return str(value) if value in allowed else None


def focus_opening(theme: Any, allowed: tuple[str, ...]) -> str | None:
    """单栏目聚焦期固定的开头(`TEAM_FOCUS_OPENING`):只对聚焦的那个片型生效;
    没开 / 不是聚焦片型 / 不在这个片型允许的集合里 → None(照常挑)。"""
    focus = config.TEAM_FOCUS_THEME
    if not focus or getattr(theme, "name", None) != focus:
        return None
    value = config.TEAM_FOCUS_OPENING
    return value if value in allowed else None


def _ask(fn: Callable[..., Any], dimension: str) -> Any:
    """问计划「这个维度这条片要不要固定」;老式的无参 `plan()` 也认。"""
    try:
        return fn(dimension)
    except TypeError:
        return fn()


def _choose(rng: random.Random, allowed: tuple[str, ...], used: Iterable[str],
            weights: Mapping[str, float] | None = None) -> str:
    """在允许集合里挑一个,优先挑最近没用过的;全用过就挑最久没用的那些里的一个。

    有手册权重时,70% 按权重挑、30% 均匀挑(探索)。"""
    recent = list(used)
    fresh = [x for x in allowed if x not in recent]
    if fresh:
        if weights and rng.random() >= EXPLORE:
            return rng.choices(fresh, [max(float(weights.get(x, 1.0)), 0.01) for x in fresh])[0]
        return rng.choice(fresh)
    # 全用过:离现在最远的那个(recent 越靠前越新)
    return max(allowed, key=lambda x: recent.index(x))


def pick(theme, project_id: str, recent: Iterable[Mapping[str, Any]] = (),
         opening: str | None = None, ending: str | None = None) -> dict[str, Any]:
    """给新项目挑变体。`recent` = 同品类最近的项目变体(新的在前)。

    用户在建项目时指定了开头 / 结尾就用指定的(须在片型允许的集合里)。"""
    rng = _rng(project_id)
    recent = [parse(v) for v in recent][:RECENT_WINDOW]
    openings, endings = allowed_openings(theme), allowed_endings(theme)
    if opening and opening not in openings:
        raise ValueError(f"这个片型的开头可选:{'、'.join(OPENINGS[o].label for o in openings)}")
    if ending and ending not in endings:
        raise ValueError(f"这个片型的结尾可选:{'、'.join(ENDINGS[e].label for e in endings)}")
    chosen_opening = opening or focus_opening(theme, openings) or _planned(
        "opening", openings) or _choose(rng, openings, (v.get("opening") for v in recent),
                                        _weights("opening"))
    chosen_ending = ending or _planned("ending", endings) or _choose(
        rng, endings, (v.get("ending") for v in recent), _weights("ending"))
    out = {
        "opening": chosen_opening,
        "ending": chosen_ending,
        "order_seed": rng.randrange(1, 1 << 30),
        "seed": rng.randrange(1, 1 << 30),
    }
    # 排在最后抽:没声明 lenses 的片型不多抽随机数,其余取值和以前逐字相同
    lenses = tuple(getattr(theme, "lenses", ()) or ())
    if lenses:
        out["lens"] = _choose(rng, lenses, (v.get("lens") for v in recent))
    return out


def options(theme) -> dict[str, list[dict[str, str]]]:
    """建项目页的下拉选项。"""
    return {
        "openings": [{"id": o, "label": OPENINGS[o].label} for o in allowed_openings(theme)],
        "endings": [{"id": e, "label": ENDINGS[e].label} for e in allowed_endings(theme)],
    }


def describe(variant: Mapping[str, Any] | None, theme=None) -> str:
    """项目页上的一句话:「开头:场景冷开 · 结尾:决策卡」。"""
    return f"开头:{opening(variant, theme).label} · 结尾:{ending(variant, theme).label}"
