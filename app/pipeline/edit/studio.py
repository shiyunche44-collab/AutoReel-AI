"""剪辑调试:按某个项目的时间线出单帧图(`stills`)、在 Remotion Studio 里打开(`studio_cmd`)、
按 `remotion/src/schema.mjs` 校验 props(`check_props`)。

都只读库、不改项目状态:素材照常经 `render.stage_media` 链进 `_edit/public`(和正式合成共用,
已有的直接复用),props 写到 `_edit/inspect_props.json`,单帧图写到 `_edit/stills/`(每次清空)。
单帧走 `remotion/scripts/still.mjs`:打包一次、开一个浏览器逐帧 `renderStill`,
抽查几个时刻不用先渲整片预览。
"""
from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ... import config
from .. import caption_layer
from . import project as edit_project
from . import render as edit_render
from .edl import Timeline

PROPS_FILE = "inspect_props.json"
STILLS_DIR = "stills"
#: Studio 默认端口(Remotion 自己默认 3000,常被别的开发服务占)
STUDIO_PORT = 3210


class InspectError(RuntimeError):
    """没有时间线 / Remotion 跑不起来 / 渲染失败。"""


def _staged(project_id: str, trial: bool) -> tuple[Timeline, Path, Path]:
    """(时间线, public 目录, props 文件)。默认读正式时间线,`trial` 读试片脚本那一份。"""
    saved = edit_project.load(project_id, trial=trial)
    if not saved.get("clips"):
        raise InspectError("没有试片时间线(先跑 scripts/edit_v2_trial.py)" if trial
                           else "还没有剪辑时间线(项目还没到合成,或走的是旧合成)")
    ok, why = caption_layer.available()
    if not ok:
        raise InspectError(f"Remotion 不可用:{why}")
    tl = Timeline.from_props(saved)
    work = config.project_dir(project_id) / "_edit"
    public = work / "public"
    props = edit_render.stage_media(tl, public)
    path = work / PROPS_FILE
    path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    return tl, public, path


def frames_at(seconds: Sequence[float], fps: int, duration: float) -> list[int]:
    """秒 → 帧号(夹在片长内,去重保序)。"""
    last = max(0, round(duration * fps) - 1)
    out: list[int] = []
    for s in seconds:
        f = min(last, max(0, round(float(s) * fps)))
        if f not in out:
            out.append(f)
    return out


def stills(project_id: str, seconds: Sequence[float], *, trial: bool = False,
           scale: float = 0.5) -> list[dict[str, Any]]:
    """这几个时刻各出一张 JPEG(`scale` 相对成片尺寸),返回 [{at, frame, path}]。"""
    if not seconds:
        raise InspectError("至少给一个时刻(--at 秒)")
    tl, public, props = _staged(project_id, trial)
    frames = frames_at(seconds, tl.fps, tl.duration)
    out_dir = props.parent / STILLS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)
    job = props.parent / "still_job.json"
    job.write_text(json.dumps({
        "props": str(props), "public": str(public.resolve()), "browser": caption_layer.browser(),
        "gl": edit_render.gl(), "out_dir": str(out_dir.resolve()), "frames": frames,
        "scale": scale, "quality": 90}), encoding="utf-8")
    try:
        proc = subprocess.run([config.motion_node(), "scripts/still.mjs", str(job.resolve())],
                              cwd=caption_layer.REMOTION_DIR, env=caption_layer._env(),
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=600)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InspectError(f"单帧渲染没跑起来:{exc}") from exc
    got = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    if proc.returncode != 0 or len(got) != len(frames):
        tail = (proc.stderr or proc.stdout or "")[-600:]
        raise InspectError(f"单帧渲染失败(出了 {len(got)}/{len(frames)} 张):{tail}")
    return [{"at": round(g["frame"] / tl.fps, 3), "frame": g["frame"], "path": g["path"]}
            for g in got]


def studio_cmd(project_id: str, *, trial: bool = False,
               port: int = STUDIO_PORT) -> tuple[list[str], str]:
    """(启动 Studio 的命令, 本地 URL)。Studio 一直跑到被停掉,由调用方决定怎么挂。"""
    _, public, props = _staged(project_id, trial)
    cmd = [config.motion_node(), str(caption_layer.REMOTION_DIR / caption_layer._CLI), "studio",
           "src/index.jsx", f"--props={props.as_posix()}", f"--public-dir={public.as_posix()}",
           f"--port={port}", "--no-open", f"--browser-executable={caption_layer.browser()}"]
    return cmd, f"http://localhost:{port}/Edit"


def check_props(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """按 schema.mjs 校验几个 props 文件,返回 [{file, ok, issues}]。"""
    proc = subprocess.run([config.motion_node(), "scripts/check-props.mjs",
                           *[str(Path(p).resolve()) for p in paths]],
                          cwd=caption_layer.REMOTION_DIR, env=caption_layer._env(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120)
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    if len(rows) != len(paths):
        raise InspectError(f"props 校验没跑完:{(proc.stderr or '')[-400:]}")
    return rows
