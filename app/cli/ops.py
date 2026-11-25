"""`python -m app.cli ops ...`:原来在 Web 上点的运维操作(Web 已改成只读看板)。

每个命令都是现有函数的薄封装。登录 / 过验证码会打开有头浏览器并**等人在窗口里操作完**,
从 Claude Code 里跑时放后台(run_in_background),别在前台干等。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import time
from collections.abc import Callable
from typing import Any

from .. import config, db

#: 扫码登录的发布平台
LOGIN_URLS = {"xiaohongshu": "https://creator.xiaohongshu.com/login",
              "channels": "https://channels.weixin.qq.com/login",
              "douyin": "https://creator.douyin.com/"}


class OpsRejected(RuntimeError):
    """参数或状态不对。main 里转成退出码 2。"""


def _need_project(pid: str) -> dict[str, Any]:
    row = db.get_project(pid)
    if not row:
        raise OpsRejected(f"项目不存在:{pid}")
    return row


def _pipeline(fn: Callable[[], Any]) -> Any:
    from ..pipeline import orchestrator

    try:
        return fn()
    except orchestrator.PipelineError as exc:
        raise OpsRejected(str(exc)) from exc


# --------------------------------------------------------------------------
# 项目
# --------------------------------------------------------------------------
def delete_project(args: argparse.Namespace) -> dict[str, Any]:
    """删项目(标 CANCELLED、删项目目录)。`--pool` 连这台车 / 这几台车的素材池一起删
    (池子跨项目共享,有别的项目在用就不删,记进 pools_blocked)。"""
    from .. import maintenance
    from ..state import State

    row = _need_project(args.project)
    pid = args.project
    db.delete_shots(pid, "draft")
    db.delete_shots(pid, "final")
    db.update_project(pid, state=str(State.CANCELLED))
    shutil.rmtree(config.project_dir(pid), ignore_errors=True)
    out: dict[str, Any] = {"ok": True, "project_id": pid}
    if args.pool:
        names = [row.get("subject") or ""]
        try:
            items = json.loads(row.get("subjects") or "[]")
        except (json.JSONDecodeError, TypeError):
            items = []
        names += [str(i["name"]) for i in items or [] if isinstance(i, dict) and i.get("name")]
        evicted: list[str] = []
        blocked: list[str] = []
        for name in filter(None, names):
            res = maintenance.evict_pool(name, force=False)
            (evicted if res.get("ok") else blocked).append(name)
        out.update(pools_evicted=evicted, pools_blocked=blocked)
    return out


def set_look(args: argparse.Namespace) -> dict[str, Any]:
    from ..pipeline import orchestrator

    _need_project(args.project)
    return _pipeline(lambda: orchestrator.set_look(args.project, args.look))


def set_concept_style(args: argparse.Namespace) -> dict[str, Any]:
    from ..pipeline import orchestrator

    _need_project(args.project)
    return _pipeline(lambda: orchestrator.set_concept_style(args.project, args.style))


def set_budget(args: argparse.Namespace) -> dict[str, Any]:
    """改等效用量上限;项目正因配额暂停时顺带恢复。"""
    from ..pipeline import orchestrator

    _need_project(args.project)
    return _pipeline(lambda: orchestrator.set_budget(args.project, args.budget))


def rebuild_library(args: argparse.Namespace) -> dict[str, Any]:
    """马上重找一轮素材源、下载打标(交给 worker 的后台任务)。"""
    from ..pipeline import orchestrator

    _need_project(args.project)
    return _pipeline(lambda: orchestrator.rebuild_library(args.project))


def retry_shot(args: argparse.Namespace) -> dict[str, Any]:
    from ..pipeline import orchestrator

    _need_project(args.project)
    _pipeline(lambda: orchestrator.retry(args.project, args.idx, args.stage))
    return {"ok": True, "project_id": args.project, "idx": args.idx, "stage": args.stage}


def evict_pool(args: argparse.Namespace) -> dict[str, Any]:
    """删一个素材池。还有项目在用时拒绝,除非 `--force`。"""
    from .. import maintenance

    out = maintenance.evict_pool(args.subject, force=args.force)
    if not out.get("ok"):
        raise OpsRejected(str(out.get("reason") or "驱逐失败"))
    return out


# --------------------------------------------------------------------------
# 发布
# --------------------------------------------------------------------------
def pick_packaging(args: argparse.Namespace) -> dict[str, Any]:
    """选定发布用的标题(第几条,从 0 起)/ 封面(a | b)。"""
    from ..pipeline import packaging

    _need_project(args.project)
    try:
        done = packaging.set_picked(args.project, title=args.title, cover=args.cover or None)
    except ValueError as exc:
        raise OpsRejected(str(exc)) from exc
    if done is None:
        raise OpsRejected("还没有发布包装")
    return {"ok": True, "project_id": args.project, "title": args.title, "cover": args.cover}


def publish(args: argparse.Namespace) -> dict[str, Any]:
    """给每个账号建一条发布任务(worker 的发布服务去传)。**只在用户点头后跑。**"""
    from ..publish import accounts as accounts_mod
    from ..publish import service as publish_service

    _need_project(args.project)
    if not args.accounts:
        raise OpsRejected("没有选账号(--account 可多次)")
    at = _publish_at(args.at)
    title = (args.title or "").strip()
    overrides: dict[str, dict[str, Any]] = {}
    if title:
        for aid in args.accounts:
            acc = accounts_mod.get_account(aid)
            if acc:
                overrides[acc.platform] = {"title": title}
    try:
        out = publish_service.enqueue(args.project, account_ids=list(args.accounts),
                                      overrides=overrides, force=args.force,
                                      scheduled_at=at)
    except ValueError as exc:
        raise OpsRejected(str(exc)) from exc
    return {**out, "scheduled_at": at}


def _publish_at(text: str) -> float | None:
    """'2026-11-25 18:30' → epoch 秒(本地时间);空 → None(马上传)。过去的时刻拒掉。"""
    if not text:
        return None
    try:
        at = dt.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M").timestamp()
    except ValueError as exc:
        raise OpsRejected("--at 写成 YYYY-MM-DD HH:MM") from exc
    if at < time.time():
        raise OpsRejected(f"--at 已经过了:{text}(要马上发就别带 --at)")
    return at


def publish_retry(args: argparse.Namespace) -> dict[str, Any]:
    from ..publish import service as publish_service

    if not db.get_publication(args.pub_id):
        raise OpsRejected("任务不存在")
    try:
        return publish_service.retry(args.pub_id)
    except ValueError as exc:
        raise OpsRejected(str(exc)) from exc


def accounts(args: argparse.Namespace) -> list[dict[str, Any]]:
    from ..publish import accounts as publish_accounts

    return [publish_accounts.account_view(a)
            for a in publish_accounts.list_accounts(args.platform or None)]


def account_check(args: argparse.Namespace) -> dict[str, Any]:
    """连通性自检:登录态还在吗、缺哪个权限。"""
    from ..publish import accounts as publish_accounts
    from ..publish.registry import adapter_for

    account = publish_accounts.get_account(args.account_id)
    if not account:
        raise OpsRejected("账号不存在")
    try:
        status = adapter_for(account.platform).check_account(account)
    except Exception as exc:  # noqa: BLE001 - 自检失败本身就是结论
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "hint": ""}
    return {"ok": status.ok, "message": status.message, "hint": status.hint}


def account_delete(args: argparse.Namespace) -> dict[str, Any]:
    from ..publish import accounts as publish_accounts

    if not db.get_account(args.account_id):
        raise OpsRejected("账号不存在")
    publish_accounts.delete_account(args.account_id)
    return {"ok": True}


# --------------------------------------------------------------------------
# 登录 / 风控
# --------------------------------------------------------------------------
def login(args: argparse.Namespace) -> dict[str, Any]:
    """打开有头浏览器扫码 / 登录,登录成功自动存好关窗。阻塞到登录完或超时。

    发布平台:xiaohongshu / channels / douyin;素材源:dongchedi(懂车帝图库)/ douyin-web
    (抖音网页版,拉官方号投稿)。"""
    from ..providers import official
    from ..publish import browser as publish_browser

    if args.target in LOGIN_URLS:
        publish_browser.login(args.target, LOGIN_URLS[args.target])
    elif args.target == "dongchedi":
        publish_browser.login(official.DCD_LOGIN_KEY, "https://www.dongchedi.com/",
                              timeout=900, done_cookie=official.DCD_LOGIN_COOKIE)
    elif args.target == "douyin-web":
        publish_browser.login(official.DOUYIN_LOGIN_KEY, "https://www.douyin.com/",
                              timeout=900, done_cookie=official.DOUYIN_LOGIN_COOKIE)
    else:
        raise OpsRejected(f"不认识的登录目标:{args.target}")
    return {"ok": True, "target": args.target}


def unblock(args: argparse.Namespace) -> dict[str, Any]:
    """打开有头浏览器让人手动过验证码;关窗后登录态保存,拦截记录和冷却一起清。"""
    from ..providers import browser_fetch

    if not args.url.startswith(("http://", "https://")):
        raise OpsRejected("url 要以 http:// 或 https:// 开头")
    path = browser_fetch.unblock(args.url)
    return {"ok": True, "state": str(path)}


def clear_cooldown(args: argparse.Namespace) -> dict[str, Any]:
    """人确认接口已恢复:解除冷却(冷却中的见 /api/health 的 cooldowns)。"""
    from ..providers import cooldown

    cooldown.clear(args.key)
    return {"ok": True, "key": args.key}


# --------------------------------------------------------------------------
# 装配
# --------------------------------------------------------------------------
def register(parent: Any, add: Callable[..., argparse.ArgumentParser]) -> None:
    """把 ops 子命令挂到 `ops` 下。`add(name, fn, help, parent)` 来自 main.build_parser。"""
    def pid(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("project", help="项目 id(p_...)")
        return p

    d = pid(add("delete", delete_project, "删项目(--pool 连素材池)", parent))
    d.add_argument("--pool", action="store_true")
    pid(add("look", set_look, "改视觉包(渲染开始前)", parent)).add_argument("look")
    pid(add("concept-style", set_concept_style, "改概念动画风格", parent)).add_argument("style")
    pid(add("budget", set_budget, "改用量上限(配额暂停时顺带恢复)", parent)).add_argument(
        "budget", type=float)
    pid(add("library-rebuild", rebuild_library, "重找素材源并打标(后台)", parent))
    r = pid(add("retry", retry_shot, "重试失败的一拍", parent))
    r.add_argument("idx", type=int)
    r.add_argument("--stage", default="final", choices=("draft", "final"))
    ev = add("evict-pool", evict_pool, "删素材池(有项目在用拒绝)", parent)
    ev.add_argument("subject")
    ev.add_argument("--force", action="store_true")

    pk = pid(add("pick", pick_packaging, "选定发布标题 / 封面", parent))
    pk.add_argument("--title", type=int, default=None, help="第几条标题(从 0 起)")
    pk.add_argument("--cover", default="", choices=("", "a", "b"))
    pb = pid(add("publish", publish, "建发布任务(用户同意后)", parent))
    pb.add_argument("--account", dest="accounts", action="append", default=[])
    pb.add_argument("--force", action="store_true", help="已发过的也再发")
    pb.add_argument("--title", default="", help="换掉包装里选定的标题")
    pb.add_argument("--at", default="", help="发布时刻 YYYY-MM-DD HH:MM,空 = 马上传")
    add("publish-retry", publish_retry, "重试失败的发布", parent).add_argument("pub_id")
    add("accounts", accounts, "列发布账号", parent).add_argument("--platform", default="")
    add("account-check", account_check, "账号连通性自检", parent).add_argument("account_id")
    add("account-delete", account_delete, "删发布账号", parent).add_argument("account_id")

    add("login", login, "有头浏览器登录(阻塞到登录完)", parent).add_argument(
        "target", help="xiaohongshu | channels | douyin | dongchedi | douyin-web")
    add("unblock", unblock, "有头浏览器手动过验证码", parent).add_argument("url")
    add("clear-cooldown", clear_cooldown, "解除接口冷却", parent).add_argument("key")
