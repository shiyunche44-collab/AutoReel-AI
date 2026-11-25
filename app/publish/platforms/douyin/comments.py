"""评论管理页:读评论、按批过的回复逐条发。"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from ....providers import cooldown
from ...base import PublishError
from .consts import log
from .profile import is_captcha_page

# --------------------------------------------------------------------------
# 评论(运营官):创作者中心「评论管理」页
# --------------------------------------------------------------------------
#: 评论管理页:默认打开最新一条作品;「选择作品」弹窗里点哪条才会请求哪条的评论
CREATOR_COMMENTS = "https://creator.douyin.com/creator-micro/interactive/comment"
#: 页面自己请求的作品列表(带每条作品的评论数)和单条作品的评论列表。
#: 2026-11-24 探针:作品列表仍是 `/aweme/v1/creator/item/list/`(先请求不带斜杠的地址,
#: 301 跳过来),返回 `item_info_list`,一页 20 条,`item_id_plain` 是作品 id
COMMENT_ITEMS_API = "/aweme/v1/creator/item/list/"
COMMENT_ITEMS_APIS = (COMMENT_ITEMS_API, "/web/api/media/aweme/post/", "/creator/item/list")
COMMENT_LIST_API = "/aweme/v1/creator/comment/list/"
#: 2026-11 页面改版后评论列表换了接口(老的不再请求):地址带 aweme_id,返回 `comments`
#: 而不是 `comment_info_list`,字段名也不同 —— 统一由 `normalize_comment` 转成老的那套。
#: 2026-11-24 探针:完整路径是 `/web/api/third_party/aweme/api/comment/read/aweme/v1/web/
#: comment/list/select/`,照样认
COMMENT_LIST_APIS = (COMMENT_LIST_API, "/web/comment/list/select/")
#: 每条作品最多往下翻这么多页评论(一页 10 条)
COMMENT_PAGES = 3
#: 打开页面(先等 5 秒)后再等作品列表接口多久(毫秒)。网慢时页面十几秒后才请求它,
#: 原来只多等 6 秒,11 月里好几次就这么报成了「页面改版了?」
ITEMS_WAIT_MS = 15000
#: 还没等到就点开「选择作品」抽屉兜底,再等这么久(毫秒)
PICKER_WAIT_MS = 8000
#: 评论管理页撞验证码后的冷却登记(`providers/cooldown.py`,连着撞会翻倍),冷却期内不开页面
COOLDOWN_KEY = "douyin.creator_comment"
COOLDOWN_SECONDS = 6 * 3600.0
#: 拿不到作品列表时存一张截图(每次覆盖),下次再出事有现场可看
FAIL_SHOT = "douyin-comments-fail.png"
#: 评论里的表情在接口里是「[赞]」,页面上是图片
_EMOJI_RE = re.compile(r"\[[^\[\]]{1,6}\]")

#: 评论行:同时含作者名、评论文字和「回复」的最小那个块,把它里面的「回复」标出来
_MARK_REPLY_JS = """([author, text]) => {
  document.querySelectorAll('[data-aim-reply]').forEach((e) => e.removeAttribute('data-aim-reply'));
  const hits = [];
  for (const el of document.querySelectorAll('div')) {
    const t = el.innerText || '';
    if (t.includes(author) && (!text || t.includes(text)) && t.includes('回复')) hits.push(el);
  }
  const rows = hits.filter((el) => !hits.some((o) => o !== el && el.contains(o)));
  if (!rows.length) return 0;
  const btn = [...rows[0].querySelectorAll('*')].reverse()
    .find((e) => (e.innerText || '').trim() === '回复');
  if (!btn) return 0;
  btn.setAttribute('data-aim-reply', '1');
  return rows.length;
}"""
#: 回复框旁边那个「发送」(框里有字才可点)
_MARK_SEND_JS = """() => {
  document.querySelectorAll('[data-aim-send]').forEach((e) => e.removeAttribute('data-aim-send'));
  const box = document.querySelector('[data-aim-box]');
  for (let el = box; el; el = el.parentElement) {
    const btn = [...el.querySelectorAll('button')].find((b) => (b.innerText || '').trim() === '发送');
    if (btn) { btn.setAttribute('data-aim-send', '1'); return !btn.disabled; }
  }
  return false;
}"""


def normalize_comment(raw: dict[str, Any], owner: str = "") -> dict[str, Any]:
    """评论接口的一条 → 统一字段(老接口的那套名字)。新老两种返回都认。

    `owner`:作品作者的用户 id(作品列表的 `anchor_user_id`),新接口靠它认出作者自己的评论。"""
    if raw.get("comment_id"):
        return raw
    user = raw.get("user") or {}
    return {"comment_id": str(raw.get("cid") or ""), "text": raw.get("text") or "",
            "create_time": raw.get("create_time"), "digg_count": raw.get("digg_count"),
            "level": raw.get("level") or 1,
            "is_author": bool(owner and str(user.get("uid") or "") == owner)
            or "作者" in str(raw.get("label_text") or ""),
            "user_info": {"screen_name": str(user.get("nickname") or "")}}


def _comments_of(body: dict[str, Any]) -> list[dict[str, Any]]:
    return body.get("comment_info_list") or body.get("comments") or []


def parse_items(body: Any) -> dict[str, dict[str, Any]]:
    """作品列表接口的一页 → {作品 id: 条目}(条目里有 `title`、`comment_count`、
    `anchor_user_id`)。新老几种返回都认,认不出返回空。"""
    if not isinstance(body, dict):
        return {}
    rows = body.get("item_info_list") or body.get("aweme_list") or body.get("items") or []
    out: dict[str, dict[str, Any]] = {}
    for it in rows:
        if not isinstance(it, dict):
            continue
        wid = str(it.get("item_id_plain") or it.get("item_id") or it.get("aweme_id") or "")
        if wid:
            out[wid] = it
    return out


def item_problem(status: int, body: Any) -> str:
    """作品列表接口这次的返回为什么用不了;能用返回空串。

    用来把「页面请求了但被拦 / 返回空」和「页面根本没请求」分开报。"""
    if status >= 400:
        return f"HTTP {status}"
    if not isinstance(body, dict):
        return "返回的不是 JSON(空返回多半是风控)"
    code = body.get("status_code")
    if code not in (None, 0, "0"):
        return f"status_code={code} {body.get('status_msg') or ''}".strip()
    if not parse_items(body):
        return "返回里一条作品都没有"
    return ""


def comment_text_key(text: str) -> str:
    """页面上能看到的评论文字(去掉表情,取前 20 字,够认出是哪条)。"""
    return _EMOJI_RE.sub("", str(text or "")).strip()[:20]


class _CommentPage:
    """开着的评论管理页:截作品列表和评论列表接口,按标题切作品。只读,除非调 `reply`。"""

    def __init__(self, session: Any) -> None:
        self.s = session
        self.items: dict[str, dict[str, Any]] = {}
        #: 作品列表接口来了但用不了的那几次(`item_problem` 的说法),报错时分清「被拦」和「没请求」
        self.item_misses: list[str] = []
        #: 收到的评论列表:每个 body 多带一个 `_work`(地址里的 aweme_id,老接口没有 = 空)
        self.lists: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []
        session.page.on("response", self._on_response)

    def _on_response(self, resp: Any) -> None:
        url = resp.url
        is_items = any(api in url for api in COMMENT_ITEMS_APIS)
        is_list = any(api in url for api in COMMENT_LIST_APIS)
        if not is_items and not is_list \
                and not (resp.request.method == "POST" and "comment" in url):
            return
        status = int(getattr(resp, "status", 200) or 200)
        if is_items and 300 <= status < 400:
            return  # 不带斜杠的地址先 301 一次,跳过去的那个才有数据
        try:
            body = resp.json()
        except Exception:  # noqa: BLE001
            body = None
        if is_items:
            problem = item_problem(status, body)
            if problem:
                self.item_misses.append(problem)
            self.items.update(parse_items(body))
        elif not isinstance(body, dict):
            return
        elif is_list:
            work = (parse_qs(urlparse(url).query).get("aweme_id") or [""])[0]
            self.lists.append({**body, "_work": work})
        else:
            self.posts.append(body)

    def _wait_items(self, ms: int) -> bool:
        for _ in range(max(1, ms // 500)):
            if self.items:
                return True
            self.s.page.wait_for_timeout(500)
        return bool(self.items)

    def _peek_picker(self) -> None:
        """兜底:点开「选择作品」抽屉等作品列表(只读,看完按 Esc 关掉)。抽屉显示的就是
        这份列表,页面打开时没拉成的话,点开时会再请求一次。"""
        page = self.s.page
        try:
            btn = page.get_by_text("选择作品", exact=True)
            if not btn.count():
                return
            btn.first.click()
            self._wait_items(PICKER_WAIT_MS)
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
        except Exception as exc:  # noqa: BLE001 - 兜底没成就按没拿到报
            log.info("评论管理页点「选择作品」兜底没成:%s", exc)

    def _snapshot(self) -> str:
        """存一张当前页面的截图(覆盖上一张),返回路径;存不了返回空串。"""
        from ....logging_setup import log_dir

        path = log_dir() / FAIL_SHOT
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.s.page.screenshot(path=str(path))
        except Exception:  # noqa: BLE001 - 截图只是现场,存不了不影响报错
            return ""
        return str(path)

    def open(self) -> None:
        try:
            cooldown.check(COOLDOWN_KEY)
        except cooldown.Cooling as exc:
            raise PublishError(str(exc), retryable=False) from exc
        self.s.goto(CREATOR_COMMENTS, wait_ms=5000)
        if "扫码登录" in self.s.page_text():
            raise PublishError("抖音登录已失效:去分发台点「登录」扫码一次",
                               retryable=False, credential=True)
        if not self._wait_items(ITEMS_WAIT_MS):
            self._peek_picker()
        if self.items:
            cooldown.clear(COOLDOWN_KEY)
            return
        text = self.s.page_text()
        if "扫码登录" in text:
            raise PublishError("抖音登录已失效:去分发台点「登录」扫码一次",
                               retryable=False, credential=True)
        if is_captcha_page(self.s.page.title(), text):
            cooldown.trip(COOLDOWN_KEY, COOLDOWN_SECONDS, "评论管理页弹出验证码")
            raise PublishError("评论管理页弹出验证码(反爬),不自动绕过;已登记冷却,"
                               "过几个小时再拉,急的话在有界面的浏览器里手动过一次验证",
                               retryable=False)
        shot = self._snapshot()
        where = f";截图在 {shot}" if shot else ""
        if self.item_misses:
            raise PublishError(f"评论管理页请求了作品列表接口,但返回用不了"
                               f"({self.item_misses[-1]}),多半是被风控,过会儿再拉{where}",
                               retryable=False)
        path = urlparse(str(self.s.page.url or "")).path
        secs = (5000 + ITEMS_WAIT_MS + PICKER_WAIT_MS) // 1000
        raise PublishError(f"评论管理页没请求作品列表接口(等了约 {secs} 秒,停在 {path or '?'};"
                           f"网慢没加载完,或页面改版了){where}", retryable=False)

    def select(self, work_id: str) -> list[dict[str, Any]]:
        """切到这条作品,返回它评论列表接口的第一页(没请求到返回空)。"""
        page = self.s.page
        title = str((self.items.get(work_id) or {}).get("title") or "").strip()
        if not title:
            return []
        got = len(self.lists)
        page.get_by_text("选择作品", exact=True).first.click()
        page.wait_for_timeout(2500)
        target = page.get_by_text(title[:12], exact=False)
        if not target.count():
            page.keyboard.press("Escape")
            return []
        target.last.click()
        for _ in range(16):
            if len(self.lists) > got:
                break
            page.wait_for_timeout(500)
        fresh = [b for b in self.lists[got:] if b.get("_work") in ("", work_id)]
        # 页面一打开就默认停在最新那条作品上,再点它不会重新请求:用打开时收到的那份
        return fresh or [b for b in self.lists[:got] if b.get("_work") == work_id]

    def comments(self, work_id: str) -> list[dict[str, Any]]:
        bodies = self.select(work_id)
        for _ in range(COMMENT_PAGES - 1):
            if not bodies or not bodies[-1].get("has_more"):
                break
            got = len(self.lists)
            self.s.page.mouse.wheel(0, 4000)
            self.s.page.wait_for_timeout(2500)
            if len(self.lists) == got:
                break
            bodies += [b for b in self.lists[got:] if b.get("_work") in ("", work_id)]
        owner = str((self.items.get(work_id) or {}).get("anchor_user_id") or "")
        out: dict[str, dict[str, Any]] = {}
        for body in bodies:
            for raw in _comments_of(body):
                c = normalize_comment(raw, owner)
                if c.get("comment_id"):
                    out[str(c["comment_id"])] = c
        return list(out.values())

    def reply(self, author: str, text: str, reply: str) -> None:
        """在当前作品下找到这条评论,点「回复」、填字、点「发送」,等平台回执。"""
        page = self.s.page
        key = comment_text_key(text)
        found = 0
        for _ in range(COMMENT_PAGES):
            found = page.evaluate(_MARK_REPLY_JS, [author, key])
            if found:
                break
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(2000)
        if not found:
            raise PublishError("评论列表里没找到这条评论(可能被删了)", retryable=False)
        if found > 1 and not key:
            raise PublishError("同一个人有好几条只有表情的评论,分不清回哪条,去抖音手动回",
                               retryable=False)
        page.locator("[data-aim-reply]").first.click()
        page.wait_for_timeout(1200)
        box = page.locator('[contenteditable="true"][placeholder^="回复"]')
        if not box.count():
            raise PublishError("点了「回复」没出现回复框(页面改版了?)", retryable=False)
        box = box.last
        box.evaluate("(e) => e.setAttribute('data-aim-box', '1')")
        box.click()
        page.keyboard.type(reply, delay=40)
        ready = False
        for _ in range(10):
            ready = page.evaluate(_MARK_SEND_JS)
            if ready:
                break
            page.wait_for_timeout(300)
        if not ready:
            raise PublishError("回复框填了字,「发送」还是灰的", retryable=False)
        got = len(self.posts)
        page.locator("[data-aim-send]").first.click()
        for _ in range(16):
            if len(self.posts) > got:
                break
            page.wait_for_timeout(500)
        answers = [b for b in self.posts[got:] if "status_code" in b]
        if answers:
            code = answers[-1].get("status_code")
            if code not in (0, "0"):
                raise PublishError(f"抖音没收这条回复:{answers[-1].get('status_msg') or code}",
                                   retryable=False)
            return
        if reply[:10] not in self.s.page_text():
            raise PublishError("点了发送,没等到平台回执,页面上也没看到这条回复;去抖音核对一下"
                               "再决定要不要重发", retryable=False)


def fetch_creator_comments(known: dict[str, int]) -> dict[str, Any]:
    """无头打开评论管理页,只读。`known` 是 {作品 id: 上次看到的评论数}。

    作品列表接口带每条作品的评论数,只切到评论数比上次多的那几条去拉评论(作品不在
    `known` 里的不看 —— 只管团队发的)。返回 {"counts": {作品 id: 评论数},
    "comments": {作品 id: [评论条目,字段见 `normalize_comment`]}}。
    切过去却一条都没拿到的作品也在 `comments` 里(空列表),调用方据此判断「没拉到」。
    登录失效抛 `PublishError(credential=True)`。"""
    from ... import browser

    try:
        with browser.BrowserSession("douyin", headless=True, lock_timeout=60) as session:
            cp = _CommentPage(session)
            cp.open()
            counts = {wid: int(it.get("comment_count") or 0) for wid, it in cp.items.items()}
            got: dict[str, list[dict[str, Any]]] = {}
            for wid, seen in known.items():
                if counts.get(wid, 0) > seen:
                    got[wid] = cp.comments(wid)
    except browser.BrowserUnavailable as exc:
        raise PublishError(str(exc), retryable=False) from exc
    return {"counts": {w: counts[w] for w in known if w in counts}, "comments": got}


def send_comment_replies(jobs: list[dict[str, Any]], on_done: Any) -> None:
    """按你批过的回复逐条发。`jobs` 每条:{id, work_id, author, text, reply}。

    每发完一条调 `on_done(job, error_or_None)`;遇到第一条失败就停(不连着试,免得触发风控)。
    条与条之间停几秒,像人在回。"""
    from ... import browser

    try:
        with browser.BrowserSession("douyin", headless=True, lock_timeout=60) as session:
            cp = _CommentPage(session)
            cp.open()
            current = None
            for i, job in enumerate(jobs):
                try:
                    if job["work_id"] != current:
                        if job["work_id"] not in cp.items or not cp.select(job["work_id"]):
                            raise PublishError("评论管理页里切不到这条作品", retryable=False)
                        current = job["work_id"]
                    cp.reply(job["author"], job["text"], job["reply"])
                except PublishError as exc:
                    on_done(job, exc.message)
                    return
                on_done(job, None)
                if i + 1 < len(jobs):
                    session.page.wait_for_timeout(4000 + 1000 * (i % 3))
    except browser.BrowserUnavailable as exc:
        raise PublishError(str(exc), retryable=False) from exc
