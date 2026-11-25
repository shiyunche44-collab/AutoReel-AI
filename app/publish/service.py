"""发布编排:建任务、状态机、失败重试、后台执行。

**为什么发布要落库**:上传 100MB 可能要几分钟,HTTP 请求不可能等它。所以
「发布」在这里不是一次函数调用,而是一条**持久化的任务**:

```
pending ──► uploading ──► submitted ──► published
   │            │             │
   └────────────┴─────────────┴──────► failed ──(可重试且未超次数)──► pending
```

调度器每轮从库里领几条待办,推进一步就落一次库。好处有三个:
- **幂等**:唯一索引 `(项目, 账号, 画幅)` 保证同一条视频不会发两次;
- **断点续跑**:进程重启后任务还在库里,接着传;
- **多平台不回滚**:B站成了、抖音挂了,B站还是 `published`,抖音单独重试。

执行放在**独立 daemon 线程**里,不和 FastAPI 的事件循环抢时间 ——
上传几��钟绝不能把 Web 卡住。
"""
from __future__ import annotations

import json
import logging
import random
import threading
import time
from pathlib import Path
from typing import Any

from .. import config, db
from ..pipeline import aspect as aspect_mod
from . import accounts as accounts_mod
from . import metadata as md
from .base import Account, PublishError, PublishRequest, PublishResult
from .registry import LANDSCAPE, adapter_for, rule_for

log = logging.getLogger(__name__)

#: 单条发布最多尝试几次(含首次)
MAX_ATTEMPTS = 3
#: 重试退避基数(秒):1 → 4 → 16
BACKOFF_BASE = 1.0
#: 后台轮询间隔(秒)
TICK_SECONDS = 20

#: 状态取值
PENDING = "pending"
UPLOADING = "uploading"
SUBMITTED = "submitted"
PUBLISHED = "published"
FAILED = "failed"

#: 账号上次发稿时间(内存态),用于"同账号两次发布之间留间隔"
_last_publish_at: dict[str, float] = {}
_lock = threading.Lock()


# --------------------------------------------------------------------------
# 产物
# --------------------------------------------------------------------------
# 文件名的唯一定义在 `pipeline/aspect.py`。一个项目只有一种画幅、只出一份成片 ——
# 画幅在新建项目时就定了,发布层不再"按平台补一版另一个画幅"。
def artifact_name(aspect: str) -> str:
    return aspect_mod.output_name_for(aspect)


def cover_name(aspect: str) -> str:
    return aspect_mod.cover_name_for(aspect)


def artifact_path(project_id: str, aspect: str) -> Path:
    return config.project_dir(project_id) / artifact_name(aspect)


def cover_path(project_id: str, aspect: str) -> Path:
    return config.project_dir(project_id) / cover_name(aspect)


# --------------------------------------------------------------------------
# 文案
# --------------------------------------------------------------------------
def build_context(project_id: str) -> md.ContentContext:
    """把项目已有产物拼成文案上下文(不重新跑 LLM)。"""
    row = db.get_project(project_id) or {}
    segments = db.read_json(project_id, "script.json", []) or []
    facts = db.read_json(project_id, "facts.json", []) or []
    render = db.read_json(project_id, "render.json", {}) or {}
    disclaimers: list[str] = []
    subject_label = "产品"
    theme_tags: tuple[str, ...] = ()
    try:
        from ..categories import load_profile

        profile = load_profile(row.get("category") or "auto_long")
        disclaimers = list(profile.required_disclaimers)
        subject_label = profile.vocab.subject_label
        if row.get("theme"):
            theme_tags = tuple(profile.theme_spec(row["theme"]).tags)
    except Exception as exc:  # noqa: BLE001 - 品类配置坏了不该拦住发布
        log.warning("品类配置坏了不该拦住发布: %s", exc)
    topics: list[str] = []
    for fact in facts:
        topic = str((fact or {}).get("topic") or "").strip()
        if topic and topic not in topics:
            topics.append(topic)
    return md.ContentContext(
        subject=str(row.get("subject") or ""),
        title=str(row.get("title") or row.get("subject") or ""),
        thesis=str(row.get("thesis") or ""),
        segments=[str(s.get("text") or "") for s in segments if isinstance(s, dict)],
        topics=topics,
        disclaimers=disclaimers,
        source_note=str(render.get("source_note") or ""),
        category=str(row.get("category") or ""),
        subject_label=subject_label,
        series=_series_name(row),
        roundup=len(db.project_subjects(row)) > 1,
        theme_tags=theme_tags,
    )


def _series_name(row: dict) -> str:
    from ..pipeline import series, variety

    return series.of_variant(variety.parse(row.get("variant")))[0]


def forbidden_hits(text: str, category: str, theme: str = "") -> list[str]:
    """文案里的违禁词。命中就**不发布** —— 投放被拒是白忙一场。

    复用品类 YAML 的禁用词表(广告法绝对化用语 + 品类专属)与方向的附加禁用词。
    """
    try:
        from ..categories import load_profile

        profile = load_profile(category or "auto_long")
    except Exception:  # noqa: BLE001
        return []
    terms = set(profile.forbidden_terms)
    try:
        spec = profile.theme_spec(theme or None)
        terms.update(spec.extra_forbidden_terms)
    except Exception as exc:  # noqa: BLE001
        log.warning("service:128 的可忽略异常: %s", exc)
    return sorted(t for t in terms if t and t in text)


# --------------------------------------------------------------------------
# 建任务
# --------------------------------------------------------------------------
def enqueue(project_id: str, *, account_ids: list[str],
            overrides: dict[str, dict[str, Any]] | None = None,
            force: bool = False,
            scheduled_at: float | None = None) -> dict[str, list[Any]]:
    """为每个账号建一条发布任务,画幅就是**项目的画幅**。已发过的默认跳过(幂等)。

    `scheduled_at`(epoch 秒)建任务时就写进去,worker 到点才传;None = 马上传。

    平台推荐的画幅与项目不一致时(竖屏项目发 B站 / YouTube,横屏项目发抖音)
    照发,但在 `warnings` 里提示一句 —— 画幅是建项目时选的,这里不替用户改。
    """
    project = db.get_project(project_id)
    if not project:
        raise ValueError("项目不存在")
    if not account_ids:
        return {"created": [], "skipped": []}
    overrides = overrides or {}
    ctx = build_context(project_id)
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    warnings: list[str] = []
    project_aspect = aspect_mod.of(project)

    for account_id in account_ids:
        account = accounts_mod.get_account(account_id)
        if not account or not account.enabled:
            continue
        rule = rule_for(account.platform)
        warning = aspect_warning(account.platform, project_aspect)
        if warning and warning not in warnings:
            warnings.append(warning)
        for aspect in (project_aspect,):
            existing = db.find_publication(project_id, account_id, aspect)
            if existing and not force:
                skipped.append(existing)
                continue
            meta = md.metadata_for(account.platform, ctx)
            over = overrides.get(account.platform) or {}
            choice = _packaging_choice(project_id, str(over.get("title") or ""), ctx.title)
            title = str(over.get("title") or choice["title"] or meta["title"])
            description = str(over.get("description") or meta["description"])
            tags = [str(t) for t in (over.get("tags") or meta["tags"])]
            rule = rule_for(account.platform)
            title = md.clamp_title(title, rule.title_max, rule.title_soft)
            description = md.clamp_title(description, rule.desc_max) if len(description) > rule.desc_max \
                else description

            if existing and force:
                db.update_publication(existing["id"], state=PENDING, error="", attempts=0,
                                      title=title, description=description,
                                      tags=json.dumps(tags, ensure_ascii=False),
                                      variant=_variant_json(choice),
                                      remote_id="", remote_url="", upload_id="",
                                      published_at=None,
                                      **({"scheduled_at": scheduled_at}
                                         if scheduled_at is not None else {}))
                row = db.get_publication(existing["id"])
            else:
                from ..models import new_id

                pub_id = new_id("pub_")
                now = time.time()
                db.create_publication({
                    "id": pub_id, "project_id": project_id, "account_id": account_id,
                    "platform": account.platform, "aspect": aspect,
                    "artifact": artifact_name(aspect), "title": title,
                    "description": description, "tags": json.dumps(tags, ensure_ascii=False),
                    "variant": _variant_json(choice),
                    "state": PENDING, "scheduled_at": scheduled_at,
                    "created_at": now, "updated_at": now,
                })
                row = db.get_publication(pub_id)
            assert row is not None
            db.add_event(project_id, f"publish:{account.platform}", src=str(project.get("state")),
                         reason=f"排队发布到{rule.label}({aspect})")
            created.append(row)

    return {"created": created, "skipped": skipped, "warnings": warnings}


def enqueue_piece(project_id: str, account_id: str, piece: str, *, aspect: str, artifact: str,
                  title: str, description: str = "", tags: list[str] | None = None,
                  scheduled_at: float | None = None) -> dict[str, Any] | None:
    """分发官的衍生品(图文笔记 / 竖版切片)建一条发布任务。已有就返回 None(幂等)。

    `artifact` 是相对项目目录的文件名;笔记的图片清单发布时从 `repurpose.json` 读。
    文案已经在分发官那里按平台写好、查过禁用词,这里只按平台上限截长度。"""
    account = accounts_mod.get_account(account_id)
    if not account or not account.enabled:
        return None
    if db.find_publication(project_id, account_id, aspect, piece):
        return None
    from ..models import new_id

    rule = rule_for(account.platform)
    pub_id = new_id("pub_")
    now = time.time()
    db.create_publication({
        "id": pub_id, "project_id": project_id, "account_id": account_id,
        "platform": account.platform, "aspect": aspect, "artifact": artifact, "piece": piece,
        "title": md.clamp_title(title, rule.title_max, rule.title_soft),
        "description": description[:rule.desc_max],
        "tags": json.dumps(list(tags or []), ensure_ascii=False),
        "state": PENDING, "scheduled_at": scheduled_at, "created_at": now, "updated_at": now,
    })
    db.add_event(project_id, f"publish:{account.platform}", reason=f"排队发布{piece}到{rule.label}")
    return db.get_publication(pub_id)


def piece_path(row: dict[str, Any]) -> Path:
    """这条任务要传的文件:主片按画幅,衍生品按 artifact。"""
    if row.get("piece"):
        return config.project_dir(row["project_id"]) / str(row.get("artifact") or "")
    return artifact_path(row["project_id"], row.get("aspect") or LANDSCAPE)


def _piece_extra(row: dict[str, Any]) -> tuple[dict[str, Any], Path | None]:
    """衍生品的额外参数:笔记给图片清单(第一张当封面)。"""
    if row.get("piece") != "note":
        return {}, None
    manifest = db.read_json(row["project_id"], "repurpose.json", {}) or {}
    root = config.project_dir(row["project_id"])
    images = [root / name for name in ((manifest.get("note") or {}).get("images") or [])]
    images = [p for p in images if p.is_file()]
    return {"images": images}, (images[0] if images else None)


def _packaging_choice(project_id: str, override: str, original: str) -> dict[str, str]:
    """发布用哪个标题、哪版封面。标题优先级:用户在发布时手改的 > 包装里选中的 > 原标题。
    返回 {"title": 选中的包装标题或空, "kind": 写法, "source": override|picked|original, "cover": a|b}。"""
    from ..pipeline import packaging

    try:
        pick = packaging.publish_choice(project_id)
    except Exception:  # noqa: BLE001 - 包装是辅助,坏了就按原样发
        pick = {"title": "", "kind": "", "cover": "a"}
    if override.strip():
        # 手改的标题恰好是某个候选就仍记它的写法,否则记 custom
        pkg = packaging.load(project_id)
        kind = next((t.kind for t in (pkg.titles if pkg else []) if t.text == override.strip()), "custom")
        return {"title": "", "kind": kind, "source": "override", "cover": pick["cover"]}
    if pick["title"]:
        return {**pick, "source": "picked"}
    return {"title": "", "kind": "", "source": "original", "cover": pick["cover"]}


def _variant_json(choice: dict[str, str]) -> str:
    return json.dumps({"title_kind": choice.get("kind", ""), "title_source": choice.get("source", ""),
                       "cover": choice.get("cover", "a")}, ensure_ascii=False)


def _variant_of(row: dict[str, Any]) -> dict[str, str]:
    try:
        data = json.loads(row.get("variant") or "{}")
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError, AttributeError):
        return {}


def aspect_warning(platform: str, project_aspect: str) -> str:
    """平台推荐画幅与项目画幅不一致时的提示;一致返回空串。"""
    rule = rule_for(platform)
    if rule.aspect == project_aspect:
        return ""
    return f"{rule.label}推荐{aspect_mod.label(rule.aspect)},这个项目是{aspect_mod.label(project_aspect)}"


# --------------------------------------------------------------------------
# 推进
# --------------------------------------------------------------------------
def _tags_of(row: dict[str, Any]) -> list[str]:
    try:
        data = json.loads(row.get("tags") or "[]")
        return [str(t) for t in data] if isinstance(data, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _cover_for(project_id: str, aspect: str, platform: str, variant: str = "a") -> Path | None:
    """封面文件。小红书的封面是 3:4:竖屏项目有 3:4 裁切版就用它。
    variant="b" 取大字版;B 文件不在了就退回 A。"""
    from ..pipeline.narration import cover_3x4_path

    cover = cover_path(project_id, aspect)
    if variant == "b":
        alt = config.project_dir(project_id) / aspect_mod.cover_name_for(aspect, "b")
        if alt.is_file():
            cover = alt
    if platform == "xiaohongshu" and cover_3x4_path(cover).is_file():
        return cover_3x4_path(cover)
    return cover if cover.is_file() else None


def _request_for(row: dict[str, Any], account: Account) -> PublishRequest:
    project_id = row["project_id"]
    aspect = row.get("aspect") or LANDSCAPE
    extra = dict(account.meta)
    # 分区 / 频道等平台特定设置从账号 meta 继承
    for key in ("tid", "category_id", "privacy_status", "playlist_id"):
        if key in account.meta:
            extra[key] = account.meta[key]
    pub_id = row["id"]
    piece_extra, piece_cover = _piece_extra(row)
    extra.update(piece_extra)

    def _save_session(session: str) -> None:
        """上传会话落库 —— 进程重启后能接着传,不用从头再来。"""
        try:
            db.update_publication(pub_id, upload_id=session[:4000])
        except Exception as exc:  # noqa: BLE001 - 存不下也不该让发布失败
            log.warning("存不下也不该让发布失败: %s", exc)

    return PublishRequest(
        project_id=project_id,
        account_id=account.id,
        platform=row["platform"],
        aspect=aspect,
        video_path=piece_path(row),
        cover_path=piece_cover if row.get("piece") else _cover_for(
            project_id, aspect, account.platform, _variant_of(row).get("cover", "a")),
        title=row.get("title") or "",
        description=row.get("description") or "",
        tags=_tags_of(row),
        extra=extra,
        upload_id=row.get("upload_id") or "",
        on_session=_save_session,
    )


def _ensure_artifact(row: dict[str, Any]) -> None:
    """成片必须已经在了。画幅建项目时就定了,这里不再补渲另一个画幅。"""
    path = piece_path(row)
    if row.get("piece") == "note":
        if not _piece_extra(row)[0].get("images"):
            raise PublishError("图文笔记的图片不在了", retryable=False)
        return
    if not path.is_file():
        raise PublishError(f"成片不存在:{path.name}", retryable=False)


def attempt(row: dict[str, Any]) -> PublishResult:
    """跑一次发布。失败抛 `PublishError`。"""
    account = accounts_mod.get_account(row["account_id"])
    if not account:
        raise PublishError("账号不存在", retryable=False)
    if not account.enabled:
        raise PublishError("账号已停用", retryable=False)
    _ensure_artifact(row)

    req = _request_for(row, account)
    adapter = adapter_for(row["platform"])
    result = adapter.publish(req, account)
    if not result.ok:
        raise PublishError(result.message or "发布失败", retryable=False)
    return result


def advance(pub_id: str) -> dict[str, Any]:
    """推进一条任务一步。返回本次动作描述。"""
    row = db.get_publication(pub_id)
    if not row:
        return {"ok": False, "message": "任务不存在"}
    if row["state"] in (PUBLISHED, SUBMITTED):
        return {"ok": True, "state": row["state"], "skipped": "已完成"}
    account = accounts_mod.get_account(row["account_id"])
    if not account:
        db.update_publication(pub_id, state=FAILED, error="账号不存在")
        return {"ok": False, "state": FAILED, "message": "账号不存在"}

    # 文案违禁词:投放被拒等于白忙,这里直接拦住
    project = db.get_project(row["project_id"]) or {}
    hits = forbidden_hits(f"{row.get('title') or ''} {row.get('description') or ''}",
                          project.get("category", ""), project.get("theme", ""))
    if hits:
        db.update_publication(pub_id, state=FAILED,
                              error=f"文案含禁用词:{'、'.join(hits)}")
        return {"ok": False, "state": FAILED, "message": f"文案含禁用词:{'、'.join(hits)}"}

    # 抢占:同一条任务只能有一个执行者。调度线程和手动重试可能同时盯上它,
    # 两边都传一遍就会在账号里留下两条一样的作品(实跑踩过:一条片子发了 4 遍)。
    if not db.cas_publication_state(pub_id, ("pending",), UPLOADING):
        return {"ok": False, "state": row["state"], "skipped": "别的执行流正在发这条"}
    try:
        result = attempt(row)
    except PublishError as exc:
        attempts = (row.get("attempts") or 0) + 1
        if not exc.retryable or attempts >= MAX_ATTEMPTS:
            # 彻底失败:上传会话也没用了,清掉,下次从头传
            db.update_publication(pub_id, state=FAILED, error=exc.message, attempts=attempts,
                                  upload_id="")
            return {"ok": False, "state": FAILED, "message": exc.message}
        db.update_publication(pub_id, state=PENDING, error=exc.message, attempts=attempts)
        return {"ok": False, "state": PENDING, "message": exc.message, "retryable": True}
    except Exception as exc:  # noqa: BLE001 - 适配器可能抛任何东西
        attempts = (row.get("attempts") or 0) + 1
        db.update_publication(pub_id, state=FAILED, error=f"{type(exc).__name__}: {exc}",
                              attempts=attempts, upload_id="")
        return {"ok": False, "state": FAILED, "message": str(exc)}

    now = time.time()
    db.update_publication(
        pub_id,
        state=result.state or PUBLISHED,
        remote_id=result.remote_id or "",
        remote_url=result.remote_url or "",
        error="" if result.ok else (result.message or ""),
        attempts=(row.get("attempts") or 0) + 1,
        published_at=now if result.state == PUBLISHED else None,
        upload_id="",
    )
    db.add_event(row["project_id"], f"publish:{row['platform']}", src=PUBLISHED,
                 reason=f"发布成功:{result.remote_url or result.remote_id}")
    with _lock:
        _last_publish_at[row["account_id"]] = now
    return {"ok": True, "state": result.state, "remote_url": result.remote_url,
            "remote_id": result.remote_id, "message": result.message}


def retry(pub_id: str) -> dict[str, Any]:
    """手动重试一条失败的任务。"""
    row = db.get_publication(pub_id)
    if not row:
        raise ValueError("任务不存在")
    db.update_publication(pub_id, state=PENDING, error="", attempts=0)
    out = advance(pub_id)
    if out.get("skipped"):
        # 调度线程抢先发上了:它已经在传,别再传一遍(实跑踩过:同一片子发了 4 条)
        cur = db.get_publication(pub_id) or {}
        return {"ok": True, "state": cur.get("state") or PENDING,
                "skipped": "调度线程已经在发这条,没重复发"}
    return out


# --------------------------------------------------------------------------
# 后台执行
# --------------------------------------------------------------------------
def _wait_for_account_slot(account_id: str) -> bool:
    """同账号两次发布之间留 30–90 秒,避免被判机器批量。

    返回 False 表示"这一轮先别发"(下次调度再来),而不是占着 worker 线程干等。
    """
    with _lock:
        last = _last_publish_at.get(account_id)
    if not last:
        return True
    wait = random.uniform(config.PUBLISH_MIN_INTERVAL, config.PUBLISH_MAX_INTERVAL)
    return (time.time() - last) >= wait


def _process(row: dict[str, Any]) -> None:
    """单条任务的完整执行:最多试 MAX_ATTEMPTS 次,中间指数退避。"""
    pub_id = row["id"]
    for attempt_no in range(MAX_ATTEMPTS):
        current = db.get_publication(pub_id)
        if not current or current["state"] in (PUBLISHED, SUBMITTED, FAILED):
            return
        result = advance(pub_id)
        if result.get("ok") or not result.get("retryable"):
            return
        if attempt_no < MAX_ATTEMPTS - 1:
            time.sleep(BACKOFF_BASE * (4 ** attempt_no))


def _sweep() -> int:
    """领一批任务丢进线程池。返回处理条数。"""
    if not config.PUBLISH_ENABLED:
        return 0
    rows = db.claim_publications(limit=config.PUBLISH_CONCURRENCY)
    if not rows:
        return 0
    pool = _get_pool()
    count = 0
    for row in rows:
        if not _wait_for_account_slot(row["account_id"]):
            continue
        pool.submit(_process, row)
        count += 1
    return count


_pool: Any = None
_pool_lock = threading.Lock()


def _get_pool():
    global _pool
    with _pool_lock:
        if _pool is None:
            from concurrent.futures import ThreadPoolExecutor

            _pool = ThreadPoolExecutor(max_workers=max(1, config.PUBLISH_CONCURRENCY),
                                       thread_name_prefix="publish")
        return _pool


def start() -> None:
    """启动后台发布线程(守护线程,进程退出即结束)。"""
    global _thread
    with _thread_lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="publish-worker", daemon=True)
        _thread.start()


def stop() -> None:
    _stop.set()


_thread: threading.Thread | None = None
_thread_lock = threading.Lock()
_stop = threading.Event()


def _loop() -> None:
    while not _stop.is_set():
        try:
            _sweep()
        except Exception as exc:  # noqa: BLE001 - 后台线程不能因单次异常而退出
            log.warning("后台线程不能因单次异常而退出: %s", exc)
        _stop.wait(TICK_SECONDS)


# --------------------------------------------------------------------------
# 查询
# --------------------------------------------------------------------------
def publication_view(row: dict[str, Any]) -> dict[str, Any]:
    """给 API 的发布记录视图。"""
    account = accounts_mod.get_account(row["account_id"])
    rule = rule_for(row["platform"])
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "account_id": row["account_id"],
        "account_name": account.name if account else "(已删除)",
        "platform": row["platform"],
        "platform_label": rule.label,
        "aspect": row.get("aspect") or LANDSCAPE,
        "title": row.get("title") or "",
        "description": row.get("description") or "",
        "tags": _tags_of(row),
        "variant": _variant_of(row),
        "state": row["state"],
        "remote_id": row.get("remote_id") or "",
        "remote_url": row.get("remote_url") or "",
        "error": row.get("error") or "",
        "attempts": row.get("attempts") or 0,
        "published_at": row.get("published_at"),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def list_for_project(project_id: str) -> list[dict[str, Any]]:
    return [publication_view(r) for r in db.list_publications(project_id=project_id)]
