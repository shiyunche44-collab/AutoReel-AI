"""剪辑 v2 渲染:嵌入字体的配置。"""
from __future__ import annotations

from app.pipeline.edit import edl
from app.pipeline.edit import render as er


def test_font_file_env(tmp_path, monkeypatch):
    monkeypatch.delenv("EDIT_V2_FONT_FILE", raising=False)
    assert er.font_file() is None
    ttf = tmp_path / "Heavy.ttf"
    ttf.write_bytes(b"x")
    monkeypatch.setenv("EDIT_V2_FONT_FILE", f'"{ttf}"')
    assert er.font_file() == ttf
    ttc = tmp_path / "msyh.ttc"
    ttc.write_bytes(b"x")
    monkeypatch.setenv("EDIT_V2_FONT_FILE", str(ttc))
    assert er.font_file() is None  # 浏览器认不了 ttc
    monkeypatch.setenv("EDIT_V2_FONT_FILE", str(tmp_path / "missing.otf"))
    assert er.font_file() is None


def test_stage_media_embeds_font(tmp_path, monkeypatch):
    ttf = tmp_path / "Heavy.otf"
    ttf.write_bytes(b"font")
    monkeypatch.setenv("EDIT_V2_FONT_FILE", str(ttf))
    tl = edl.Timeline(width=1920, height=1080, fps=30, duration=1.0)
    props = er.stage_media(tl, tmp_path / "pub")
    assert props["font"] == "editfont.otf"
    assert (tmp_path / "pub" / "editfont.otf").read_bytes() == b"font"


def test_source_digest_changes_with_component(tmp_path, monkeypatch):
    from app.pipeline import caption_layer

    (tmp_path / "src").mkdir()
    f = tmp_path / "src" / "Edit.jsx"
    f.write_text("a")
    monkeypatch.setattr(caption_layer, "REMOTION_DIR", tmp_path)
    before = er.source_digest()
    f.write_text("b")
    assert er.source_digest() != before


#: conftest 的 `_no_remotion` 在每个测试里把 render_video 换成黑场桩;收集时先留一份真的
_REAL_RENDER_VIDEO = er.render_video


def _args(cmd):
    return {a.split("=", 1)[0]: a.split("=", 1)[1] for a in cmd if a.startswith("--") and "=" in a}


def test_remotion_cmd_defaults_and_override(tmp_path, monkeypatch):
    monkeypatch.delenv("EDIT_V2_GL", raising=False)
    monkeypatch.delenv("EDIT_V2_CONCURRENCY", raising=False)
    cmd = er.remotion_cmd(tmp_path / "p.json", tmp_path / "o.mp4", tmp_path, ["--crf=16"])
    a = _args(cmd)
    assert a["--gl"] == "angle" and a["--concurrency"] == "6"
    # 同名参数被替换而不是重复(CLI 遇到重复参数直接报错)
    cmd = er.remotion_cmd(tmp_path / "p.json", tmp_path / "o.mp4", tmp_path, ["--crf=16"],
                          ("--concurrency=8", "--frames=0-9"), use_gl=False)
    assert [x for x in cmd if x.startswith("--concurrency")] == ["--concurrency=8"]
    assert "--gl" not in _args(cmd) and _args(cmd)["--frames"] == "0-9"
    monkeypatch.setenv("EDIT_V2_GL", "default")
    assert "--gl" not in _args(er.remotion_cmd(tmp_path / "p", tmp_path / "o", tmp_path, []))


def test_render_video_falls_back_without_gl(tmp_path, monkeypatch):
    import subprocess

    from app import degrade
    from app.pipeline import caption_layer

    monkeypatch.delenv("EDIT_V2_GL", raising=False)
    monkeypatch.setattr(caption_layer, "available", lambda: (True, ""))
    monkeypatch.setattr(er, "stage_media", lambda tl, public: {"clips": []})
    notes = []
    monkeypatch.setattr(degrade, "note", lambda kind, detail="", **kw: notes.append(kind))
    calls = []

    def fake_run(cmd, tmp):
        calls.append(cmd)
        if any(a.startswith("--gl=") for a in cmd):
            return subprocess.CompletedProcess(cmd, 1, "", "GL context lost")
        tmp.write_bytes(b"mp4")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(er, "_run_remotion", fake_run)
    tl = edl.Timeline(width=1920, height=1080, fps=30, duration=1.0)
    out = _REAL_RENDER_VIDEO(tl, tmp_path)
    assert out.read_bytes() == b"mp4"
    assert len(calls) == 2 and notes == ["remotion.gl_fallback"]
    assert er.read_stats(tmp_path)["video"]["gl"] == "default"
