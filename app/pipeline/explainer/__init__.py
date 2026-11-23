"""横屏解说轨(profile `track: explainer`):对标「三驱兄弟」式的信息型长视频。

核心是**画面的角色**:实拍只是"这台车的背景画面",不要求对上旁白 ——
随便哪段干净的都行,短镜头连拼(`library.fill`),信息全部靠叠加层传达。

一拍 = 一段旁白 = 一个版式:

    broll      全屏背景画面
    panel      背景 + 左侧参数面板(核对过事实的 3–5 行)
    highlight  背景缩成小窗 + 两行大字关键词
    card       整屏数据卡(spec / compare / bars / timeline,沿用 cards.py)
    stat       背景压暗 + 中央一个大数字从 0 滚到目标值(核对过事实的一个参数)
    concept    整屏概念动画(HyperFrames 渲染 motion/scenes/,电池、补能、雷达这类
               "看不见的东西";数字同样只来自核对过的事实,渲染不了退回数据卡)

broll 拍按规则自动轮换三种样式(不经 LLM):全屏 / 左上角角标 / 两三栏分屏。
镜头之间默认硬切,章节交界才短叠化;静图运镜按片段散开挑;每章第一拍开头叠 1.2 秒章节标牌。

时长不再是 6 秒栅格:门禁 A 确认后**先跑 TTS**,每拍的时长 = 它那几句旁白的实际
时长(含句间停顿),画面按这个时长去铺。所以字幕、旁白、画面天然对齐。

底部章节条常驻(当前章高亮),直接烧进每一拍。
"""

from __future__ import annotations

import functools  # noqa: F401
import logging  # noqa: F401
import re  # noqa: F401
import shutil  # noqa: F401
import statistics  # noqa: F401
import subprocess  # noqa: F401
import time  # noqa: F401
import zlib  # noqa: F401
from dataclasses import replace  # noqa: F401
from pathlib import Path  # noqa: F401
from typing import Any
from collections.abc import Sequence  # noqa: F401
from ... import config, db, degrade  # noqa: F401
from ...categories import CategoryProfile, Vocab  # noqa: F401
from ...models import Fact, ScriptSegment, ShotSpec  # noqa: F401
from .. import aspect, cards, knobs, library, looks, motion, motion_assets, narration, intro, outro, overlays, rhythm  # noqa: F401
from .. import render as render_mod  # noqa: F401
from .. import host as host_mod  # noqa: F401
from .. import variety  # noqa: F401
from ..grounding import numbers_in  # noqa: F401

from .consts import (  # noqa: E402,F401
    BROLL_STYLES,
    HOOK_CUT,
    HOOK_CUT_RETRIES,
    HOOK_SECONDS,
    KEYWORD_CHARS,
    LAYOUTS,
    MAX_BROLL_RUN,
    MAX_CARD_RUN,
    MAX_CONCEPT,
    SAFE_LAYOUT,
    SPLIT_MIN_SECONDS,
    STILL_MOTIONS,
    SUBTITLE_LINE_CHARS,
    SYSTEM,
    USER,
    VIDEO_FIRST_RULE,
    _ENC,
    _log,
)
from .text import (  # noqa: E402,F401
    STAT_NOTE_CHARS,
    _BAD_TOPICS,
    _ECHO_MIN_CLAUSE,
    _ECHO_MIN_KEY,
    _UNITS,
    _as_panel_overlay,
    _fact_label,
    _fact_value,
    _hint,
    _norm_words,
    _panel_from_rows,
    _stat_overlay,
    _unit_after,
    echoes_narration,
    forbidden_on_screen,
    ground_keywords,
    ground_note,
    ground_stat,
)
from . import mech  # noqa: E402,F401
from .concepts import (  # noqa: E402,F401
    concept_guide,
    concept_min,
    concept_scene_for,
    promote_concepts,
)
from .planning_a import (  # noqa: E402,F401
    _beat_line,
    _cap_rows,
    _ground_beat,
    drop_unsaid_numbers,
    _headline_value,
    auto_panel,
    enforce_broll_cap,
    facts_for,
    rescue_broll,
    sync_narration,
)
from .planning_b import (  # noqa: E402,F401
    KEYWORD_BEAT_MIN,
    KEYWORD_SYSTEM,
    QUIET_CPS,
    QUIET_SECONDS,
    _demote,
    _names_car,
    add_keyword_beats,
    thin_overlays,
    assign_broll_styles,
    beat_subject,
    broll_style,
    enforce_rhythm,
    fallback_beats,
    validate_beats,
)
from .timing import (  # noqa: E402,F401
    beat_durations,
    mark_reveal_times,
    time_beats,
)
from .ffmpeg import (  # noqa: E402,F401
    CONCEPT_FOOTAGE_HINT,
    _BARS_MIN_RATIO,
    _clip_luma,
    _ff,
    _fit_filter,
    _framed,
    _piece_clip,
    _solid,
    background_clip,
    band_frame,
    concept_background,
    footage_size,
    letterbox_crop,
    motion_for,
    split_clip,
    split_filter,
)
from .beat_render import (  # noqa: E402,F401
    _broll_base,
    _frames_listing,
    _stat_listing,
    beat_role,
    chapters_of,
    concept_card,
    concept_inputs,
    ledger_rows,
    concept_style_of,
    hook_background,
    layout_filter,
    portrait_concept_style,
    render_beat,
    chapter_starts,
    sting_for,
    with_sting,
)
from .footage import (  # noqa: E402,F401
    beat_pieces,
    cut_count,
    footage_mix,
    still_warning,
    footage_source_note,
    materials_used,
    projects_using,
)


#: 横评时追加到分镜 SYSTEM 末尾的规则
#: 逐拍掉人回灌(`team.beat_retention.install`):返回一段「本账号最掉人 / 最留人的版式」。
#: None / 返回空 = 提示词不变
layout_hint: Any = None


def _layout_hint() -> str:
    if layout_hint is None:
        return ""
    try:
        return (layout_hint() or "").strip()
    except Exception:  # noqa: BLE001 - 经验只是锦上添花
        _log.warning("读逐拍经验失败,这次不带", exc_info=True)
        return ""


ROUNDUP_BEAT_RULE = ("\n8. 这是多车横评:拍号后〔〕里是这一拍讲的车。panel / card / stat / concept 的每一行"
                     "只能用**这台车**名下的事实(事实前的 [车名]);没有〔〕的开场 / 结论拍可以用任何一台车的,"
                     "对比卡、柱状图的行名写车名。")


def build_beats(*, subject: str, profile: CategoryProfile, segments: Sequence[ScriptSegment],
                facts: Sequence[Fact], llm, card_log: list[dict] | None = None,
                subjects: Sequence[dict[str, str]] | None = None) -> list[ShotSpec]:
    """一段脚本 = 一拍。LLM 挑版式、填叠加数据,这里逐项核对,核不过就降级成 broll。

    `subjects`:多车横评车单。给了就按车标注事实与拍,核对时每拍只认本车 + 共用事实。"""
    usable = [f for f in facts if f.enabled and f.confidence in ("high", "medium")]
    if subjects:
        facts_payload = "\n".join(f"- {f.id} [{f.subject or '共用'}]"
                                  + (f" [对比:{f.compare_with}]" if f.compare_with else "")
                                  + f": {f.claim}"
                                  for f in usable)[:9000] or "(无)"
    else:
        facts_payload = "\n".join(
            f"- {f.id}" + (f" [对比:{f.compare_with}]" if f.compare_with else "")
            + f": {f.claim}" for f in usable)[:5000] or "(无)"
    vocab = profile.vocab
    from ..script_gen import roster_line
    lite = looks.current().video_first
    user = USER.format(
        subject_label=vocab.subject_label if not subjects else "横评车单",
        subject=subject if not subjects else roster_line(subjects), count=len(segments),
        beats="\n".join(_beat_line(i, s, profile, usable) for i, s in enumerate(segments)),
        facts=facts_payload,
    )
    try:
        system = SYSTEM.format(
            kw=KEYWORD_CHARS, domain=vocab.domain, subject_noun=vocab.subject_noun,
            keyword_examples=vocab.keyword_examples, stat_examples=vocab.stat_examples,
            view_enum=vocab.view_enum, view_guide=vocab.view_guide,
            count=len(segments), note_chars=STAT_NOTE_CHARS,
            broll_cap=max(1, int(len(segments) * rhythm.BROLL_RATIO_MAX)),
            concept_guide=concept_guide(vocab, len(segments)),
            mech_guide=mech.mech_guide(vocab, mech.enabled(profile, segments)))
        if subjects:
            system = system.replace("\n\n必需键: beats", ROUNDUP_BEAT_RULE + "\n\n必需键: beats")
        if lite:
            system = system.replace("\n\n必需键: beats", VIDEO_FIRST_RULE + "\n\n必需键: beats")
        if hint := _layout_hint():
            system = system.replace("\n\n必需键: beats",
                                    f"\n\n本账号已发作品的逐拍数据(挑版式时参考):{hint}\n\n必需键: beats")
        data = llm.structured(system, user,
                              required_keys=["beats"], temperature=0.5)
        raw = data.get("beats") or []
    except Exception:  # noqa: BLE001 - 版式选不出来也能出片:全部 broll
        raw = []
    by_idx: dict[int, dict] = {}
    for n, item in enumerate(raw):
        if isinstance(item, dict):
            try:
                by_idx[int(item.get("idx", n + 1)) - 1] = item
            except (TypeError, ValueError):
                by_idx[n] = item

    specs = [_ground_beat(i, seg, by_idx.get(i, {}), subject, profile,
                          facts_for(facts, seg.subject, profile.section(seg.section).name),
                          card_log)
             for i, seg in enumerate(segments)]
    # 卡片 / 概念动画里旁白没说过的数字先去掉(见 drop_unsaid_numbers),退回 broll 的拍交给下面兜底
    specs = drop_unsaid_numbers(specs, card_log)
    # 原理拆解:机构画面不到六成就把 broll 补成 mech(见 mech.promote_mech);别的片型原样返回
    specs = mech.promote_mech(specs, profile)
    # broll 兜底:这一拍讲的数字还有事实支撑,就把它放上屏(见 rescue_broll)
    # 视频优先的视觉包不跑这两步:broll 就是它的主画面,转成面板正好相反
    if not lite:
        specs = rescue_broll(specs, segments, facts, profile)
    specs = enforce_rhythm(specs, profile)
    # broll 仍超三成:对超出的拍强制上屏它引用过的事实(见 enforce_broll_cap)
    if not lite:
        specs = enforce_broll_cap(specs, segments, facts, profile)
    # 概念动画是全片视觉质量最高的部分,太少了就补(见 promote_concepts)
    specs = promote_concepts(specs, profile)
    if lite:
        specs = thin_overlays(specs)
    return assign_broll_styles(specs)


def measured_features(project_id: str, specs: Sequence[ShotSpec],
                      narration: dict | None = None) -> dict[str, Any]:  # noqa: F811
    """成片**实际**做成了什么样(复盘按它分档,而不是按旋钮当初想要的值):
    平均拍长、每分钟切几刀、第一拍版式、概念动画占比、素材构成、实际语速、时长。

    旋钮只是「想要」,素材不够 / 版式降级时实际会偏 —— 学习要学实际。"""
    beats = [s for s in specs if s.duration > 0]
    total = sum(s.duration for s in beats)
    if not beats or not total:
        return {}
    # 剪辑 v2 的时间线算数时按时间线的刀算(成片实际的样子),否则按逐拍记录
    by_beat = beat_pieces(project_id, beats)
    cuts = cut_count(project_id, beats)
    official = sum(float(p.get("length") or 0.0) for s in beats for p in by_beat.get(s.idx) or []
                   if p.get("kind") != "still" and not p.get("third_party"))
    concept = sum(1 for s in beats if s.layout == "concept")
    nar = narration or {}
    chars = int(nar.get("total_chars") or 0)
    mix = footage_mix(project_id, specs)
    out = {
        "duration": round(total, 1),
        "beats": len(beats),
        "avg_beat_seconds": round(total / len(beats), 2),
        "cuts_per_minute": round(cuts * 60 / total, 1),
        "first_layout": beats[0].layout or "",
        "concept_share": round(concept / len(beats), 3),
        "official_video_ratio": round(official / mix["seconds"], 3) if mix.get("seconds") else None,
        "still_ratio": mix.get("still_ratio"),
        "third_party_ratio": mix.get("third_party_ratio"),
        "chars_per_second": round(chars / total, 2) if chars else None,
        "bgm": bool(nar.get("bgm_path")),
    }
    return out


def beats_dir(project_id: str) -> Path:
    d = config.project_dir(project_id) / "beats"
    d.mkdir(parents=True, exist_ok=True)
    return d


#: 一拍的素材池最多等多久(秒)。超时就先出卡片并留痕 —— 素材池建不出来时
#: 流水线不能永远卡住,但"这台车一个画面都没有"必须让门禁看见。
POOL_WAIT_SECONDS = 20 * 60


def _load_used(project_id: str) -> dict[str, int]:
    return db.read_json(project_id, "beats_used.json", {}) or {}


def _load_recent(project_id: str) -> list[str]:
    return list(db.read_json(project_id, "beats_recent.json", []) or [])


def cross_project_seed(project_id: str, subject: str) -> dict[str, int]:
    """同主体近几个已完成项目用过的素材(item_id → 几个项目用过)。

    新项目从零开始挑,同一个池子每次都会选出同一批最优片段;把近期成片用过的先记成"用过"
    (只影响排序,`library.fill` 不过滤,池子再小也铺得满)。卡片底图(item_id=bg)不算。"""
    if not config.CROSS_PROJECT_DEDUP or config.CROSS_PROJECT_RECENT <= 0 or not subject:
        return {}
    seed: dict[str, int] = {}
    for pid in db.recent_done_ids(subject, project_id, config.CROSS_PROJECT_RECENT):
        pieces = (db.read_json(pid, "materials_used.json", None) or {}).get("pieces") or []
        for iid in {str(p.get("item_id")) for p in pieces if p.get("item_id")} - {"bg"}:
            seed[iid] = seed.get(iid, 0) + 1
    return seed


def card_backgrounds(subject: str) -> list[Path]:
    """数据卡的底图候选:池子里干净的主视角官图(汽车是外观;虚化压暗后做底),
    按视角散开排 —— 各张卡按拍号轮换,不再全片共用一张。

    图库官图的车牌上印着别家 logo(懂车帝的黄牌),铺满全屏时太显眼,
    这里换成抹过水印的版本(抹不动就用原图)。"""
    lib = library.Library.load(subject)
    stills = [i for i in lib.items if i.kind == "still" and i.usable and Path(i.path).is_file()]
    primary = library.vocab_of(lib).primary_views
    stills.sort(key=lambda i: (i.view not in primary, library._dirt(i)))
    groups = library.near_dup_groups(stills)
    seen: set[str] = set()
    out: list[Path] = []
    for i in stills:  # 同一簇(几乎同一张)只留一张
        if groups[i.id] not in seen and not library.plate_dirty(i):
            seen.add(groups[i.id])
            out.append(Path(library.clean_still(i)))
    return out


def card_background(subject: str) -> Path | None:
    bgs = card_backgrounds(subject)
    return bgs[0] if bgs else None


def init_beats(project_id: str, specs: Sequence[ShotSpec]) -> None:
    """门禁 A 之后:清掉两档旧记录,按当前分镜重建 shots 行(全部 pending)。
    素材用量也清零:全片重渲,上一轮的次数留着只会把用过的视频一路压到静图后面。"""
    db.write_json(project_id, "beats_used.json", {})
    db.write_json(project_id, "beats_recent.json", [])
    from ..edit import project as edit_project

    edit_project.reset(project_id)  # 剪辑 v2 的取材记录按旧分镜的拍号记的,一并作废
    for stage in ("draft", "final"):
        db.delete_shots(project_id, stage)
        db.upsert_shots(project_id, [
            {"idx": s.idx, "stage": stage, "model": "explainer", "provider_task_id": None,
             "submitted_at": None, "last_polled_at": None, "draft_path": None,
             "final_path": None, "error": None}
            for s in specs
        ])


def _shot_status(project_id: str, idx: int) -> str:
    """取某一拍在草稿档的当前状态(找不到就是空串)。"""
    for r in db.get_shots(project_id, "draft"):
        if r["idx"] == idx:
            return str(r.get("status") or "")
    return ""


def render_pending(project_id: str, specs: Sequence[ShotSpec], *args: Any, **kwargs: Any
                   ) -> dict[str, Any]:
    """渲染还没出片的拍。被打回重做的项目带着排除清单(`exclude_materials.json`),
    取材时跳过清单里的素材;没有清单就是原来的行为。"""
    banned = db.read_json(project_id, EXCLUDE_FILE, []) or []
    with library.banned_materials(banned):
        return _render_pending(project_id, specs, *args, **kwargs)


#: 项目目录里的素材排除清单:打回重做时由制作员写入(源地址 / 素材 id 的列表)
EXCLUDE_FILE = "exclude_materials.json"


def _render_pending(project_id: str, specs: Sequence[ShotSpec], *, subject: str,
                   profile: CategoryProfile, limit: int = 3,
                   subjects: Sequence[str] | None = None,
                   should_stop: Any = None) -> dict[str, Any]:
    """渲染还没出片的拍(每次最多 `limit` 拍,后台循环反复调用)。

    产物写成 draft 档 succeeded —— 门禁 B 的审片页按草稿档展示。
    `subjects`:多车横评车单 —— 每拍按 `beat_subject` 取自己那台车的素材,绝不借别的车的。
    `should_stop`:可选的回调,返回 True 就**在拍与拍之间收手**。服务停机
    时用它把手头这一拍做完就停下 —— 剩下的拍留到下次,而不是被砍在
    半截(渲染到一半的 mp4 是坏的)。
    """
    subjects = list(subjects or [])
    rows = {r["idx"]: r for r in db.get_shots(project_id, "draft")}
    todo = [s for s in specs if s.duration > 0
            and rows.get(s.idx, {}).get("status") != "succeeded"][:limit]
    chapters, where = chapters_of(specs)
    own_used = _load_used(project_id)
    # 排序用的 used = 本项目已用 + 近期其他项目用过的;种子只参与挑选,写回前扣掉
    seed = cross_project_seed(project_id, subject)
    used = dict(own_used)
    for k, n in seed.items():
        used[k] = used.get(k, 0) + n
    recent = _load_recent(project_id)
    beats_dir(project_id)  # 每拍的背景片段记录放这里
    # 成品放 drafts/:审片页按 /media/{项目}/drafts/{文件} 取草稿预览
    out_dir = config.project_dir(project_id) / "drafts"
    bg_cache: dict[str, list[Path]] = {}
    style = concept_style_of(project_id)
    # 画幅是项目属性(创建时定),不是品类属性
    project = db.get_project(project_id) or {}
    size = aspect.frame_size(project)
    # 竖屏标题区常驻的大标题:脚本阶段 LLM 起的片名
    headline = str(project.get("title") or "") if aspect.is_portrait(project) else ""
    # 片型开了常驻参数清单(横屏才画):本章讲过的参数逐条累加在左上角
    theme_name = str(project.get("theme") or "")
    use_ledger = (theme_name in profile.themes and profile.theme_spec(theme_name).ledger
                  and not aspect.is_portrait(project))
    done, errors = [], []
    notes: list[str] = []
    waiting: list[str] = []
    #: 每拍等素材池的起始时间(拍号 → 时间戳):素材池建得太慢时不无限等
    waits = dict(db.read_json(project_id, "beats_waiting.json", {}) or {})
    #: 每台车的素材池状态查一次就够(读 library.json 不便宜)
    pool_cache: dict[str, str] = {}
    for s in todo:
        # 停机信号:在**拍与拍之间**收手。手头这一拍做完就停,剩下的
        # 留到下次 —— 正在渲的 mp4 被砍在中间是坏的。
        if should_stop is not None and should_stop():
            break
        # 逐拍重读一次状态。todo 是开头那份快照 —— 若这一拍在快照之后
        # 已经被渲好了(succeeded),再渲一遍会与它抢同一个输出文件,
        # 产出半截 mp4。重拍(置回 pending)不受影响:那样本来就该重渲。
        if _shot_status(project_id, s.idx) == "succeeded":
            continue
        pos = next(n for n, x in enumerate(specs) if x.idx == s.idx)
        car = beat_subject(s, subjects, subject)
        # 这台车的素材池还没建好就**先别渲这一拍**:渲出来只有一张卡片,
        # 观众看到的是「这台车一个画面都没有」。等下一轮(池子建完自动补上)。
        status = pool_cache.get(car)
        if status is None:
            status = pool_cache[car] = library.pool_status(car)
        if status in ("building", "tagging"):
            # 首次遇到这一拍:记下开始等的时间。**必须用记下来的这个时间**,
            # 拿 0 当起点会让「等了多久」变成 epoch 差值(实跑踩过:记成 29884999 分钟),
            # 于是这一拍等都没等就直接降级成卡片了。
            first = float(waits.get(str(s.idx)) or 0.0)
            if not first:
                first = time.time()
                waits[str(s.idx)] = first
                db.write_json(project_id, "beats_waiting.json", waits)
            if time.time() - first <= POOL_WAIT_SECONDS:
                waiting.append(f"第 {s.idx} 拍({car}):等素材池"
                               f"{'建好' if status == 'building' else '打好标签'}")
                continue
            notes.append(f"第 {s.idx} 拍({car}):素材池 {int((time.time() - first) // 60)} 分钟还没建好,"
                         "这拍只能出卡片")
            waits.pop(str(s.idx), None)
            db.write_json(project_id, "beats_waiting.json", waits)
        elif status == "empty":
            notes.append(f"第 {s.idx} 拍({car}):素材池里没有可用素材,这拍只有卡片")
        if car not in bg_cache:
            bg_cache[car] = card_backgrounds(car)
        bgs = bg_cache[car]
        try:
            path, pieces = render_beat(s, subject=car, size=size,
                                       out_dir=out_dir, chapters=chapters,
                                       chapter_idx=where[pos], used=used,
                                       card_bg=bgs[s.idx % len(bgs)] if bgs else None,
                                       recent=recent,
                                       sting=sting_for(specs, where, chapters, s.idx),
                                       style=style, headline=headline, notes=notes,
                                       ranges=profile.vocab.concept_ranges,
                                       role=beat_role(where, pos, len(chapters)),
                                       project_id=project_id,
                                       mech_run=mech.run_of(specs, pos),
                                       ledger=ledger_rows(specs, where, pos) if use_ledger
                                       else None)
        except (render_mod.RenderError, RuntimeError, OSError) as exc:
            errors.append(f"第 {s.idx} 拍:{exc}")
            db.update_shot(project_id, s.idx, "draft", status="failed", error=str(exc)[:500])
            continue
        db.write_json(project_id, f"beats/{s.idx:03d}.json", pieces)
        db.update_shot(project_id, s.idx, "draft", status="succeeded", draft_path=str(path),
                       provider_task_id=None, error=None, est_cost=0.0,
                       consistency="card" if s.layout in ("card", "concept", "mech") else "real")
        done.append(s.idx)
    own_used = {k: n - seed.get(k, 0) for k, n in used.items()
                if n - seed.get(k, 0) > 0 or k in own_used}
    db.write_json(project_id, "beats_used.json", own_used)
    db.write_json(project_id, "beats_recent.json", recent)
    try:
        materials_used(project_id, specs)
    except OSError:  # 使用记录写不下不该拦住出片
        pass
    for note in notes:
        # 降级要留痕:不然「概念动画全变成数据卡」看起来像正常产出
        db.add_event(project_id, "concept:degraded", reason=note)
    for note in waiting:
        # 素材池还没建好,这一拍先不渲:渲了就是没有这台车画面的卡片
        db.add_event(project_id, "assets:waiting", reason=note)
    rows = {r["idx"]: r for r in db.get_shots(project_id, "draft")}
    remaining = [s.idx for s in specs if s.duration > 0
                 and rows.get(s.idx, {}).get("status") != "succeeded"]
    return {"rendered": done, "errors": errors, "remaining": remaining,
            "waiting": waiting,
            "stage_complete": not remaining}


def asset_coverage(project_id: str, specs: Sequence[ShotSpec], subjects: Sequence[str],
                   subject: str = "") -> dict[str, Any]:
    """每台车在片子里有没有真的露过脸(用到了它素材池里的画面)。

    素材池采集与逐拍渲染是并行的:池子没建好的车,拍出来就是一张纯卡片 ——
    观众看到的是「这台车一个镜头都没有」。这里按车点出实际用到的素材秒数,
    门禁 B 据此拦下,不让这种片子进发布队列。

    返回 {"cars": [{"name", "beats", "seconds"}...], "missing": [没露脸的车]}。
    """
    cars = [c for c in (subjects or []) if c]
    if not cars and subject:
        cars = [subject]
    if not cars:
        return {"cars": [], "missing": []}
    beats_of: dict[str, list[int]] = {c: [] for c in cars}
    seconds_of: dict[str, float] = dict.fromkeys(cars, 0.0)
    by_beat = beat_pieces(project_id, specs)  # 有算数的剪辑 v2 时间线就按它
    for s in specs:
        for p in by_beat.get(s.idx) or []:
            parts = Path(str(p.get("path") or "")).parts
            for car in cars:
                if library.slug(car) in parts:
                    beats_of[car].append(s.idx)
                    seconds_of[car] += float(p.get("length") or 0.0)
                    break
    rows = [{"name": c, "beats": sorted(set(beats_of[c])), "seconds": round(seconds_of[c], 1),
             "pool": library.Library.dir_for(c).is_dir()}
            for c in cars]
    # 只拦「有素材池却一个画面都没用上」的车:没建池子的车(品类不用素材池、
    # 或采集彻底失败)不在这里硬拦,否则整个品类都会被卡住。
    return {"cars": rows, "missing": [r["name"] for r in rows if r["pool"] and not r["beats"]],
            "no_pool": [r["name"] for r in rows if not r["pool"]]}


def rerender(project_id: str, idx: int) -> None:
    """门禁 B「重拍」:换一组背景重渲这一拍。刚用过的片段记成多用几次,排到后面去。"""
    pieces = db.read_json(project_id, f"beats/{idx:03d}.json", []) or []
    used = _load_used(project_id)
    for p in pieces:
        used[p["item_id"]] = used.get(p["item_id"], 0) + 3
    db.write_json(project_id, "beats_used.json", used)
    from ..edit import project as edit_project

    edit_project.mark_dirty(project_id, [idx])  # 剪辑 v2:这一拍的刀下次重新取材
    db.update_shot(project_id, idx, "draft", status="pending", draft_path=None, error=None)
    db.update_shot(project_id, idx, "final", status="pending", final_path=None, error=None)


def promote_all(project_id: str, specs: Sequence[ShotSpec]) -> int:
    """门禁 B 通过:草稿就是成片(画面不再重新生成),写进成片档。"""
    rows = {r["idx"]: r for r in db.get_shots(project_id, "draft")}
    n = 0
    for s in specs:
        r = rows.get(s.idx)
        if r and r.get("status") == "succeeded" and r.get("draft_path"):
            db.update_shot(project_id, s.idx, "final", status="succeeded",
                           final_path=r["draft_path"], consistency=r.get("consistency") or "real",
                           est_cost=0.0, error=None)
            n += 1
    return n


def _price_of(facts: Sequence[Any]) -> tuple[str, str]:
    """从事实里取入门价。返回 (价格文案, 事实 id)。

    封面上的价格和脚本里的数字一样,必须来自事实层 —— 不能手写"23.35万"。
    取**最低**的那一条:入门价就是最低售价,封面报最高价是误导。
    「反选后价格减7000元」「差价8000元」「每公里70元」这些金额不是售价,不算候选;
    换了说法没认出来的,靠下限(`_ENTRY_FLOOR_RATIO`)兜底,封面不能写「7000元起」。
    口径(basis)记在 render.json 里留痕;但**有条件的价**必须带上口径前缀:
    「限时先享价 8.98 万」写成「8.98万元起」,观众会当成常规售价 —— 红线是数字要带口径。

    `facts` 是 facts.json 里的原始字典(不是 Fact 模型):落盘的是 model_dump,
    早期版本的 enabled 存的是字符串,所以取值都做兼容。
    """
    def get(f: Any, key: str, default: Any = "") -> Any:
        if isinstance(f, dict):
            return f.get(key, default)
        return getattr(f, key, default)

    # 事实里说价格的词,不止「售价/价格」:官方口径常写「厂商指导价」「限时先享价」。
    # 只认前两个词,这些事实会被整条丢掉,入门价就只剩某一条新闻里的中段价。
    _PRICE_WORDS = ("售价", "价格", "起售", "定价", "官降", "落地",
                    "指导价", "先享价", "权益价", "元起")
    # 「9.99 万至 14.19 万元」这种区间:上限那句匹配不上「数字+元」,下限要单独认
    _RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*万\s*(?:至|到|[-~—])\s*\d")
    # 有条件的价:封面得写出来,不然等于报了个假常规价
    _CONDITIONAL = (("限时", ("限时", "先享价")), ("优惠", ("优惠", "促销", "活动价")))
    # 金额前后这些词说明它是差价 / 减价 / 分期之类,不是售价。「降至 8.98 万元」说的是售价,
    # 所以「至」「到」「为」不算填充词
    _NOT_PRICE_BEFORE = re.compile(
        r"(?:(?:[降减涨加]价|减免?|降|差|省|贵|便宜|优惠|补贴|抵扣|抵|返|送|加|多|少|低|高|让利|下调|上调)"
        r"(?:了|约|近|达|超|高达|最高|至多)*"
        r"|(?:差价|价差|差额|月供|日供|首付|定金|订金|每公里|每月|每年|保险|选装|选配)[^,。;,;\d]{0,4})\s*$")
    _NOT_PRICE_AFTER = re.compile(
        r"[的\s]*(?:差价|价差|差额|差距|优惠(?!价)|补贴|抵扣|礼金|(?:购车|置换|现金)(?:礼|券|红包))")
    # 同一款产品的最低价不会比各条价格的中位数低五倍以上,低成这样的是没认出来的零碎金额
    _ENTRY_FLOOR_RATIO = 0.2

    def is_price(claim: str, m: re.Match[str]) -> bool:
        return not (_NOT_PRICE_BEFORE.search(claim[:m.start()])
                    or _NOT_PRICE_AFTER.match(claim, m.end()))

    found: list[tuple[float, str, str, str, str]] = []  # (值, 文案, fact id, basis, claim)
    for f in facts or []:
        if get(f, "enabled", True) in (False, "False", "false", 0, "0"):
            continue
        if get(f, "scope", "") != "product":
            continue
        if get(f, "confidence", "") == "low":
            continue
        claim = str(get(f, "claim", "") or "")
        if not any(w in claim for w in _PRICE_WORDS):
            continue
        candidates: list[tuple[float, str]] = []
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(万)?元", claim):
            if not is_price(claim, m):
                continue
            value = float(m.group(1)) * (10000 if m.group(2) else 1)
            candidates.append((value, f"{m.group(1)}{'万' if m.group(2) else ''}元"))
        for m in _RANGE_RE.finditer(claim):
            if is_price(claim, m):
                candidates.append((float(m.group(1)) * 10000, f"{m.group(1)}万元"))
        found.extend((value, text, str(get(f, "id", "")), str(get(f, "basis", "") or ""), claim)
                     for value, text in candidates)
    if not found:
        return "", ""
    floor = statistics.median(c[0] for c in found) * _ENTRY_FLOOR_RATIO
    value, text, fact_id, basis, claim = min((c for c in found if c[0] >= floor),
                                             key=lambda c: c[0])
    hay = f"{basis} {claim}"
    qualifier = next((prefix for prefix, marks in _CONDITIONAL
                      if any(m in hay for m in marks)), "")
    return f"{qualifier}{text}起", fact_id


def cover_meta(project_id: str, profile: CategoryProfile, total: float) -> dict[str, Any]:
    """封面上的两行文字:角标(主体 + 入门价)和副标题(主论点)。

    副标题用主论点而不是"X分X秒 · 品类名":主论点是全片那句判断,
    放在封面上就是一句完整的钩子;时长信息对观众没有意义。
    """
    project = db.get_project(project_id) or {}
    subject = str(project.get("subject") or "")
    thesis = str(project.get("thesis") or "").strip()
    facts = db.read_json(project_id, "facts.json", []) or []
    price, fact_id = _price_of(facts)
    kicker = " · ".join(x for x in (subject, price) if x)
    subtitle = thesis or f"{int(total // 60)}分{int(total % 60)}秒 · {profile.label}"
    return {"kicker": kicker, "subtitle": subtitle, "price_fact": fact_id}


def _caption_layer(project_dir: Path, nar: dict, size: tuple[int, int], total: float) -> Path | None:
    """当前 look 用花字字幕层(Remotion)就渲一份;没开 / 渲不出来返回 None,成片退回 ASS 字幕。"""
    lk = looks.current()
    if not lk.sub_layer or not nar.get("cues"):
        return None
    from .. import caption_layer

    try:
        layer = caption_layer.build_layer(nar["cues"], size, render_mod.FPS, lk.accent, duration=total)
        return caption_layer.render_layer(layer, project_dir / "_captions")
    except Exception:  # noqa: BLE001 —— 花字只是加分项,不能让成片失败
        _log.warning("花字层生成失败,退回 ASS 字幕", exc_info=True)
        degrade.note("captions.to_ass", "花字层生成失败")
        return None


def _reveal_sfx_times(beats: Sequence[ShotSpec]) -> list[float]:
    """收集各拍上屏数字/卡片首次跳出时的全片绝对秒数,供音效轨叠加轻提示音。"""
    out: list[float] = []
    acc = 0.0
    for s in beats:
        ov = s.overlay or s.card or {}
        if s.layout == "stat" and isinstance(ov.get("at"), (int, float)):
            out.append(round(acc + float(ov["at"]), 3))
        elif s.layout in ("panel", "card", "concept", "mech"):
            for r in [*(ov.get("marks") or []), *(ov.get("rows") or [])]:
                if isinstance(r, dict) and isinstance(r.get("at"), (int, float)):
                    out.append(round(acc + float(r["at"]), 3))
                    break
        acc += max(0.0, float(s.duration or 0.0))
    return out


def _sfx_track(project_dir: Path, nar: dict, size: tuple[int, int], beats: Sequence[ShotSpec],
               total: float) -> Path | None:
    """当前 look 要音效就摆一条音效轨(章节 whoosh + 关键词/上屏数字 pop);没开 / 失败返回 None,成片不带音效。"""
    lk = looks.current()
    if not config.SFX_ENABLED or not lk.sfx or not nar.get("cues"):
        return None
    from .. import caption_layer, sfx

    try:
        layer = caption_layer.build_layer(nar["cues"], size, render_mod.FPS, lk.accent, duration=total)
        chapters, _ = chapters_of(beats)
        starts, acc = [], 0.0
        for _, dur in chapters:
            starts.append(acc)
            acc += dur
        reveals = _reveal_sfx_times(beats)
        return sfx.build_track(sfx.events_for(layer["cues"], starts, reveal_times=reveals), total,
                               project_dir / "_render" / "sfx.wav")
    except Exception:  # noqa: BLE001 —— 音效只是加分项
        _log.warning("音效轨生成失败,成片不带音效", exc_info=True)
        return None


def _dissolve_targets(beats: Sequence[ShotSpec]) -> list[int]:
    """章节交界短叠化:整屏卡片与概念动画自带入场动效,不叠化(避免与上一拍实拍画面糊在一起)。"""
    return [k for k in chapter_starts(beats)
            if 0 <= k < len(beats) and beats[k].layout not in ("card", "concept", "mech")]


def _normalised(project_dir: Path, shots: Sequence[Path], size: tuple[int, int],
                durations: Sequence[float]) -> list[Path] | None:
    """先把各拍归一化好(render.compose 会直接复用 `_render/norm_*.mp4`),给主持人层量画面
    实际时长。`durations` 要和传给 compose 的一致(含片尾卡),两边才是同一批帧数精确的缓存。
    有一拍失败就返回 None,主持人层退回按拍时长。"""
    try:
        ok, _ = render_mod.normalise_all(list(shots), project_dir / "_render", size=size, trim=None,
                                         durations=durations)
    except Exception:  # noqa: BLE001 —— 只是给主持人层对时间,失败了 compose 自己会再试
        return None
    return ok if len(ok) == len(shots) else None


def _host_seed(project_id: str) -> int:
    """眨眼节奏按项目固定,重合成不变。"""
    return sum(ord(c) for c in project_id)


def compose(project_id: str, specs: Sequence[ShotSpec], profile: CategoryProfile,
            title: str, llm: Any = None, subjects: Sequence[str] = ()) -> dict[str, Any]:
    """成片:拼各拍 + 旁白/BGM 混音 + 字幕。旁白在门禁 A 之后已经生成好了。
    `subjects`:横评车单(剪辑 v2 每一刀按 `beat_subject` 取那台车的素材)。"""
    rows = {r["idx"]: r for r in db.get_shots(project_id, "final")}
    beats = [s for s in specs if s.duration > 0]
    missing = [s.idx for s in beats if not (rows.get(s.idx) or {}).get("final_path")]
    if missing:
        raise RuntimeError(f"还有 {len(missing)} 拍没有成片:{missing[:12]}")
    nar = db.read_json(project_id, "narration.json", {}) or {}
    project_dir = config.project_dir(project_id)
    project = db.get_project(project_id) or {}
    size = aspect.frame_size(project)
    # 拼接缓存按序号命名,重拍过的拍必须重新归一化
    shutil.rmtree(project_dir / "_render", ignore_errors=True)
    result = _compose_v2(project_id, specs, rows, nar, project, size, title,
                         vocab=profile.vocab, subjects=subjects)
    if result is None:
        from ..edit import project as edit_project

        # 成片走旧合成:剪辑 v2 的时间线(门禁 B 前取的材)不再算数,使用记录退回逐拍
        edit_project.supersede(project_id, "成片走了旧合成")
        result = _compose_v1(project_id, beats, rows, nar, project, project_dir, size)
    return _finish_compose(project_id, specs, profile, title, llm, beats, nar, project,
                           project_dir, size, result)


def _compose_v2(project_id: str, specs: Sequence[ShotSpec], rows: dict, nar: dict,
                project: dict, size: tuple[int, int], title: str, *,
                vocab: Vocab | None = None,
                subjects: Sequence[str] = ()) -> Any:
    """剪辑 v2(`EDIT_V2`,见 pipeline/edit/):没开返回 None;失败记一条事件也返回 None,退回旧合成。
    取材按门禁 B 前存下的时间线回放(`edit.project.plan`),审片看到的就是成片画面。"""
    from .. import edit

    if not edit.enabled(aspect.is_portrait(project)):
        return None
    from ..edit import project as edit_project

    try:
        result = edit_project.compose(
            project_id, specs, rows, nar, size=size,
            title=str(project.get("title") or title), subject=str(project.get("subject") or ""),
            output_name=aspect.output_name(project), vocab=vocab, subjects=subjects)
    except Exception as exc:  # noqa: BLE001 —— 任何失败都退回旧合成,不拦出片
        _log.warning("剪辑 v2 合成失败,退回旧合成", exc_info=True)
        db.add_event(project_id, "edit_v2:fallback", reason=str(exc)[:300])
        degrade.note("edit_v2.to_v1", f"合成:{exc}", project_id=project_id)
        return None
    result.warnings = ["剪辑 v2 合成", *(result.warnings or [])]
    return result


def _recompose_v2(project_id: str, nar: dict, project: dict) -> Any:
    """上次成片走的是剪辑 v2:沿用它的时间线只换字幕。没开 / 没有时间线 / 失败返回 None。"""
    from .. import edit

    if not edit.enabled(aspect.is_portrait(project)):
        return None
    from ..edit import project as edit_project

    try:
        result = edit_project.recompose(project_id, nar, output_name=aspect.output_name(project))
    except Exception as exc:  # noqa: BLE001 —— 退回旧合成
        _log.warning("剪辑 v2 重合成失败,退回旧合成", exc_info=True)
        db.add_event(project_id, "edit_v2:fallback", reason=str(exc)[:300])
        degrade.note("edit_v2.to_v1", f"重合成:{exc}", project_id=project_id)
        return None
    if result is None or not result.ok:
        return None
    return result


def _compose_v1(project_id: str, beats: Sequence[ShotSpec], rows: dict, nar: dict,
                project: dict, project_dir: Path, size: tuple[int, int]) -> Any:
    """旧合成:各拍成品 concat + ASS / 花字层 + 主持人层。"""
    layer_path = _caption_layer(project_dir, nar, size, sum(s.duration for s in beats))
    sfx_path = _sfx_track(project_dir, nar, size, beats, sum(s.duration for s in beats))
    shots = [Path(rows[s.idx]["final_path"]) for s in beats]
    durations = [s.duration for s in beats]
    card = outro.build(project_dir, size)  # 没开 / 失败都是 None,成片照出
    badge = intro.build(project_dir, size)
    if card:
        shots.append(card[0])
        durations.append(card[1])
    result = render_mod.compose(
        project_id, shots,
        ass_path=Path(nar["ass_path"]) if nar.get("ass_path") else None,
        narration_path=Path(nar["narration_path"]) if nar.get("narration_path") else None,
        bgm_path=Path(nar["bgm_path"]) if nar.get("bgm_path") else None,
        size=size, durations=durations,
        output_name=aspect.output_name(project),
        layer_path=layer_path, sfx_path=sfx_path, tail_silent=bool(card),
        dissolve_into=_dissolve_targets(beats),
        intro_path=badge[0] if badge else None, intro_seconds=badge[1] if badge else 0.0,
        host=host_mod.for_compose(project_dir, nar, size, beats, render_mod.FPS,
                                  seed=_host_seed(project_id),
                                  variant=variety.parse(project.get("variant")),
                                  clips=_normalised(project_dir, shots, size, durations),
                                  dissolve_into=_dissolve_targets(beats)),
        grade=False,
    )
    return result


def _finish_compose(project_id: str, specs: Sequence[ShotSpec], profile: CategoryProfile,
                    title: str, llm: Any, beats: Sequence[ShotSpec], nar: dict, project: dict,
                    project_dir: Path, size: tuple[int, int], result: Any) -> dict[str, Any]:
    """出片之后:封面、包装、render.json、复盘特征。新旧合成共用。"""
    if not result.ok or not result.output_path:
        raise RuntimeError("合成失败:" + "; ".join(result.warnings or []))
    total = sum(s.duration for s in beats)
    meta = cover_meta(project_id, profile, total)
    # 封面底图优先用素材池里的干净官图(白底棚拍图没有第三方水印);
    # 没有官图才从成片抽帧。
    subject = str(project.get("subject") or "")
    still = library.cover_still(subject) if subject else None
    # 包装先出:统一风格封面的大标题用包装里选中的那条
    _make_packaging(project_id, profile, llm)
    from .. import cover_art, packaging

    dest_a = project_dir / aspect.cover_name(project)
    title_a = cover_art.pick_title(packaging.load(project_id), title)
    art = cover_art.build(project_id, dest_a, size=size, title=title_a, subject=subject,
                          kicker=meta["kicker"])
    cover = Path(art["path"]) if art else render_mod.build_cover(
        result.output_path, title, dest_a, subtitle=meta["subtitle"], size=size,
        still=still, kicker=meta["kicker"])
    try:
        # 成片时个别刀可能重取过(素材文件没了 / 进了排除清单):使用记录按成片重写,
        # 授权复核和跨项目去重看的是它
        materials_used(project_id, specs)
    except OSError:
        _log.warning("materials_used.json 写入失败", exc_info=True)
    source_note = footage_source_note(project_id, specs, profile.vocab.subject_label)
    if art and art.get("car_source") == "ai_generated":
        # 封面那台车是生图出来的:说清楚,别让人以为是官方实拍
        source_note = (source_note + ";封面车型图为 AI 生成示意,以官方图为准").strip(";")
    payload = {**result.to_dict(), "cover": str(cover) if cover else None, "narration": nar,
               "cover_meta": meta, "cover_still": str(still) if still else None,
               "cover_style": "art" if art else "legacy",
               "cover_car": (art or {}).get("car_source", "legacy"),
               "source_note": source_note, **_style(result.output_path, nar, project)}
    if art:
        payload["cover_art"] = {"a": art}
    db.write_json(project_id, "render.json", payload)
    try:
        db.write_json(project_id, "features.json", measured_features(project_id, specs, nar))
    except Exception:  # noqa: BLE001 —— 只是复盘用的记录,不能让成片失败
        _log.warning("features.json 写入失败", exc_info=True)
    cover_b = _make_cover_b(project_id, project, title, meta, size, result.output_path, still,
                            art=art, title_a=title_a)
    if cover_b:
        payload["cover_b"] = cover_b
        db.write_json(project_id, "render.json", payload)
    return payload


def recompose(project_id: str, specs: Sequence[ShotSpec]) -> dict[str, Any]:
    """只重出成片视频(字幕文字改过了):不动 `_render` 里已归一化的拍、不重做封面和包装。

    各拍成片没变,归一化缓存直接复用;字幕层 / 音效轨按当前 narration.json 重出。
    render.json 在原有内容上更新视频相关字段,封面等其余字段保留。"""
    rows = {r["idx"]: r for r in db.get_shots(project_id, "final")}
    beats = [s for s in specs if s.duration > 0]
    missing = [s.idx for s in beats if not (rows.get(s.idx) or {}).get("final_path")]
    if missing:
        raise RuntimeError(f"还有 {len(missing)} 拍没有成片:{missing[:12]}")
    nar = db.read_json(project_id, "narration.json", {}) or {}
    project_dir = config.project_dir(project_id)
    project = db.get_project(project_id) or {}
    size = aspect.frame_size(project)
    total = sum(s.duration for s in beats)
    result = _recompose_v2(project_id, nar, project)
    if result is not None:
        payload = {**(db.read_json(project_id, "render.json", {}) or {}), **result.to_dict(),
                   "narration": nar, **_style(result.output_path, nar, project)}
        db.write_json(project_id, "render.json", payload)
        return payload
    layer_path = _caption_layer(project_dir, nar, size, total)
    sfx_path = _sfx_track(project_dir, nar, size, beats, total)
    shots = [Path(rows[s.idx]["final_path"]) for s in beats]
    durations = [s.duration for s in beats]
    card = outro.build(project_dir, size)  # 没开 / 失败都是 None,成片照出
    badge = intro.build(project_dir, size)
    if card:
        shots.append(card[0])
        durations.append(card[1])
    result = render_mod.compose(
        project_id, shots,
        ass_path=Path(nar["ass_path"]) if nar.get("ass_path") else None,
        narration_path=Path(nar["narration_path"]) if nar.get("narration_path") else None,
        bgm_path=Path(nar["bgm_path"]) if nar.get("bgm_path") else None,
        size=size, durations=durations,
        output_name=aspect.output_name(project),
        layer_path=layer_path, sfx_path=sfx_path, tail_silent=bool(card),
        dissolve_into=_dissolve_targets(beats),
        intro_path=badge[0] if badge else None, intro_seconds=badge[1] if badge else 0.0,
        host=host_mod.for_compose(project_dir, nar, size, beats, render_mod.FPS,
                                  seed=_host_seed(project_id),
                                  variant=variety.parse(project.get("variant")),
                                  clips=_normalised(project_dir, shots, size, durations),
                                  dissolve_into=_dissolve_targets(beats)),
        grade=False,
    )
    if not result.ok or not result.output_path:
        raise RuntimeError("合成失败:" + "; ".join(result.warnings or []))
    payload = {**(db.read_json(project_id, "render.json", {}) or {}), **result.to_dict(),
               "narration": nar, **_style(result.output_path, nar, project)}
    db.write_json(project_id, "render.json", payload)
    return payload


def _style(video: Any, nar: dict, project: dict) -> dict[str, Any]:
    """成片验收(`edit.style_check`):{"style": 块}。关了(`STYLE_CHECK=0`)是 {"style": None},
    重合成时把旧片的结果盖掉。配乐是否该有看当前视觉包(编排器按项目套好了),和合成时同一个判断。"""
    if not config.STYLE_CHECK or not video:
        return {"style": None}
    from ..edit import style_check

    return {"style": style_check.measure(
        Path(video), nar.get("cues") or [], portrait=aspect.is_portrait(project),
        bgm=config.bgm_on(looks.current().bgm))}


def _make_cover_b(project_id: str, project: dict, title: str, meta: dict, size: tuple[int, int],
                  video_path: Any, still_a: Any, art: dict | None = None,
                  title_a: str = "") -> dict | None:
    """封面 B:大字版。大字取自已校验的数字型标题 / 入门价 / 主论点(取不到就不出 B)。

    底图尽量换一张**看起来不同**的官图;池子里没有第二张就用同一张,并在记录里标 same_still。
    `art`:A 版用了统一风格封面,B 也先试统一风格(两版不混风格;A 是老封面 B 也走老封面)。
    只是辅助物料:任何失败都不能让成片失败。"""
    from .. import cover_art, packaging

    try:
        pkg = packaging.load(project_id)
        price, _ = _price_of(db.read_json(project_id, "facts.json", []) or [])
        hook = packaging.cover_hook(pkg.titles if pkg else [], price=price,
                                    thesis=str(project.get("thesis") or ""))
        if not hook:
            return None
        subject = str(project.get("subject") or "")
        still = library.cover_still(subject, exclude=[still_a] if still_a else ()) if subject else None
        same = still is None and bool(still_a)
        if same:
            still = still_a
        # 标题:B 版说明文字用「选中的标题」,没有包装就用项目标题
        caption = title
        if pkg and pkg.titles:
            caption = (packaging.hook_title(pkg.titles, hook)  # 大字出自哪条,说明文字就用哪条
                       or pkg.titles[min(max(int(pkg.picked.get("title", 0)), 0), len(pkg.titles) - 1)].text)
        dest = config.project_dir(project_id) / aspect.cover_name(project, "b")
        made = cover_art.build(project_id, dest, size=size,
                               title=cover_art.b_title(pkg, title_a or caption, hook),
                               subject=subject, kicker=meta.get("kicker", ""), variant="b",
                               hook=hook,
                               exclude=[art.get("car_reference") or art["still"]]) if art else None
        if made:
            return {"path": made["path"], "hook": cover_art.usable_hook(hook), "style": "art",
                    "tone": made["tone"], "source": made["source"], "still": made["still"],
                    "car_source": made.get("car_source", "official_cutout")}
        cover = render_mod.build_cover(video_path, caption, dest, subtitle=meta.get("subtitle", ""),
                                       size=size, still=still, kicker=meta.get("kicker", ""),
                                       layout="hook", hook=hook)
        if not cover:
            return None
        return {"path": str(cover), "hook": hook, "still": str(still) if still else None,
                "same_still": same}
    except Exception as exc:  # noqa: BLE001
        db.add_event(project_id, "packaging", reason=f"封面 B 生成失败:{exc}")
        return None


def _make_packaging(project_id: str, profile: CategoryProfile, llm: Any) -> None:
    """成片后备好发布包装(3 标题 + 置顶评论)。已有就不重做,免得冲掉用户的选择。

    只是辅助物料:任何失败都只记一条事件,不能让成片失败。
    """
    from .. import packaging

    try:
        if packaging.load(project_id) is None:
            made = packaging.ensure(project_id, profile, llm)
            db.add_event(project_id, "packaging",
                         reason=f"发布包装已生成({'LLM' if made.source == 'llm' else '模板兜底'})")
    except Exception as exc:  # noqa: BLE001
        db.add_event(project_id, "packaging", reason=f"发布包装生成失败:{exc}")
