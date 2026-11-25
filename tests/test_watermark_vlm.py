"""水印复核:底部字幕和画面中间的大字分开算(剪辑重构阶段 4)。全部离线。"""
from __future__ import annotations

import json

from app.pipeline import watermark_vlm
from app.pipeline.library import ingest, select
from app.pipeline.library.model import Item, Library, Source
from app.providers import direct


def _fake_vlm(monkeypatch, boxes_per_frame):
    calls = iter(boxes_per_frame)

    def vlm(uri, prompt, timeout):
        items = [{"kind": "burned_text", "text": "字", "box": b} for b in next(calls)]
        return json.dumps({"items": items})

    monkeypatch.setattr(direct, "vlm", vlm)
    monkeypatch.setattr(direct, "image_data_uri", lambda b: "data:")


def _frames(tmp_path, n):
    out = []
    for k in range(n):
        f = tmp_path / f"f{k}.jpg"
        f.write_bytes(b"x")
        out.append(str(f))
    return out


BOTTOM = [0.2, 0.86, 0.8, 0.93]
MIDDLE = [0.1, 0.3, 0.6, 0.45]


def test_bottom_subtitles_do_not_count_as_burned(tmp_path, monkeypatch):
    _fake_vlm(monkeypatch, [[BOTTOM], [BOTTOM], [BOTTOM], []])
    seen = watermark_vlm.scan(_frames(tmp_path, 4))
    assert seen["burned"] == 0 and seen["subtitled"] == 0.75


def test_middle_text_counts_as_burned(tmp_path, monkeypatch):
    _fake_vlm(monkeypatch, [[MIDDLE, BOTTOM], [MIDDLE], []])
    seen = watermark_vlm.scan(_frames(tmp_path, 3))
    assert round(seen["burned"], 2) == 0.67 and seen["subtitled"] == 0


def test_subtitled_source_kept_and_cropped(tmp_path, monkeypatch):
    frames = _frames(tmp_path, 4)
    lib = Library(subject="测试车")
    src = Source(url="https://www.dongchedi.com/video/1", id="s1", platform="dongchedi")
    lib.sources = [src]
    lib.items = [Item(id=f"s1_{k}", kind="video", path=str(tmp_path / "a.mp4"), frame=f,
                      source="s1", start=0, end=4) for k, f in enumerate(frames)]
    monkeypatch.setattr(ingest.logo_detect, "sample_frames", lambda paths: [])
    monkeypatch.setattr(ingest.logo_detect, "find_logos", lambda frames: [])
    monkeypatch.setattr(ingest.watermark_vlm, "scan", lambda fs: {
        "boxes": [], "burned": 0.0, "subtitled": 0.75, "texts": [], "frames": 4})
    ingest.check_logos(lib, src)
    it = lib.items[0]
    assert it.skipped == "" and it.subtitled
    assert select._croppable(it) and select._dirt(it) == 2
