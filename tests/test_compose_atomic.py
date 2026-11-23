"""成片落盘要原子。

直接让 ffmpeg 写 `output.mp4` 的话,进程在编码中途被杀(README:托管后台
任务有 1 小时上限)会留下**半截文件** —— 而 `has_output` 只看"文件在不
在",会把一个打不开的坏片当成成片报出去。

所以:ffmpeg 先写 `output.mp4.part`,解码校验过了再改名。改名是原子的,
读者要么看到完整的成片,要么看不到。

同理,封面也不能是半张 —— 它是决定点击率的那一帧,看着像有、其实打不开
比没有更糟。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app import config
from app.pipeline import narration, render


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "data" / "projects")
    yield tmp_path
    from app import db
    db._INITIALISED = False


def _fake_ffmpeg(monkeypatch, *, ok: bool = True):
    """把 ffmpeg 换成假的:把输出参数那个路径写成占位文件。"""
    calls: list[list[str]] = []

    def fake_run(args, *, timeout=1800, cwd=None):
        args = list(args)
        calls.append(args)
        if not ok:
            return subprocess.CompletedProcess(args, 1, "", "boom")
        out = Path(args[-1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(render, "_run", fake_run)
    monkeypatch.setattr(render.timeline_mod, "probe_safe", lambda *a, **k: 12.0)
    monkeypatch.setattr(render, "_decodes_clean", lambda p: True)
    return calls


def _shot(tmp_path: Path) -> Path:
    p = tmp_path / "shot.mp4"
    p.write_bytes(b"fake")
    return p


# --------------------------------------------------------------------------
# 既没旁白也没 BGM
# --------------------------------------------------------------------------
def test_audio_graph_without_narration_and_bgm_is_valid():
    """TTS 全失败 + BGM 也失败时,音频滤镜不能引用不存在的标签。

    `[bgmraw]` 只在有 BGM 时才建,这时引用它 ffmpeg 会直接报
    "Invalid stream specifier";而 loudnorm 作用在纯静音上会算出 NaN,
    aac 编码器随后报 "Input contains (near) NaN/+-Inf"。
    两种情况都会让成片**出不来** —— 而代码注释写的是"允许它产出来"。
    """
    filt, label = render._build_audio_graph(False, False, 0.0)
    assert "[bgmraw]" not in filt, "bgmraw 这个标签这时根本不存在"
    assert "loudnorm" not in filt, "loudnorm 作用在纯静音上会产出 NaN"
    assert filt, "仍然要有一路静音音轨 —— 成片得是能播的文件"
    assert label == "[aout]"


def test_audio_graph_with_bgm_only_uses_bgmraw():
    """只有 BGM 时仍然走 [bgmraw] 那条路(别把两种情况搞混)。"""
    filt, label = render._build_audio_graph(False, True, 0.0)
    assert "[bgmraw]" in filt
    assert label == "[aout]"


def test_audio_graph_with_narration_only():
    filt, label = render._build_audio_graph(True, False, 0.0)
    assert "[narr0]" in filt
    assert "[bgmraw]" not in filt
    assert label == "[aout]"


def test_audio_problem_finds_timestamp_holes():
    ok = "\n".join(f"{i * 0.021333:.6f},0.021333" for i in range(470))
    assert render.audio_problem(ok, 10.0) is None
    holey = "0.000000,0.021333\n0.021333,0.021333\n3.500000,0.021333\n"
    msg = render.audio_problem(holey, 3.5)
    assert msg and "断档" in msg
    assert "只有" in render.audio_problem("0.0,0.5\n0.5,0.5\n", 10.0)
    assert render.audio_problem("", 10.0) == "成片没有音轨"


# --------------------------------------------------------------------------
# 封面
# --------------------------------------------------------------------------
def test_cover_is_written_atomically(store, monkeypatch):
    """封面也是先写 .part 再改名。"""
    from PIL import Image

    src = store / "still.jpg"
    Image.new("RGB", (640, 360), (200, 200, 200)).save(src)
    dest = store / "cover.jpg"

    # still=给一张干净的底图(没有底图时它会去视频里抽帧,这里没有视频)
    out = narration.make_cover(src, "标题", dest, size=(1920, 1080), still=src)
    assert out is not None and out.is_file()
    assert not list(store.glob("*.part.*"))
