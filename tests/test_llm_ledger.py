"""模型调用账本(`app/llm/ledger.py`):每次调用记一行,带调用方、项目 / 角色、token、耗时。"""
from __future__ import annotations

import sys
import time

import httpx
import pytest

from app import db
from app.llm import ledger
from app.llm.base import LLMError


class _Provider:
    """最小的文字通道:按队列回放 (内容 | 异常, usage, finish),在出口记账(同真实通道的写法)。"""

    name = "fake"
    model = "m-1"

    def __init__(self, replies):
        self.replies = replies

    def chat(self, system, user):
        # 真实通道在 app.llm / app.providers 里,ledger.caller() 会跳过它们;这个假通道在测试模块,
        # 所以直接把调用方帧报上去(caller 的跳帧另由看图那条测试覆盖)
        frame = sys._getframe(1)
        purpose = f"{frame.f_globals['__name__']}.{frame.f_code.co_name}"
        started = time.monotonic()
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            ledger.record(kind="text", provider=self.name, model=self.model, started=started,
                          ok=False, system=system, prompt_chars=len(system) + len(user),
                          error=str(reply), purpose=purpose)
            raise LLMError(str(reply))
        content, usage, finish = reply
        ok = finish != "length"
        ledger.record(kind="text", provider=self.name, model=self.model, started=started, ok=ok,
                      usage=usage, system=system, prompt_chars=len(system) + len(user),
                      finish_reason=finish, error="" if ok else "输出被截断", purpose=purpose)
        if not ok:
            raise LLMError("截断")
        return content


@pytest.fixture
def client():
    db.init_db()
    return _Provider([])


def _ok(content="{}", finish="stop", **usage):
    return (content, usage, finish)


def write_script_for_test(p):
    """模拟业务代码里的调用方:账本的 purpose 应当认出这一帧。"""
    return p.chat("系统提示词", "用户输入")


def test_success_is_recorded_with_caller_tags_and_tokens(client):
    client.replies = [_ok(prompt_tokens=120, completion_tokens=30,
                          completion_tokens_details={"reasoning_tokens": 10})]
    with ledger.tag(project_id="p_1"), ledger.tag(role="editor"):
        write_script_for_test(client)
    [row] = db.recent_llm_calls()
    assert row["ok"] == 1 and row["kind"] == "text" and row["model"] == "m-1"
    assert row["purpose"].endswith("test_llm_ledger.write_script_for_test")
    assert (row["project_id"], row["role"]) == ("p_1", "editor")
    assert (row["prompt_tokens"], row["completion_tokens"], row["reasoning_tokens"]) == (120, 30, 10)
    assert row["system_hash"] == ledger.fingerprint("系统提示词") and row["finish_reason"] == "stop"
    assert row["prompt_chars"] == len("系统提示词") + len("用户输入")


def test_tags_do_not_leak_out_of_the_block(client):
    client.replies = [_ok()]
    with ledger.tag(project_id="p_1"):
        pass
    client.chat("s", "u")
    assert db.recent_llm_calls()[0]["project_id"] == ""


def test_failures_are_recorded(client):
    client.replies = [RuntimeError("HTTP 500: boom"), RuntimeError("网络错误: 断了"),
                      _ok("半截", finish="length", completion_tokens=4096)]
    for _ in range(3):
        with pytest.raises(LLMError):
            client.chat("s", "u")
    rows = db.recent_llm_calls()
    assert [r["ok"] for r in rows] == [0, 0, 0]
    assert rows[0]["finish_reason"] == "length" and rows[0]["completion_tokens"] == 4096
    assert "网络错误" in rows[1]["error"] and "HTTP 500" in rows[2]["error"]
    assert db.recent_llm_calls(errors_only=True) == rows


def test_ledger_failure_never_breaks_the_call(client, monkeypatch):
    def boom(row):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(db, "add_llm_call", boom)
    client.replies = [_ok('{"a": 1}')]
    assert client.chat("s", "u") == '{"a": 1}'


def test_usage_summary_endpoint(client):
    from fastapi.testclient import TestClient

    from app.main import app

    client.replies = [_ok(prompt_tokens=10, completion_tokens=5)] * 3
    with ledger.tag(project_id="p_1"):
        for _ in range(3):
            client.chat("s", "u")
    c = TestClient(app)
    rows = c.get("/api/llm/usage", params={"by": "project_id"}).json()["rows"]
    assert rows == [dict(rows[0], key="p_1", calls=3, errors=0, prompt_tokens=30,
                         completion_tokens=15)]
    assert c.get("/api/llm/usage", params={"by": "乱写"}).status_code == 400
    assert len(c.get("/api/llm/calls", params={"project_id": "p_1"}).json()) == 3


def test_vision_calls_are_recorded(monkeypatch):
    from app import config
    from app.providers import direct

    db.init_db()
    monkeypatch.setattr(config, "ARK_API_KEY", "k")
    monkeypatch.setattr(direct.httpx, "post", lambda *a, **k: httpx.Response(
        200, json={"choices": [{"message": {"content": "一台白车"}}],
                   "usage": {"prompt_tokens": 900, "completion_tokens": 12}},
        request=httpx.Request("POST", "http://x")))
    assert direct._ark_vlm("data:image/png;base64,xx", "看看这是什么车", timeout=5) == "一台白车"
    [row] = db.recent_llm_calls()
    assert row["kind"] == "vision" and row["ok"] == 1 and row["prompt_tokens"] == 900
    assert "test_llm_ledger.test_vision_calls_are_recorded" in row["purpose"]


def test_prune_keeps_recent_calls(client):
    client.replies = [_ok()]
    client.chat("s", "u")
    with db.connect() as conn:
        conn.execute("INSERT INTO llm_calls (at, kind, provider, model, latency_ms, ok)"
                     " VALUES (1.0, 'text', 'x', 'm', 1, 1)")
    assert db.prune_llm_calls(90) == 1
    assert len(db.recent_llm_calls()) == 1
