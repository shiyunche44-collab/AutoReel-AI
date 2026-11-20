"""健康检查暴露的运行指标。"""
from __future__ import annotations

import pytest

from app import config, db, main


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    db._INITIALISED = False
    db.init_db()
    yield db
    db._INITIALISED = False


def _project(pid: str = "p_sched", state: str = "DRAFT_RENDERING") -> dict:
    return {
        "id": pid, "title": "调度测试", "subject": "测试车", "category": "auto_long",
        "theme": "buyguide", "angle": "", "subjects": [], "duration": 240,
        "shot_count": 1, "narration_mode": "tts", "state": state,
        "state_reason": None, "quota_budget": 40.0, "spent_cost": 0.0,
        "est_cost": 1.0, "created_at": 1.0, "updated_at": 1.0,
    }


def test_health_exposes_provider_call_stats(store):
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "provider_calls" in body, "健康检查应暴露外部调用统计"
    assert body["pipeline"]["busy_projects"] == []
    assert "disk" in body, "健康检查应暴露磁盘水位"
    assert body["disk"]["data_bytes"] >= 0
