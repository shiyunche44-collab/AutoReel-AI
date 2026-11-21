"""`python -m app.cli team ...`:团队写操作的命令行入口(Web 团队页只读)。"""
from __future__ import annotations

import json
import time

import pytest


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    from app import config, db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    return db


def _cli(capsys, *argv):
    from app.cli.main import main

    capsys.readouterr()
    code = main(list(argv))
    out = capsys.readouterr().out
    try:
        return code, json.loads(out)
    except json.JSONDecodeError:
        return code, out


def _item(db, **kw):
    from app.categories import load_profile

    profile = load_profile("auto_long")
    row = {"id": "pl_1", "category": "auto_long", "slot_at": time.time() + 3600, "subject": "小米YU7",
           "angle": "月销 3 万背后", "theme": profile.default_theme, "aspect": "16:9",
           "duration": profile.theme_durations(profile.theme_spec(profile.default_theme), "16:9")[0],
           **kw}
    db.create_plan_item(row)
    return row


def test_plan_approve_reject_patch(fresh_db, capsys, monkeypatch):
    from app import team

    monkeypatch.setattr(team, "run_role", lambda *a, **k: {"status": "idle", "summary": ""})
    _item(fresh_db)
    _item(fresh_db, id="pl_2")
    code, out = _cli(capsys, "team", "plan", "patch", "pl_1", "angle=换个角度")
    assert code == 0 and out["angle"] == "换个角度"
    assert _cli(capsys, "team", "plan", "patch", "pl_1", "乱写")[0] == 2
    code, out = _cli(capsys, "team", "plan", "approve", "pl_1")
    assert code == 0 and out["status"] == "approved"
    code, out = _cli(capsys, "team", "plan", "reject", "pl_2", "--note", "角度没意思")
    assert code == 0 and out["status"] == "rejected"
    assert _cli(capsys, "team", "plan", "approve", "nope")[0] == 2
    code, rows = _cli(capsys, "team", "plan", "list", "--status", "approved")
    assert [r["id"] for r in rows] == ["pl_1"]


def test_publish_needs_an_account(fresh_db, capsys):
    _item(fresh_db, status="review")
    code, out = _cli(capsys, "team", "plan", "publish", "pl_1")
    assert code == 2 and "--account" in out["error"]
    assert _cli(capsys, "team", "plan", "publish", "pl_1", "--account", "acc_1",
                "--at", "明天")[0] == 2


def test_thinking_role_hands_off_to_claude_and_reruns(fresh_db, capsys, monkeypatch):
    """总管要写简报:第一次停下等回答(退出码 3,请求在团队目录),回答后重跑用上回答。"""
    from app import config
    from app.llm import handoff

    monkeypatch.setattr(config, "TEAM_CHIEF_LLM", True)
    _item(fresh_db)
    code, out = _cli(capsys, "team", "run", "chief")
    assert code == 3
    rid = out["needs_claude"]["id"]
    assert out["needs_claude"]["show"] == f"python -m app.cli ask show team {rid}"
    assert handoff.get_request(handoff.TEAM_SCOPE, rid)
    assert (config.DATA_DIR / "_claude" / "team" / f"{rid}.request.json").is_file()
    [run] = fresh_db.list_team_runs("chief")
    assert run["status"] == "waiting" and rid in run["summary"]

    answer = config.DATA_DIR / "a.json"
    answer.write_text(json.dumps({"summary": "1 条选题等你批。"}, ensure_ascii=False), encoding="utf-8")
    code, out = _cli(capsys, "ask", "answer", "team", rid, str(answer))
    assert code == 0 and out["next"] == "python -m app.cli team run chief"

    code, out = _cli(capsys, "team", "run", "chief")
    assert code == 0 and out["status"] == "ok"
    code, out = _cli(capsys, "team", "status")
    assert out["brief"]["text"] == "1 条选题等你批。"
    assert out["pending_asks"] == []


def test_unknown_role_is_rejected(fresh_db, capsys):
    code, out = _cli(capsys, "team", "run", "nobody")
    assert code == 2 and "没有这个角色" in out["error"]


def test_comments_and_prefs_and_terms(fresh_db, capsys, tmp_path):
    from app.team import engagement

    code, out = _cli(capsys, "team", "comments", "auto-thanks", "on")
    assert code == 0 and fresh_db.get_team_setting(engagement.AUTO_THANKS_KEY, False) is True
    assert _cli(capsys, "team", "comments", "auto-thanks", "maybe")[0] == 2

    code, out = _cli(capsys, "team", "prefs", "add", "标题别用问号结尾")
    assert code == 0 and [p["text"] for p in out["items"]] == ["标题别用问号结尾"]
    pid = out["items"][0]["id"]
    code, out = _cli(capsys, "team", "prefs", "update", pid, "--status", "off")
    assert code == 0 and out["items"][0]["status"] == "off"
    assert _cli(capsys, "team", "prefs", "explode")[0] == 2

    f = tmp_path / "terms.json"
    f.write_text(json.dumps([{"term": "小米YU7续航", "views": 1200}], ensure_ascii=False),
                 encoding="utf-8")
    code, out = _cli(capsys, "team", "terms", str(f))
    assert code == 0 and out["taken"] == 1
    f.write_text(json.dumps({"terms": [{"term": "元UP落地价", "views": 80}]}, ensure_ascii=False),
                 encoding="utf-8")
    code, out = _cli(capsys, "team", "terms", str(f))
    assert code == 0 and out["taken"] == 1
    assert _cli(capsys, "team", "report") == (0, None)


def test_playbook_prints_text(fresh_db, capsys):
    code, out = _cli(capsys, "team", "playbook")
    assert code == 0 and out.startswith("# 打法手册")
