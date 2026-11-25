"""抖音评论管理页:截作品列表 / 评论列表接口(运营官用),拿不到时怎么报。

接口形状来自 2026-11-24 对评论管理页的只读探针(运营官从 11 月起时不时报「评论管理页没请求
作品列表接口」)。下面的返回都已脱敏:作品 id、用户 id、昵称、标题、评论原文全是编的,
只保留了字段名和结构。
"""
from __future__ import annotations

import time
import types
from pathlib import Path
from typing import Any

import pytest

from app.providers import cooldown
from app.publish import browser
from app.publish.base import PublishError
from app.publish.platforms.douyin import comments

OWNER = "100000000000001"
W_NEW, W_OLD, W_QUIET = "7700000000000000003", "7700000000000000002", "7700000000000000001"
ITEMS_URL = ("https://creator.douyin.com/aweme/v1/creator/item/list/?cursor=&aid=2906"
             "&msToken=x&a_bogus=y")
LIST_URL = ("https://creator.douyin.com/web/api/third_party/aweme/api/comment/read/aweme/v1/web/"
            "comment/list/select/?aweme_id={wid}&cursor=0&count=10&comment_select_options=0"
            "&sort_options=0&channel_id=618&app_id=2906&aid=2906&device_platform=webapp")


def _item(wid: str, title: str, count: int) -> dict[str, Any]:
    return {"anchor_user_id": OWNER, "comment_count": count,
            "cover_image_url": "https://example.invalid/cover.jpeg",
            "create_time": "发布于2026年11月23日 16:40",
            "creator_item_setting": {"charge_comment_audit": False}, "duration": 217622,
            "item_id": "@ENCRYPTED" + wid, "item_id_plain": wid,
            "item_link": f"https://www.iesdouyin.com/share/video/{wid}/", "media_type": 4,
            "title": title}


#: 作品列表接口(`/aweme/v1/creator/item/list/`)的一页
ITEMS_BODY: dict[str, Any] = {
    "cursor": "1793365710000", "extra": {"now": 1795513257000}, "has_more": True,
    "status_code": 0, "status_msg": "", "total_count": 3,
    "item_info_list": [_item(W_NEW, "某车A,发动机为什么一直背着它 *数据来源:公开信息", 2),
                       _item(W_OLD, "某车B到底该不该买?先看这三点 *数据来源:公开信息", 3),
                       _item(W_QUIET, "某车C,预算有限怎么选 *数据来源:公开信息", 2)],
}


def _comment(cid: str, wid: str, text: str, uid: str, nickname: str, *,
             label: str = "", digg: int = 0) -> dict[str, Any]:
    return {"cid": cid, "text": text, "aweme_id": wid, "create_time": 1795425102,
            "digg_count": digg, "status": 1, "reply_id": "0", "user_digged": 0,
            "reply_comment": None, "text_extra": [], "label_text": label,
            "label_type": 1 if label else 0, "reply_comment_total": 0,
            "reply_to_reply_id": "0", "is_author_digged": False, "stick_position": 0,
            "label_list": None, "is_hot": False, "ip_label": "某地", "item_comment_total": 2,
            "level": 1, "content_type": 1, "is_folded": False,
            "user": {"uid": uid, "short_id": "1000000000", "nickname": nickname,
                     "unique_id": "fake_id", "region": "CN"}}


def _list_body(wid: str, rows: list[dict[str, Any]], has_more: int = 0) -> dict[str, Any]:
    return {"status_code": 0, "comments": rows, "cursor": 10, "has_more": has_more,
            "total": len(rows), "extra": {"fatal_item_ids": [], "now": 1795513258000},
            "log_pb": {"impr_id": "fake"}}


#: 评论列表接口:新作品(页面默认停在它上面,打开就请求)= 作者自己一条 + 观众一条
NEW_COMMENTS = _list_body(W_NEW, [
    _comment("7800000000000000001", W_NEW, "下期按高赞问题接着拆", OWNER, "作者号", label="作者"),
    _comment("7800000000000000002", W_NEW, "落地多少钱[赞]", "200000000000002", "观众甲", digg=3),
])
OLD_COMMENTS = _list_body(W_OLD, [
    _comment("7800000000000000003", W_OLD, "续航实测多少?", "200000000000003", "观众乙"),
])


# --------------------------------------------------------------------------
# 假页面:只模拟 `_CommentPage` 用到的那几样
# --------------------------------------------------------------------------
class _Resp:
    def __init__(self, url: str, body: Any, status: int = 200, method: str = "GET") -> None:
        self.url, self._body, self.status = url, body, status
        self.request = types.SimpleNamespace(method=method)

    def json(self) -> Any:
        if self._body is None:
            raise ValueError("empty body")
        return self._body


class _Loc:
    def __init__(self, page: _Page, text: str) -> None:
        self.page, self.text = page, text

    def count(self) -> int:
        if self.text == "选择作品":
            return int(self.page.has_picker)
        return int(any(it["title"].startswith(self.text) for it in ITEMS_BODY["item_info_list"]))

    @property
    def first(self) -> _Loc:
        return self

    @property
    def last(self) -> _Loc:
        return self

    def click(self) -> None:
        self.page.clicks.append(self.text)
        for resp in self.page.on_click.get(self.text, []):
            self.page.emit(resp)


class _Page:
    def __init__(self, *, on_goto: list[_Resp], on_click: dict[str, list[_Resp]] | None = None,
                 title: str = "抖音创作者中心", text: str = "评论管理 选择作品",
                 has_picker: bool = True) -> None:
        self.on_goto, self.on_click = on_goto, on_click or {}
        self._title, self.text, self.has_picker = title, text, has_picker
        self.handlers: list[Any] = []
        self.url = ""
        self.clicks: list[str] = []
        self.keys: list[str] = []
        self.waited = 0
        self.gotos = 0
        self.keyboard = types.SimpleNamespace(press=self.keys.append)
        self.mouse = types.SimpleNamespace(wheel=lambda *_: None)

    def on(self, event: str, fn: Any) -> None:
        assert event == "response"
        self.handlers.append(fn)

    def emit(self, resp: _Resp) -> None:
        for fn in self.handlers:
            fn(resp)

    def wait_for_timeout(self, ms: int) -> None:
        self.waited += ms

    def get_by_text(self, text: str, exact: bool = False) -> _Loc:
        return _Loc(self, text)

    def title(self) -> str:
        return self._title

    def screenshot(self, path: str) -> None:
        Path(path).write_bytes(b"\x89PNG fake")


class _Session:
    def __init__(self, page: _Page) -> None:
        self.page = page

    def goto(self, url: str, *, wait_ms: int = 0) -> None:
        self.page.gotos += 1
        self.page.url = url
        for resp in self.page.on_goto:
            self.page.emit(resp)

    def page_text(self) -> str:
        return self.page.text


def _opened(page: _Page) -> comments._CommentPage:
    cp = comments._CommentPage(_Session(page))
    cp.open()
    return cp


# --------------------------------------------------------------------------
# 解析:探针抓到的形状
# --------------------------------------------------------------------------
def test_parse_items_probe_shape_and_old_shapes():
    got = comments.parse_items(ITEMS_BODY)
    assert list(got) == [W_NEW, W_OLD, W_QUIET]
    assert got[W_OLD]["comment_count"] == 3 and got[W_OLD]["anchor_user_id"] == OWNER
    assert list(comments.parse_items({"aweme_list": [{"aweme_id": "9"}]})) == ["9"]
    assert list(comments.parse_items({"items": [{"item_id": "8"}, "junk"]})) == ["8"]
    assert comments.parse_items(None) == {} and comments.parse_items({"x": 1}) == {}


def test_item_problem_tells_blocked_from_fine():
    assert comments.item_problem(200, ITEMS_BODY) == ""
    assert comments.item_problem(403, ITEMS_BODY) == "HTTP 403"
    assert "JSON" in comments.item_problem(200, None)
    assert comments.item_problem(200, {"status_code": 8, "status_msg": "请求太频繁"}) \
        == "status_code=8 请求太频繁"
    assert comments.item_problem(200, {"status_code": 0, "item_info_list": []}) \
        == "返回里一条作品都没有"


def test_probe_urls_match_the_capture_rules():
    assert any(api in ITEMS_URL for api in comments.COMMENT_ITEMS_APIS)
    assert any(api in LIST_URL.format(wid=W_NEW) for api in comments.COMMENT_LIST_APIS)


def test_page_captures_items_and_comments_and_marks_author():
    page = _Page(on_goto=[
        _Resp(ITEMS_URL.replace("/list/?", "/list?"), None, status=301),  # 先 301 一次
        _Resp(ITEMS_URL, ITEMS_BODY),
        _Resp(LIST_URL.format(wid=W_NEW), NEW_COMMENTS),
        _Resp("https://creator.douyin.com/aweme/v1/creator/comment/info?aid=2906",
              {"status_code": 0}),  # 同页别的 GET,不该混进来
    ])
    cp = _opened(page)
    assert set(cp.items) == {W_NEW, W_OLD, W_QUIET} and cp.item_misses == []
    assert [b["_work"] for b in cp.lists] == [W_NEW] and cp.posts == []
    assert page.clicks == []  # 打开就拿到了,不用点「选择作品」兜底
    got = {c["comment_id"]: c for c in cp.comments(W_NEW)}
    mine, theirs = got["7800000000000000001"], got["7800000000000000002"]
    assert mine["is_author"] is True and theirs["is_author"] is False
    assert theirs["user_info"]["screen_name"] == "观众甲" and theirs["digg_count"] == 3


# --------------------------------------------------------------------------
# 拿不到作品列表:兜底 + 报清楚原因
# --------------------------------------------------------------------------
def test_open_falls_back_to_picker_when_page_was_slow():
    page = _Page(on_goto=[], on_click={"选择作品": [_Resp(ITEMS_URL, ITEMS_BODY)]})
    cp = _opened(page)
    assert set(cp.items) == {W_NEW, W_OLD, W_QUIET}
    assert page.clicks == ["选择作品"] and page.keys == ["Escape"]  # 看完关掉抽屉
    assert page.waited >= comments.ITEMS_WAIT_MS  # 先老实等够,再点抽屉


def test_open_says_blocked_when_api_came_back_empty():
    page = _Page(on_goto=[_Resp(ITEMS_URL, None)])
    with pytest.raises(PublishError) as exc:
        _opened(page)
    msg = exc.value.message
    assert "请求了作品列表接口" in msg and "JSON" in msg and not exc.value.credential


def test_open_says_not_requested_and_keeps_a_screenshot():
    from app.logging_setup import log_dir

    page = _Page(on_goto=[], has_picker=False)
    with pytest.raises(PublishError) as exc:
        _opened(page)
    msg = exc.value.message
    assert msg.startswith("评论管理页没请求作品列表接口")
    assert "停在 /creator-micro/interactive/comment" in msg  # 页面停在哪,改版时一眼看出
    shot = log_dir() / comments.FAIL_SHOT
    assert shot.is_file() and str(shot) in msg


def test_open_login_expired_is_credential_error():
    page = _Page(on_goto=[], text="扫码登录")
    with pytest.raises(PublishError) as exc:
        _opened(page)
    assert exc.value.credential


def test_captcha_trips_cooldown_and_next_open_stays_away():
    page = _Page(on_goto=[], title="验证码中间页", text="请完成下列验证 拖动滑块", has_picker=False)
    with pytest.raises(PublishError) as exc:
        _opened(page)
    assert "验证码" in exc.value.message
    assert cooldown.remaining(comments.COOLDOWN_KEY) > 0
    again = _Page(on_goto=[_Resp(ITEMS_URL, ITEMS_BODY)])
    with pytest.raises(PublishError) as exc:
        _opened(again)
    assert "冷却中" in exc.value.message and again.gotos == 0  # 冷却期内不开页面


def test_success_clears_expired_cooldown():
    from app import db

    db.init_db()
    with db.connect() as conn:  # 上次撞验证码的登记,已经过了冷却期
        conn.execute("INSERT INTO cooldowns (key, until, reason, tripped_at, trips)"
                     " VALUES (?,?,?,?,?)",
                     (comments.COOLDOWN_KEY, time.time() - 60, "旧的", time.time() - 7200, 2))
    _opened(_Page(on_goto=[_Resp(ITEMS_URL, ITEMS_BODY)]))
    assert cooldown._row(comments.COOLDOWN_KEY) is None  # 成功一次就清掉,下次被拦从头计时


# --------------------------------------------------------------------------
# fetch_creator_comments 整条:只切评论数变多的作品
# --------------------------------------------------------------------------
def test_fetch_creator_comments_end_to_end(monkeypatch):
    old_title = ITEMS_BODY["item_info_list"][1]["title"]
    page = _Page(on_goto=[_Resp(ITEMS_URL, ITEMS_BODY),
                          _Resp(LIST_URL.format(wid=W_NEW), NEW_COMMENTS)],
                 on_click={old_title[:12]: [_Resp(LIST_URL.format(wid=W_OLD), OLD_COMMENTS)]})

    class FakeSession(_Session):
        def __init__(self, key: str, **_: Any) -> None:
            assert key == "douyin"
            super().__init__(page)

        def __enter__(self) -> FakeSession:
            return self

        def __exit__(self, *_: Any) -> None:
            return None

    monkeypatch.setattr(browser, "BrowserSession", FakeSession)
    got = comments.fetch_creator_comments({W_NEW: 0, W_OLD: 1, W_QUIET: 2, "gone": 0})
    assert got["counts"] == {W_NEW: 2, W_OLD: 3, W_QUIET: 2}  # 不在列表里的不报
    assert set(got["comments"]) == {W_NEW, W_OLD}  # W_QUIET 评论数没变,不切过去
    assert {c["comment_id"] for c in got["comments"][W_NEW]} == {
        "7800000000000000001", "7800000000000000002"}
    assert [c["text"] for c in got["comments"][W_OLD]] == ["续航实测多少?"]
    assert page.clicks.count("选择作品") == 2  # 新作品、老作品各切一次;打开时没兜底
