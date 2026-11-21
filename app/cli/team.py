"""`python -m app.cli team ...`:AI 团队的工具层(Web 团队页已改成只读看板)。

- `team run <角色>`:跑一次某个角色。要思考的角色(简报、选题、快反、行业日历、复盘、分发)
  走到要写字的地方停下(退出码 3),请求在 `data/_claude/team/`:
  `ask show team <id>` 看提示词,`ask answer team <id> <回答.json>` 写回答,再 `team run` 一次。
- 其余子命令是原来团队页按钮的薄封装(批选题、发布、打回、评论审核、偏好、对标……),
  复用原函数,不重写逻辑。

worker 只按节奏跑机械角色(发布状态同步、分析师、合规、素材官),见 `team/scheduler.py`。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import config, db
from .ops import OpsRejected


def _read(ref: str) -> str:
    return sys.stdin.read() if ref == "-" else Path(ref).read_text(encoding="utf-8")


def _on(value: str) -> bool:
    if value not in ("on", "off"):
        raise OpsRejected("只能是 on 或 off")
    return value == "on"


def _when(text: str) -> float | None:
    """'2026-11-22 18:30' → epoch 秒(本地时间);空 → None。"""
    if not text:
        return None
    try:
        return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()
    except ValueError as exc:
        raise OpsRejected("时间写成 YYYY-MM-DD HH:MM") from exc


def _plan(fn: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
    from ..team import plan as team_plan

    try:
        return team_plan.view(fn(*args, **kwargs))
    except team_plan.PlanError as exc:
        raise OpsRejected(str(exc)) from exc


def _guard(fn: Callable[[], Any], *errors: type[Exception]) -> Any:
    try:
        return fn()
    except errors as exc:
        raise OpsRejected(str(exc)) from exc


# --------------------------------------------------------------------------
# 总览 / 角色
# --------------------------------------------------------------------------
def status(args: argparse.Namespace) -> dict[str, Any]:
    """角色动态、待批 / 待审数、账号暂停、待 Claude 回答的团队请求。"""
    from ..llm import handoff
    from ..team import views

    data = views.overview()
    out: dict[str, Any] = {k: data.get(k) for k in ("category", "enabled", "paused", "pending",
                                                     "reviews", "held", "health", "tuning")}
    chief = data.get("chief") or {}
    brief = chief.get("brief") or {}
    out["brief"] = {"text": brief.get("text"), "todo": brief.get("todo"),
                    "made_at": brief.get("made_at")}
    out["escalations"] = chief.get("escalations")
    out["roles"] = [{"name": r["name"], "label": r["label"], "cadence": r["cadence"],
                     "last": (r.get("last") or {}).get("summary"),
                     "last_at": (r.get("last") or {}).get("started_at"),
                     "last_status": (r.get("last") or {}).get("status")} for r in data["roles"]]
    out["plan"] = [{k: i.get(k) for k in ("id", "status", "subject", "angle", "theme", "aspect",
                                          "duration", "slot_at", "project_id", "note")}
                   for i in data.get("plan") or [] if i.get("status") in views.OPEN]
    out["comments_draft"] = len(data.get("comments") or [])
    out["accounts"] = [{k: a.get(k) for k in ("id", "platform", "name", "paused")}
                       for a in data.get("accounts") or []]
    out["pending_asks"] = [{"id": r.get("id"), "purpose": r.get("purpose")}
                           for r in handoff.pending(handoff.TEAM_SCOPE)]
    return out


def run(args: argparse.Namespace) -> dict[str, Any]:
    from .. import team

    try:
        team.role(args.role)
    except KeyError as exc:
        names = "、".join(r.name for r in team.roles())
        raise OpsRejected(f"没有这个角色:{args.role}(有 {names})") from exc
    return {"role": args.role, **team.run_role(args.role, "claude")}


def roles(args: argparse.Namespace) -> list[dict[str, Any]]:
    from .. import team

    return [{"name": r.name, "label": r.label, "duty": r.duty, "cadence": r.cadence.label(),
             "auto": r.auto} for r in team.roles()]


def pause(args: argparse.Namespace) -> dict[str, Any]:
    from .. import team

    team.set_paused(_on(args.value))
    return {"paused": team.paused()}


# --------------------------------------------------------------------------
# 选题 / 成片闸
# --------------------------------------------------------------------------
def plan_list(args: argparse.Namespace) -> list[dict[str, Any]]:
    from ..team import plan as team_plan

    statuses = tuple(s for s in args.status.split(",") if s)
    rows = [team_plan.view(i) for i in db.list_plan_items(config.TEAM_CATEGORY,
                                                          statuses=statuses)][:args.limit]
    if args.full:
        return rows
    return [{k: i.get(k) for k in PLAN_BRIEF} for i in rows]


PLAN_BRIEF = ("id", "status", "subject", "angle", "theme", "aspect", "duration", "hook",
              "slot_at", "project_id", "note", "source")


def _wake_asset() -> None:
    """选题刚批:素材官马上看一眼要不要提前建池(建池本身是后台任务)。"""
    from .. import team

    team.run_role("asset", "approve")


def plan_approve(args: argparse.Namespace) -> Any:
    from ..team import plan as team_plan

    if args.all:
        n = team_plan.approve_all(config.TEAM_CATEGORY)
        if n:
            _wake_asset()
        return {"approved": n}
    if not args.item:
        raise OpsRejected("要给选题 id,或者 --all")
    out = _plan(team_plan.approve, args.item)
    _wake_asset()
    return out


def plan_reject(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import plan as team_plan

    return _plan(team_plan.reject, args.item, args.note)


def plan_patch(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import plan as team_plan

    fields: dict[str, Any] = {}
    for pair in args.set:
        key, sep, value = pair.partition("=")
        if not sep:
            raise OpsRejected(f"写成 字段=值:{pair}")
        if key == "duration":
            fields[key] = int(value)
        elif key == "slot_at":
            fields[key] = _when(value)
        else:
            fields[key] = value
    return _plan(team_plan.patch, args.item, fields)


def plan_start(args: argparse.Namespace) -> dict[str, Any]:
    """不等开工时间,马上建项目(没批的先批)。项目由 Claude 会话用 make-video 推进。"""
    from ..team import plan as team_plan
    from ..team import producer

    item = db.get_plan_item(args.item)
    if not item:
        raise OpsRejected("选题不存在")
    if item["status"] == "proposed":
        _plan(team_plan.approve, args.item)
    project_id = producer.start(args.item)
    if not project_id:
        item = db.get_plan_item(args.item) or {}
        raise OpsRejected(item.get("note") or "这条选题已经开工或不能开工")
    return {"project_id": project_id, "next": f"/make-video {project_id}"}


def plan_publish(args: argparse.Namespace) -> dict[str, Any]:
    """成片闸通过:按账号建发布任务,定时发(用户同意后才跑)。"""
    from ..team import plan as team_plan
    from ..team import publisher

    if not args.accounts:
        raise OpsRejected("至少给一个 --account(python -m app.cli ops accounts 看 id)")
    pieces = json.loads(args.pieces) if args.pieces else {}
    try:
        out = publisher.approve_cut(args.item, args.accounts, title=args.title,
                                    publish_at=_when(args.at), pieces=pieces)
    except team_plan.PlanError as exc:
        raise OpsRejected(str(exc)) from exc
    return {**out, "item": team_plan.view(out["item"])}


def _ranges(values: list[str]) -> list[list[float]]:
    out = []
    for v in values:
        a, sep, b = v.partition("-")
        if not sep:
            raise OpsRejected(f"时间段写成 起-止(秒):{v}")
        out.append([float(a), float(b)])
    return out


def plan_reject_cut(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import publisher

    return _plan(publisher.reject_cut, args.item, args.note, redo=args.redo,
                 bad_ranges=_ranges(args.bad))


def plan_redo(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import publisher

    return _plan(publisher.redo, args.item, args.note)


def plan_retry_gate(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import plan as team_plan
    from ..team import producer

    if not db.get_plan_item(args.item):
        raise OpsRejected("选题不存在")
    return team_plan.view(producer.retry_gate(args.item))


def plan_refine(args: argparse.Namespace) -> dict[str, Any]:
    """精修:open 导出到 Studio 并起 Studio;apply 应用改过的字幕(后台重出成片);status 看进度。"""
    from ..team import plan as team_plan
    from ..team import publisher

    fn = {"open": publisher.refine_open, "apply": publisher.refine_apply_start,
          "status": publisher.refine_status}[args.action]
    try:
        return fn(args.item)
    except team_plan.PlanError as exc:
        raise OpsRejected(str(exc)) from exc


# --------------------------------------------------------------------------
# 评论
# --------------------------------------------------------------------------
def comments_list(args: argparse.Namespace) -> list[dict[str, Any]]:
    states = tuple(s for s in args.state.split(",") if s)
    keep = ("id", "publication_id", "text", "kind", "kind_source", "reply_style", "reply_draft",
            "reply_source", "reply_state", "likes", "pooled")
    return [{k: c.get(k) for k in keep} for c in db.list_comments(states=states,
                                                                   limit=args.limit)]


def comments_edit(args: argparse.Namespace) -> dict[str, Any]:
    """改拟好的回复 / 改分类。改完仍要 decide approve 才发。"""
    from ..team import engagement

    if args.reply is None and args.kind is None:
        raise OpsRejected("给 --reply 或 --kind")
    return _guard(lambda: engagement.edit(args.id, reply=args.reply, kind=args.kind),
                  engagement.EngageError)


def comments_decide(args: argparse.Namespace) -> dict[str, Any]:
    """approve 批准(用户同意后,运营官下一轮发)/ skip 不回 / reset 退回草稿。"""
    from ..team import engagement

    return {"changed": _guard(lambda: engagement.decide(args.ids, args.action),
                              engagement.EngageError)}


def comments_topic(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import engagement

    _guard(lambda: engagement.set_topic(args.id, _on(args.value)), engagement.EngageError)
    return {"ok": True}


def comments_auto_thanks(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import engagement

    db.set_team_setting(engagement.AUTO_THANKS_KEY, _on(args.value))
    return {"enabled": _on(args.value)}


# --------------------------------------------------------------------------
# 活跃官 / 偏好 / 对标 / 行业日历 / 搜索词 / 其他
# --------------------------------------------------------------------------
def active(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import activator

    if args.value:
        activator.set_enabled(_on(args.value))
    return {"enabled": activator.enabled(), **activator.stats()}


def prefs(args: argparse.Namespace) -> dict[str, Any]:
    """list / add <文字> / update <id> [--text] [--status active|off] / remove <id> / rate on|off。"""
    from ..team import preference

    act, rest = args.action, args.rest
    try:
        if act == "add":
            preference.add(" ".join(rest))
        elif act == "update":
            preference.update(rest[0], text=args.text, status=args.status)
        elif act == "remove":
            preference.remove(rest[0])
        elif act == "rate":
            db.set_team_setting(preference.RATE_KEY, _on(rest[0]))
        elif act != "list":
            raise OpsRejected("动作只能是 list / add / update / remove / rate")
    except (ValueError, IndexError) as exc:
        raise OpsRejected(str(exc) or "缺参数") from exc
    return preference.overview()


def bench(args: argparse.Namespace) -> Any:
    """report / list / add <主页链接或分享短链> [--note] / on|off <sec_uid> / remove <sec_uid>。"""
    from ..team import benchmark

    act, rest = args.action, args.rest
    try:
        if act == "report":
            return benchmark.gap_report()
        if act == "list":
            return benchmark.accounts_view()
        if act == "add":
            return benchmark.add_account(rest[0], args.note)
        if act in ("on", "off"):
            benchmark.set_enabled(rest[0], act == "on")
            return {"enabled": act == "on"}
        if act == "remove":
            benchmark.remove_account(rest[0])
            return {"ok": True}
    except benchmark.BenchError as exc:
        raise OpsRejected(str(exc)) from exc
    except IndexError as exc:
        raise OpsRejected("缺参数") from exc
    raise OpsRejected("动作只能是 report / list / add / on / off / remove")


def events_add(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import events

    return _guard(lambda: events.add_manual(config.TEAM_CATEGORY, args.day, args.title,
                                            args.kind, args.car), events.EventError)


def events_dismiss(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import events

    _guard(lambda: events.dismiss(args.id), events.EventError)
    return {"ok": True}


def terms(args: argparse.Namespace) -> dict[str, Any]:
    """不给文件:列观众搜索词;给文件:记一批 [{"term", "views", "title"}](或包在 {"terms": ...} 里)。"""
    from ..team import search_terms

    if not args.file:
        return {"top": search_terms.top(50)}
    rows = json.loads(_read(args.file))
    if isinstance(rows, dict):
        rows = rows.get("terms")
    if not isinstance(rows, list):
        raise OpsRejected('要一个 JSON 数组,或 {"terms": [...]}')
    return {"taken": search_terms.record(rows), "top": search_terms.top()}


def growth(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import growth as growth_mod

    return growth_mod.summary(days=max(1, min(args.days, 90)), since=args.since or None)


def report(args: argparse.Namespace) -> Any:
    """复盘官最近一份周报(没有 → null)。"""
    return db.latest_report()


def account_resume(args: argparse.Namespace) -> dict[str, Any]:
    """合规审核官暂停的账号:用户看过作品状态后恢复自动发布。"""
    if not db.resume_account(args.account_id):
        raise OpsRejected("这个账号没有被暂停")
    return {"ok": True}


def learning(args: argparse.Namespace) -> dict[str, Any]:
    """打法手册里某条结论停用 / 恢复(停用的不进 playbook show)。"""
    if args.status not in ("active", "off"):
        raise OpsRejected("status 只能是 active 或 off")
    if not db.set_learning_status(args.learning_id, args.status):
        raise OpsRejected("没有这条结论")
    return {"ok": True}


def tuning_reset(args: argparse.Namespace) -> dict[str, Any]:
    from ..team import health

    if args.key not in health.TUNABLES:
        raise OpsRejected("没有这个参数")
    if not health.reset(args.key):
        raise OpsRejected("这个参数没调过")
    return {"ok": True}


def playbook_show(args: argparse.Namespace) -> str:
    """打法手册要点:写稿 / 包装 / 选题前读(命令行跑流水线时这些也已挂进提示词和挑选权重)。"""
    from ..team import playbook, preference, search_terms

    parts = ["# 打法手册(复盘官的结论,停用的不算)", ""]
    hint = playbook.script_hint()
    parts += ["## 写稿:账号经验", hint or "(还没有)", ""]
    parts += ["## 选题:已验证 / 应避免", playbook.prompt_text() or "(还没有)", ""]
    plan = playbook.plan()
    if plan:
        parts += ["## 正在做的配对实验(这轮固定的变量)",
                  json.dumps(plan, ensure_ascii=False, indent=1), ""]
    dims = sorted({r["dimension"] for r in db.list_learnings()})
    weights = {d: w for d in dims if (w := playbook.weights(d))}
    if weights:
        parts += ["## 写法权重(>1 多用、<1 少用;按维度)",
                  json.dumps(weights, ensure_ascii=False), ""]
    pref = preference.prompt_text()
    if pref:
        parts += ["## 审核人的口味", pref, ""]
    words = search_terms.prompt_text()
    if words:
        parts += ["## 观众搜索词", words]
    return "\n".join(parts).rstrip()


# --------------------------------------------------------------------------
# 挂到 `team` 下
# --------------------------------------------------------------------------
def register(parent: Any, add: Callable[..., argparse.ArgumentParser]) -> None:
    add("status", status, "团队总览:角色动态、待批 / 待审、待 Claude 回答的请求", parent)
    add("roles", roles, "列角色和节奏(auto = worker 自动跑)", parent)
    add("run", run, "跑一次角色(要写字时退出码 3,见 ask show team)", parent).add_argument("role")
    add("pause", pause, "暂停 / 恢复 worker 的机械角色", parent).add_argument("value")

    pl = add("plan", lambda a: None, "选题单与成片闸", parent)
    ps = pl.add_subparsers(dest="plan_cmd", required=True)
    ls = add("list", plan_list, "列选题", ps)
    ls.add_argument("--status", default="", help="逗号分隔,如 proposed,review")
    ls.add_argument("--limit", type=int, default=50)
    ls.add_argument("--full", action="store_true", help="带上依据、审核单等全部字段")
    ap = add("approve", plan_approve, "批选题(用户同意后)", ps)
    ap.add_argument("item", nargs="?", default="")
    ap.add_argument("--all", action="store_true")
    rj = add("reject", plan_reject, "驳回选题", ps)
    rj.add_argument("item")
    rj.add_argument("--note", default="")
    pa = add("patch", plan_patch, "改选题字段", ps)
    pa.add_argument("item")
    pa.add_argument("set", nargs="+", help="字段=值:subject angle theme aspect duration hook "
                                           "note slot_at(YYYY-MM-DD HH:MM)")
    add("start", plan_start, "马上开工(建项目)", ps).add_argument("item")
    pb = add("publish", plan_publish, "成片闸通过,按账号定时发(用户同意后)", ps)
    pb.add_argument("item")
    pb.add_argument("--account", dest="accounts", action="append", default=[])
    pb.add_argument("--title", default="")
    pb.add_argument("--at", default="", help="发布时刻 YYYY-MM-DD HH:MM,空 = 服务默认")
    pb.add_argument("--pieces", default="", help='衍生品发哪些账号 {"note": ["acc_..."]}')
    rc = add("reject-cut", plan_reject_cut, "打回成片", ps)
    rc.add_argument("item")
    rc.add_argument("--note", default="")
    rc.add_argument("--redo", action="store_true", help="按意见重做(开一条不用再批的返工题)")
    rc.add_argument("--bad", action="append", default=[], help="有问题的时间段 起-止(秒)")
    rd = add("redo", plan_redo, "失败 / 驳回 / 过期的题按原因重开", ps)
    rd.add_argument("item")
    rd.add_argument("--note", default="")
    add("retry-gate", plan_retry_gate, "门禁被拦、改好后清掉拦截", ps).add_argument("item")
    rf = add("refine", plan_refine, "精修:open / apply / status", ps)
    rf.add_argument("action", choices=("open", "apply", "status"))
    rf.add_argument("item")

    cm = add("comments", lambda a: None, "评论审核", parent)
    cs = cm.add_subparsers(dest="comments_cmd", required=True)
    cl = add("list", comments_list, "列评论", cs)
    cl.add_argument("--state", default="draft", help="draft / approved / skipped / sent …,逗号分隔")
    cl.add_argument("--limit", type=int, default=60)
    ce = add("edit", comments_edit, "改回复 / 改分类", cs)
    ce.add_argument("id")
    ce.add_argument("--reply", default=None)
    ce.add_argument("--kind", default=None)
    cd = add("decide", comments_decide, "approve / skip / reset 一批评论", cs)
    cd.add_argument("action", choices=("approve", "skip", "reset"))
    cd.add_argument("ids", nargs="+")
    ct = add("topic", comments_topic, "问题类评论进 / 出选题池", cs)
    ct.add_argument("id")
    ct.add_argument("value")
    add("auto-thanks", comments_auto_thanks, "夸类模板感谢不等批就发:on / off", cs).add_argument(
        "value")

    add("active", active, "活跃官:看额度;给 on / off 就开关", parent).add_argument(
        "value", nargs="?", default="")
    pf = add("prefs", prefs, "审核偏好:list / add / update / remove / rate", parent)
    pf.add_argument("action")
    pf.add_argument("rest", nargs="*")
    pf.add_argument("--text", default=None)
    pf.add_argument("--status", default=None)
    bn = add("bench", bench, "对标号:report / list / add / on / off / remove", parent)
    bn.add_argument("action")
    bn.add_argument("rest", nargs="*")
    bn.add_argument("--note", default="")
    ev = add("events", lambda a: None, "行业日历", parent)
    es = ev.add_subparsers(dest="events_cmd", required=True)
    ea = add("add", events_add, "手动记一个事件", es)
    ea.add_argument("day", help="YYYY-MM-DD")
    ea.add_argument("title")
    ea.add_argument("--kind", default="other")
    ea.add_argument("--car", default="")
    add("dismiss", events_dismiss, "划掉一个事件", es).add_argument("id")
    add("terms", terms, "观众搜索词:不给文件列出;给 JSON 文件记一批", parent).add_argument(
        "file", nargs="?", default="")
    gr = add("growth", growth, "涨粉看板", parent)
    gr.add_argument("--days", type=int, default=14)
    gr.add_argument("--since", default="")
    add("report", report, "复盘官最近一份周报", parent)
    add("account-resume", account_resume, "恢复被合规暂停的账号", parent).add_argument("account_id")
    lr = add("learning", learning, "停用 / 恢复打法手册里的一条结论", parent)
    lr.add_argument("learning_id")
    lr.add_argument("status")
    add("tuning-reset", tuning_reset, "流程体检调过的参数恢复默认", parent).add_argument("key")
    add("playbook", playbook_show, "打法手册要点(写稿 / 包装 / 选题前读)", parent)
