"""用车冷知识片型(tips):片型配置、种子排题、包装、结尾、抖音简介、涨粉目标。"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from app import config
from app.categories import load_profile


@pytest.fixture(scope="module")
def profile():
    return load_profile("auto_long")


def test_theme_is_short_portrait_with_its_own_series(profile):
    theme = profile.theme_spec("tips")
    assert theme.requires_angle and theme.title_style == "tips"
    assert profile.theme_durations(theme, config.PORTRAIT) == (30, 45, 60)
    assert theme.cover_tone == "teardown" and "用车常识" in theme.tags
    assert profile.vocab.series["tips"] == "柒哥用车冷知识"
    # 加了 30 秒的短片型,不该把其他片型的最短时长一起拉下来
    assert 30 not in profile.theme_durations(profile.theme_spec("buyguide"), config.PORTRAIT)


@pytest.mark.parametrize("duration", [30, 45, 60])
def test_plan_opens_with_the_conclusion_and_ends_with_next_episode(profile, duration):
    plan = profile.plan_for(duration, "tips", portrait=True)
    assert len(plan) == profile.shots_for(duration)
    assert plan[0] == "冷知识开场" and plan[-1] == "冷知识结尾"


def test_seeds_are_complete_unique_and_carry_no_digits(profile):
    topics = profile.vocab.tips_topics
    assert len(topics) >= 20
    assert all(t["car"] and t["part"] and t["angle"] for t in topics)
    assert not [t for t in topics if re.search(r"\d", t["angle"])]
    assert len({(t["car"], t["angle"]) for t in topics}) == len(topics)
    parts = [t["part"] for t in topics]
    assert not [i for i in range(2, len(parts)) if parts[i] == parts[i - 1] == parts[i - 2]]


# ---- 排题 ----

@pytest.fixture
def plan_db(tmp_path, monkeypatch):
    from app import db

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    monkeypatch.setattr(config, "TEAM_AUTO_APPROVE_TOPICS", False)
    return db


def _at(day, hour=18):
    return dt.datetime(2026, 11, day, hour, 30).timestamp()


def test_plan_tips_off_when_no_weekdays(plan_db, profile, monkeypatch):
    from app.team import editor

    monkeypatch.setattr(config, "TEAM_TIPS_WEEKDAYS", ())
    slots = [_at(16), _at(17)]
    assert editor.plan_tips("auto_long", profile, slots, _at(15)) == (0, slots)
    assert plan_db.list_plan_items("auto_long") == []


def test_plan_tips_one_a_day_in_seed_order(plan_db, profile, monkeypatch):
    from app.team import editor

    monkeypatch.setattr(config, "TEAM_TIPS_WEEKDAYS", (0, 1, 2, 3, 4))
    # 11-16 周一(两个档)、11-17 周二、11-22 周日(不排)
    slots = [_at(16, 12), _at(16), _at(17), _at(22)]
    made, rest = editor.plan_tips("auto_long", profile, slots, _at(15))
    assert made == 2 and rest == [_at(16), _at(22)]
    items = sorted(plan_db.list_plan_items("auto_long"), key=lambda i: i["slot_at"])
    seeds = profile.vocab.tips_topics
    assert [(i["subject"], i["angle"]) for i in items] == [(t["car"], t["angle"]) for t in seeds[:2]]
    assert all(i["theme"] == "tips" and i["aspect"] == config.PORTRAIT and i["duration"] == 45
               and i["status"] == "proposed" for i in items)
    # 再排:做过的题不重复
    made, _ = editor.plan_tips("auto_long", profile, [_at(18)], _at(15))
    assert made == 1
    keys = [(i["subject"], i["angle"]) for i in plan_db.list_plan_items("auto_long")]
    assert len(keys) == len(set(keys)) == 3


def test_tips_cars_do_not_cool_down_single_car_topics(plan_db, profile, monkeypatch):
    from app.team import editor

    monkeypatch.setattr(config, "TEAM_TIPS_WEEKDAYS", (0, 1, 2, 3, 4))
    editor.plan_tips("auto_long", profile, [_at(16)], _at(15))
    car = profile.vocab.tips_topics[0]["car"]
    assert editor._norm(car) not in editor.cooled_subjects("auto_long", _at(15), 14)


# ---- 包装 ----

def test_tips_titles_skip_the_car_name_and_shopping_words():
    from app.pipeline import packaging

    ok = "冬天电车掉电这么多,不是电池坏了"
    assert not packaging.check_title(ok, set(), style="tips")
    assert packaging.check_title("冬天电车到底值不值得买?", set(), style="tips")
    t = packaging.fallback_title(packaging.KIND_STAKE, "特斯拉Model Y", style="tips",
                                 angle="冬天电车掉电这么多,是电池坏了吗")
    assert t == "冬天电车掉电这么多,是电池坏了吗?"
    for kind in packaging.KINDS:
        got = packaging.fallback_title(kind, "特斯拉Model Y", style="tips", angle="")
        assert got and not packaging.check_title(got, set(), style="tips")


def test_tips_prompt_and_comment_ask_for_next_topics():
    from app.pipeline import packaging

    system = packaging.system_for("tips")
    assert "不写车型名" in system and "备用回复" in system and "{ending}" not in system
    assert system.count("置顶评论(comment)") == 1
    c = packaging.fallback_comment("特斯拉Model Y", style="tips")
    assert not packaging.check_comment(c.text, c.options, set())
    assert "买" not in c.text and "下期" in c.text
    assert packaging.fallback_comment("特斯拉Model Y").options == ["现在买", "再等等"]


def test_tips_ending_does_not_ask_for_budget(profile):
    from app.pipeline import series, variety

    v = {"series": "柒哥用车冷知识", "episode": 3}
    tips = series.script_rule(v, host="柒哥", tips=True)
    assert "报【预算" not in tips and "下期" in tips
    assert "报【预算" in series.script_rule(v, host="柒哥")
    rule = variety.rule10(v, profile.theme_spec("tips"))
    assert "报【预算" not in rule


def test_douyin_description_is_one_short_line():
    from app.publish.metadata import ContentContext, build_description
    from app.publish.registry import rule_for

    ctx = ContentContext(subject="特斯拉Model Y", thesis="掉电是低温让电池变懒,不是坏了",
                         segments=["冬天掉电不是电池坏了。", "低温下锂离子跑得慢。"],
                         disclaimers=["*数据来源于公开信息,仅供参考"],
                         source_note="*画面素材来自网络")
    rule = rule_for("douyin")
    out = build_description(ctx, rule)
    assert "\n" not in out and "*" not in out
    assert out.startswith("冬天掉电不是电池坏了")
    assert len(out) <= rule.desc_max
    assert "\n" in build_description(ctx, rule_for("bilibili"))


# ---- 涨粉目标 ----

def _tw(views, gained, *, c5=0.6, comp=0.3, bounce=0.2, hours=80.0):
    return {"views": views, "followers_gained": gained,
            "followers_per_k": None if not views else gained * 1000 / views,
            "completion_5s": c5, "completion_rate": comp, "bounce_2s": bounce,
            "hours_since_publish": hours, "published_at": 0, "theme": "tips"}


def test_tips_goals_judge_followers_per_thousand_views():
    from app.team import growth

    spec = growth.THEME_GOALS["tips"]
    good = growth.goals([_tw(2000, 12)] * 14, None, spec)
    assert good["ready"] and all(m["met"] for m in good["metrics"])
    bad = growth.goals([_tw(2000, 3)] * 14, None, spec)
    assert bad["verdict"].startswith("没达标") and "转化" in bad["verdict"]
    few = growth.goals([_tw(2000, 12)] * 5, None, spec)
    assert few["hold"] and "5/14" in few["verdict"]
    assert growth._per_k(3, 2000) == 1.5 and growth._per_k(3, 0) is None
    assert growth._per_k(None, 100) is None
