"""单栏目聚焦期(TEAM_FOCUS_*):主编 / 快反只出聚焦片型、时长统一、画幅按星期交替;
开头固定;「到底该不该买」栏目的标题写法。"""
from __future__ import annotations

import datetime as dt

import pytest

from app import config
from app.categories import load_profile


@pytest.fixture(scope="module")
def profile():
    return load_profile("auto_long")


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    return db


@pytest.fixture
def focus(monkeypatch):
    monkeypatch.setattr(config, "TEAM_FOCUS_THEME", "buyguide")
    monkeypatch.setattr(config, "TEAM_FOCUS_OPENING", "rundown")
    monkeypatch.setattr(config, "TEAM_FOCUS_DURATION", 120)
    monkeypatch.setattr(config, "TEAM_ASPECT", config.PORTRAIT)
    # 2026-11-23 是周一:周一 / 三 / 五 / 日排横屏
    monkeypatch.setattr(config, "TEAM_LANDSCAPE_WEEKDAYS", (0, 2, 4, 6))
    monkeypatch.setattr(config, "TEAM_LANDSCAPE_UNTIL", "")


def _other_theme(profile) -> str:
    return next(n for n, t in profile.themes.items()
                if not t.multi and not t.requires_angle and n != "buyguide")


def _idea(subject: str, theme: str):
    from app.pipeline.topics import TopicIdea

    return TopicIdea(subject=subject, angle="到底该不该买", theme=theme, hook="", heat=4,
                     evidence=["懂车帝热度榜第 2"])


# ---- 开关 ----

def test_focus_theme_needs_a_known_single_car_theme(profile, monkeypatch):
    from app.team import editor

    assert editor.focus_theme(profile) == "" and editor.focus_duration() is None
    monkeypatch.setattr(config, "TEAM_FOCUS_THEME", "buyguide")
    assert editor.focus_theme(profile) == "buyguide"
    monkeypatch.setattr(config, "TEAM_FOCUS_THEME", "roundup")  # 横评不行
    assert editor.focus_theme(profile) == ""
    monkeypatch.setattr(config, "TEAM_FOCUS_THEME", "没有这个片型")
    assert editor.focus_theme(profile) == ""
    monkeypatch.setattr(config, "TEAM_FOCUS_DURATION", 120)
    assert editor.focus_duration() == 120


# ---- 主编 ----

def test_editor_only_plans_the_focus_theme(fresh_db, profile, focus, monkeypatch):
    from app.pipeline import topics
    from app.team import editor, scout

    monkeypatch.setattr(config, "TEAM_PLAN_DAYS", 2)
    monkeypatch.setattr(config, "TEAM_DAILY_SLOTS", 1)
    monkeypatch.setattr(config, "TEAM_SLOT_TIMES", ("18:30",))
    monkeypatch.setattr(config, "TEAM_WEEK_PLAN", ())
    # 冷知识 / 原理拆解车道开着也不排
    monkeypatch.setattr(config, "TEAM_TIPS_WEEKDAYS", (0, 1, 2, 3, 4, 5, 6))
    monkeypatch.setattr(config, "TEAM_MECHANISM_WEEKDAYS", (0, 1, 2, 3, 4, 5, 6))
    monkeypatch.setattr(scout, "fresh_items", lambda category: [{"title": "x"}])
    monkeypatch.setattr(scout, "rising", lambda category, limit=8: [])
    seen: dict = {}
    other = _other_theme(profile)
    ideas = [_idea("小米YU7", other), _idea("理想i8", "buyguide"), _idea("问界M8", "buyguide")]
    monkeypatch.setattr(topics, "suggest", lambda items, **kw: seen.update(kw) or ideas)

    editor.run("auto_long", llm=object(), now=dt.datetime(2026, 11, 23, 9))

    assert "单栏目聚焦期" in seen["playbook"] and "theme=buyguide" in seen["playbook"]
    items = sorted(fresh_db.list_plan_items("auto_long"), key=lambda i: i["slot_at"])
    assert [i["subject"] for i in items] == ["理想i8", "问界M8"]
    assert all(i["theme"] == "buyguide" and i["duration"] == 120 for i in items)
    by_day = {dt.datetime.fromtimestamp(i["slot_at"]).weekday(): i["aspect"] for i in items}
    assert by_day == {0: config.LANDSCAPE, 1: config.PORTRAIT}


def test_editor_skips_when_no_idea_fits_the_focus(fresh_db, profile, focus, monkeypatch):
    from app.pipeline import topics
    from app.team import Skip, editor, scout

    monkeypatch.setattr(config, "TEAM_PLAN_DAYS", 1)
    monkeypatch.setattr(scout, "fresh_items", lambda category: [{"title": "x"}])
    monkeypatch.setattr(scout, "rising", lambda category, limit=8: [])
    monkeypatch.setattr(topics, "suggest",
                        lambda items, **kw: [_idea("小米YU7", _other_theme(profile))])
    with pytest.raises(Skip, match="聚焦期"):
        editor.run("auto_long", llm=object(), now=dt.datetime(2026, 11, 23, 9))
    assert fresh_db.list_plan_items("auto_long") == []


# ---- 快反 ----

def _rapid_env(monkeypatch, ideas):
    from app.pipeline import topics
    from app.team import rapid, scout

    monkeypatch.setattr(scout, "rising", lambda category, limit=8: [
        {"source": "dongchedi.hot", "car": "小米YU7", "rank": 2, "prev": 9, "delta": 7}])
    monkeypatch.setattr(scout, "fresh_items", lambda category: [
        {"source": "dongchedi.hot", "kind": "model", "title": "小米YU7", "car": "小米YU7"}])
    seen: dict = {}
    monkeypatch.setattr(topics, "suggest", lambda items, **kw: seen.update(kw) or ideas)
    monkeypatch.setattr(rapid, "video_seconds", lambda car: 200.0)
    return seen


def test_rapid_follows_focus_theme_aspect_and_duration(fresh_db, focus, monkeypatch):
    from app.team import rapid

    seen = _rapid_env(monkeypatch, [_idea("小米YU7", "buyguide")])
    rapid.run(llm=object(), now=dt.datetime(2026, 11, 23, 10, 20))  # 周一 → 横屏
    item = fresh_db.list_plan_items(config.TEAM_CATEGORY, limit=10)[0]
    assert item["kind"] == "rapid" and item["theme"] == "buyguide"
    assert item["aspect"] == config.LANDSCAPE and item["duration"] == 120
    assert "单栏目聚焦期" in seen["playbook"]


def test_rapid_drops_ideas_outside_the_focus(fresh_db, profile, focus, monkeypatch):
    from app.team import TeamError, rapid

    _rapid_env(monkeypatch, [_idea("小米YU7", _other_theme(profile))])
    with pytest.raises(TeamError):
        rapid.run(llm=object(), now=dt.datetime(2026, 11, 24, 10, 20))
    assert fresh_db.list_plan_items(config.TEAM_CATEGORY, limit=10) == []


# ---- 开头 ----

def test_focus_opening_is_fixed_only_for_the_focus_theme(profile, focus, monkeypatch):
    from app.pipeline import variety

    buy = profile.theme_spec("buyguide")
    assert "rundown" in variety.allowed_openings(buy)
    assert {variety.pick(buy, f"p_{i}")["opening"] for i in range(12)} == {"rundown"}
    # 显式指定的仍然优先
    assert variety.pick(buy, "p_x", opening="question")["opening"] == "question"
    # 别的片型照常挑
    other = profile.theme_spec(_other_theme(profile))
    if "rundown" not in variety.allowed_openings(other):
        assert {variety.pick(other, f"p_{i}")["opening"] for i in range(12)} != {"rundown"}
    # 片型不允许的开头不硬塞
    monkeypatch.setattr(config, "TEAM_FOCUS_OPENING", "contrast")
    assert "contrast" not in variety.allowed_openings(buy)
    assert len({variety.pick(buy, f"p_{i}")["opening"] for i in range(12)}) > 1


def test_focus_off_keeps_openings_random(profile):
    from app.pipeline import variety

    buy = profile.theme_spec("buyguide")
    assert len({variety.pick(buy, f"p_{i}")["opening"] for i in range(12)}) > 1


# ---- 标题 ----

def test_buyguide_titles_carry_a_buy_question(profile):
    from app.pipeline import packaging

    assert profile.theme_spec("buyguide").title_style == "buy"
    name = "比亚迪秦L"
    assert not packaging.check_title("比亚迪秦L,到底该不该买?", set(), name=name, style="buy")
    assert not packaging.check_title("比亚迪秦L,值不值?", set(), name=name, style="buy")
    bad = packaging.check_title("比亚迪秦L,这车有点东西", set(), name=name, style="buy")
    assert any("该不该买" in p for p in bad)
    # 默认写法不受影响
    assert not packaging.check_title("比亚迪秦L,这车有点东西", set(), name=name)
    for kind in packaging.KINDS:
        got = packaging.fallback_title(kind, name, price="9.98万", name=name, style="buy")
        assert got and not packaging.check_title(got, packaging.figures_in("9.98万"), name=name,
                                                 style="buy"), (kind, got)


def test_buy_prompt_adds_one_rule_to_the_default():
    from app.pipeline import packaging

    system = packaging.system_for("buy")
    assert "柒哥到底该不该买" in system and system.count("标题(titles)") == 1
    assert system.replace(packaging.BUY_TITLE_RULE + "\n", "", 1) == packaging.SYSTEM
