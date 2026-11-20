"""状态机声明表(`state.SPECS`)与它的推导物。

调度器的通道、编排器的处理器、`/advance` 的防护都从同一张表推导;这里守住
"表自洽 + 每个消费者都覆盖了表里该覆盖的状态"。以前同一份信息散在四处,
漏改一处就是"静静卡住"。
"""
from __future__ import annotations

import pytest

from app import config, db, state
from app.state import AUTO, GATE, SPECS, State


def test_every_state_is_declared():
    assert set(SPECS) == set(State)


def test_declarations_are_self_consistent():
    state._validate()  # 模块加载时已跑过一次,这里显式再跑,失败信息更直接


def test_validate_rejects_auto_state_without_lane(monkeypatch):
    monkeypatch.setitem(SPECS, State.COMPOSING, state.StateSpec(AUTO, None, State.DONE))
    with pytest.raises(RuntimeError, match="COMPOSING"):
        state._validate()


def test_validate_rejects_next_outside_transitions(monkeypatch):
    monkeypatch.setitem(SPECS, State.SCRIPT_READY,
                        state.StateSpec(AUTO, state.PREP_LANE, State.DONE))
    with pytest.raises(RuntimeError, match="SCRIPT_READY"):
        state._validate()


def test_every_auto_and_gate_state_has_a_stage_handler():
    """新增自动态 / 门禁态却没写处理器,调度器会把它入队然后什么也不做。"""
    from app.pipeline import orchestrator

    need = {s for s, spec in SPECS.items() if spec.kind in (AUTO, GATE)}
    assert set(orchestrator.STAGES) == need


# --------------------------------------------------------------------------
# 用临时库的部分
# --------------------------------------------------------------------------
@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    monkeypatch.setattr(db, "_INITIALISED", False)
    db.init_db()
    yield db
    db._INITIALISED = False


def _project(pid: str, st: str, updated_at: float) -> dict:
    return {
        "id": pid, "title": pid, "subject": "测试车", "category": "auto_long",
        "theme": "buyguide", "angle": "", "subjects": [], "duration": 240,
        "shot_count": 1, "narration_mode": "tts", "state": st,
        "state_reason": None, "quota_budget": 40.0, "spent_cost": 0.0,
        "est_cost": 1.0, "created_at": updated_at, "updated_at": updated_at,
    }


