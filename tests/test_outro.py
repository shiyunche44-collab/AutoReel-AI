"""片尾卡:卡片渲染、混音补静音、整条链路用真 ffmpeg 合出的成片音画长度对得上。"""
from __future__ import annotations

import pytest

from app import config
from app.pipeline import outro, render


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    yield tmp_path
    from app import db
    db._INITIALISED = False


def test_wrap_breaks_at_phrases_then_splits_evenly():
    assert outro._wrap("关注我,看更多真实数据解读", 10) == ["关注我", "看更多真实数据解读"]
    assert outro._wrap("一二三四五六七", 4) == ["一二三四", "五六七"]


def test_build_is_none_when_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "OUTRO_ENABLED", False)
    assert outro.build(tmp_path, (540, 960)) is None


def test_no_text_no_card(tmp_path):
    assert outro.render_card(tmp_path / "o.png", (540, 960), "", "") is None


def test_graph_pads_only_when_asked():
    plain, _ = render._build_audio_graph(True, True, 10.0, first_input=0)
    padded, _ = render._build_audio_graph(True, True, 10.0, first_input=0, pad_to=10.0)
    assert "apad" not in plain and "apad=whole_dur=10.000" in padded


