"""remotion/src/schema.mjs 和 Python 产出的 props 对得上(Remotion 渲染前按它校验,对不上整片渲不出来)。
用 node 跑 remotion/scripts/check-props.mjs;本机没有 node 22 / zod 时跳过。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app import config
from app.pipeline import caption_layer
from app.pipeline.edit import studio
from app.pipeline.edit.edl import Clip, Overlay, Timeline


def _node_ready() -> bool:
    node = str(config.motion_node() or "")
    has_node = bool(node) and (Path(node).is_file() or shutil.which(node) is not None)
    return has_node and (caption_layer.REMOTION_DIR / "node_modules" / "zod").is_dir()


needs_node = pytest.mark.skipif(not _node_ready(), reason="没有 node 22 或 remotion/node_modules")


def _sample_props() -> dict:
    cues = [{"start": 0.0, "end": 2.4, "text": "百公里油耗4.12升",
             "char_t": [0.0, 0.15, 0.3, 0.45, 0.6, 0.75, 0.9, 1.0, 1.1, 1.3]}]
    caps = caption_layer.build_layer(cues, (1080, 1920), 30, (255, 90, 31), duration=6.0,
                                     hot=False, chars=True)["cues"]
    tl = Timeline(
        width=1080, height=1920, fps=30, duration=6.0, title="样例",
        clips=[Clip(0.0, 2.0, "still", "a.jpg", motion="push_slow"),
               Clip(2.0, 2.0, "video", "b.mp4", src_in=3.5, transition="whip", crop_edge=0.03),
               Clip(4.0, 2.0, "beat", "c.mp4")],
        overlays=[Overlay(0.0, 1.5, "hook", {"text": "开场"}),
                  Overlay(2.0, 2.0, "stat", {"value": "4.12L", "label": "油耗"}),
                  Overlay(4.0, 1.0, "keyword", {"text": "老时间线里的退役类型"})],
        captions=caps, chapters=[{"name": "油耗", "start": 2.0, "end": 6.0}],
        theme={"accent": "#FF5A1F", "grade": "commercial"}, notes=["不进 props"])
    props = tl.to_props()
    props.pop("music", None)
    # render.stage_media / _reframe 加的字段
    props["font"] = "editfont.ttf"
    props["clips"][0].update({"fit": "cover", "focus": 0.42, "focus_to": 0.5, "ar": 1.3333})
    props["clips"][1].update({"fit": "blur", "focus": None, "backdrop": "bd_b_35.jpg", "ar": 1.7778})
    return props


@needs_node
def test_python_props_pass_schema(tmp_path):
    props = _sample_props()
    assert props["captions"] and "ct" in props["captions"][0]
    good = tmp_path / "good.json"
    good.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    bad_props = json.loads(json.dumps(props))
    bad_props["clips"][0]["kind"] = "gif"
    del bad_props["fps"]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_props, ensure_ascii=False), encoding="utf-8")

    rows = studio.check_props([good, bad])

    assert rows[0]["ok"], rows[0]["issues"]
    assert not rows[1]["ok"]
    assert any(i.startswith("clips.0.kind") for i in rows[1]["issues"])
    assert any(i.startswith("fps") for i in rows[1]["issues"])


def test_frames_at_clamps_and_dedupes():
    assert studio.frames_at([0, 1.0, 1.01, 99, -2], 30, 10.0) == [0, 30, 299]


def test_stills_without_timeline_is_rejected():
    with pytest.raises(studio.InspectError, match="还没有剪辑时间线"):
        studio.stills("p_nothing", [1.0])
    with pytest.raises(studio.InspectError, match="试片"):
        studio.studio_cmd("p_nothing", trial=True)
