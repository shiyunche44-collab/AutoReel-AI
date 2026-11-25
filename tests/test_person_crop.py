"""竖屏把人裁出去:人车框 → 不带人的 9:16 窗口,取材放行、裁切定死(剪辑重构阶段 4)。全部离线。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import config
from app.pipeline import library, person_crop
from app.pipeline.edit import edl
from app.pipeline.edit import render as er
from app.pipeline.library import ingest
from app.pipeline.library.model import Item, Library
from app.providers import direct

AR = 16 / 9
WIN = (9 / 16) / AR  # 窗口占原片宽度 ≈ 0.316


def _clear(f: float, people) -> bool:
    a, b = f - WIN / 2, f + WIN / 2
    return all(b <= p[0] - person_crop.PERSON_PAD + 1e-6 or a >= p[2] + person_crop.PERSON_PAD - 1e-6
               for p in people)


def test_window_moves_to_the_car_side_away_from_the_host():
    car, host = [0.45, 0.3, 0.95, 0.8], [0.1, 0.2, 0.35, 0.95]
    f = person_crop.safe_focus([car], [host], AR)
    assert f > 0 and _clear(f, [host])
    assert f - WIN / 2 >= 0 and f + WIN / 2 <= 1


def test_host_standing_in_front_of_the_car_cannot_be_cut_out():
    car, host = [0.3, 0.3, 0.7, 0.8], [0.4, 0.2, 0.6, 0.95]
    assert person_crop.safe_focus([car], [host], AR) == -1


def test_no_car_or_portrait_source_with_people_gives_up():
    assert person_crop.safe_focus([], [], AR) == -1
    assert person_crop.safe_focus([[0.5, 0.5, 0.53, 0.55]], [], AR) == -1  # 车太小
    assert person_crop.safe_focus([[0.1, 0.1, 0.9, 0.9]], [[0.0, 0.0, 0.1, 1.0]], 9 / 16) == -1
    assert person_crop.safe_focus([[0.1, 0.1, 0.9, 0.9]], [], 9 / 16) == 0.5


def test_no_people_centres_on_the_car():
    f = person_crop.safe_focus([[0.6, 0.3, 0.9, 0.8]], [], AR)
    assert abs(f - 0.75) < 0.01


def test_parse_drops_bad_boxes():
    got = person_crop.parse('好的:{"car":[0.1,0.2,0.5,0.9],"people":[[0.6,0,0.8,1],[1,1,0.5,0.5],"x"]}')
    assert got == {"car": [0.1, 0.2, 0.5, 0.9], "people": [[0.6, 0.0, 0.8, 1.0]]}
    assert person_crop.parse("看不清") is None
    assert person_crop.parse('{"car":null,"people":[]}') == {"car": None, "people": []}


def test_scan_counts_people_from_every_frame(tmp_path, monkeypatch):
    """人在哪一帧出现都算:第二帧主持人走到右边,窗口两边都得躲开。"""
    answers = iter([
        {"car": [0.3, 0.3, 0.9, 0.8], "people": [[0.05, 0.1, 0.25, 1.0]]},
        {"car": [0.3, 0.3, 0.9, 0.8], "people": [[0.8, 0.1, 0.98, 1.0]]},
    ])
    monkeypatch.setattr(direct, "vlm", lambda uri, prompt, timeout: json.dumps(next(answers)))
    monkeypatch.setattr(direct, "image_data_uri", lambda b: "data:")
    frames = []
    for k in range(2):
        f = tmp_path / f"f{k}.jpg"
        f.write_bytes(b"x")
        frames.append(f)
    focus = person_crop.scan(frames, AR)
    assert focus is not None and focus > 0
    assert _clear(focus, [[0.05, 0, 0.25, 1], [0.8, 0, 0.98, 1]])


def test_scan_without_any_answer_has_no_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(direct, "vlm", lambda uri, prompt, timeout: "看不清")
    monkeypatch.setattr(direct, "image_data_uri", lambda b: "data:")
    f = tmp_path / "f.jpg"
    f.write_bytes(b"x")
    assert person_crop.scan([f], AR) is None


# --------------------------------------------------------------------------
# 取材:竖屏放行裁得掉人的主持人段,Piece 带上定死的窗口
# --------------------------------------------------------------------------
SUBJECT = "测试车"


@pytest.fixture()
def vid(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    v = tmp_path / "a.mp4"
    v.write_bytes(b"x")
    return v


def _host(vid: Path, focus: float) -> Item:
    return Item(id="host", kind="video", path=str(vid), tagged=True, start=0, end=4,
                view="exterior_45", target="yes", official=True, width=1920, height=1080,
                desc="主持人站在车旁介绍外观", clean_focus=focus, people_checked=True)


def _pool(items):
    lib = Library(subject=SUBJECT)
    lib.items = items
    lib.save()


def test_portrait_fill_lets_croppable_host_through_with_locked_focus(vid):
    _pool([_host(vid, 0.72)])
    assert library.fill(SUBJECT, 2.0, used={}) == []  # 横屏照旧拦
    with library.portrait_frame():
        got = library.fill(SUBJECT, 2.0, used={})
    assert [p.item_id for p in got] == ["host"] and got[0].focus == 0.72


def test_portrait_fill_still_blocks_hosts_that_cannot_be_cropped(vid):
    _pool([_host(vid, -1.0)])
    with library.portrait_frame():
        assert library.fill(SUBJECT, 2.0, used={}) == []


def test_check_people_writes_focus(tmp_path, vid, monkeypatch):
    lib = Library(subject=SUBJECT)
    item = _host(vid, -1.0)
    item.people_checked = False
    item.official = False
    lib.items = [item]
    monkeypatch.setattr(ingest, "extract_frame", lambda video, at, dest: dest)
    monkeypatch.setattr(person_crop, "scan", lambda frames, ar: 0.7)
    assert ingest.people_queue(lib) == [item]
    assert ingest.check_people(lib, [item]) == 1
    assert item.clean_focus == 0.7 and item.people_checked and not ingest.people_queue(lib)


# --------------------------------------------------------------------------
# 合成:定死的窗口不平移、不按画面重算
# --------------------------------------------------------------------------
def test_stage_media_honours_locked_focus(tmp_path, monkeypatch):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"x")
    called = []
    monkeypatch.setattr(er, "_reframe", lambda *a, **k: called.append(a))
    monkeypatch.setattr(er.render_mod, "_run", lambda args, timeout=60: type("P", (), {
        "returncode": 1})())
    tl = edl.Timeline(width=1080, height=1920, fps=30, duration=2.0,
                      clips=[edl.Clip(0, 2.0, "video", str(src), lock=0.72),
                             edl.Clip(2.0, 1.0, "video", str(src))])
    props = er.stage_media(tl, tmp_path / "pub")
    locked = props["clips"][0]
    assert locked["fit"] == "cover" and locked["focus"] == 0.72
    assert "focus_to" not in locked and "lock" not in locked
    assert len(called) == 1  # 没定死的那刀照常自动重构图
