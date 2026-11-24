"""Remotion 真实渲染自检(不联网、不花额度,但要拉起 node + 浏览器,约 1-3 分钟)。

单测里 `render_video` 换成了 ffmpeg 黑场(tests/conftest.py 的 `_no_remotion`),
所以组件 / 渲染参数改坏了单测发现不了。这个脚本用一条 6 秒的小时间线把常用的都走一遍:
静图 + 视频两刀、换章 whip、大字标题、大数字卡、章节卡、字幕;横屏和竖屏各渲一次,
再单独跑一次 `remotion bundle` 量打包耗时(CLI 渲染每次都会重新打包)。

用法:
    python -m tests.verify_remotion_smoke              # 横屏 + 竖屏
    python -m tests.verify_remotion_smoke --only land  # 只横屏(port = 只竖屏)
    python -m tests.verify_remotion_smoke --keep DIR   # 成片和抽帧留在 DIR

只写临时目录(或 --keep 指定的目录),不碰库和项目。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from app import config  # noqa: E402
from app.pipeline import caption_layer  # noqa: E402
from app.pipeline import render as render_mod  # noqa: E402
from app.pipeline.edit import render as edit_render  # noqa: E402
from app.pipeline.edit.edl import Clip, Overlay, Timeline  # noqa: E402

SECONDS = 6.0


def _assets(work: Path) -> tuple[Path, Path]:
    """一张渐变静图 + 一段 4 秒 testsrc 视频(都是本地生成,不依赖素材池)。"""
    still = work / "still.jpg"
    im = Image.new("RGB", (1920, 1080))
    d = ImageDraw.Draw(im)
    for x in range(0, 1920, 8):
        d.rectangle([x, 0, x + 8, 1080], fill=(20 + x // 16, 60, 160 - x // 20))
    d.ellipse([760, 340, 1160, 740], fill=(240, 200, 60))
    im.save(still, quality=92)
    video = work / "clip.mp4"
    subprocess.run([str(config.FFMPEG_PATH), "-y", "-v", "error", "-f", "lavfi",
                    "-i", "testsrc2=s=1920x1080:r=30:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(video)], check=True)
    return still, video


def timeline(still: Path, video: Path, *, portrait: bool) -> Timeline:
    w, h = (1080, 1920) if portrait else (1920, 1080)
    tl = Timeline(width=w, height=h, fps=30, duration=SECONDS, title="自检")
    tl.clips = [
        Clip(0.0, 3.0, "still", str(still), motion="push_slow"),
        Clip(3.0, 3.0, "video", str(video), src_in=0.5, motion="drift", transition="whip"),
    ]
    tl.overlays = [
        Overlay(0.2, 2.6, "headline", {"lines": ["纯电续航", "实测 210 公里"], "kicker": "自检"}),
        Overlay(3.0, 1.0, "chapter_card", {"n": 1, "name": "第一章", "total": 2}),
        Overlay(4.0, 1.8, "stat", {"label": "百公里电耗", "value": "16.8", "note": "kWh",
                                   "at": 0.2}),
    ]
    tl.captions = [
        {"start": 0.3, "end": 2.8, "words": [{"text": "这台车的增程器只负责发电", "hot": False,
                                              "start": 0.3}]},
        {"start": 3.2, "end": 5.8, "words": [{"text": "市区通勤基本用不到油", "hot": False,
                                              "start": 3.2}]},
    ]
    return tl


def _probe(path: Path) -> dict:
    proc = subprocess.run([str(config.FFPROBE_PATH), "-v", "error", "-select_streams", "v:0",
                           "-show_entries", "stream=width,height,pix_fmt,nb_frames,color_space",
                           "-of", "json", str(path)], capture_output=True, text=True)
    try:
        return (json.loads(proc.stdout).get("streams") or [{}])[0]
    except ValueError:
        return {}


def bundle_seconds(out: Path) -> float | None:
    """单独打一次包的耗时(CLI 每次渲染都重复这一步)。"""
    cmd = [config.motion_node(), str(caption_layer.REMOTION_DIR / caption_layer._CLI), "bundle",
           "src/index.jsx", f"--out-dir={out.as_posix()}", "--log=error"]
    t = time.perf_counter()
    proc = subprocess.run(cmd, cwd=caption_layer.REMOTION_DIR, env=caption_layer._env(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(f"✗ bundle:{(proc.stderr or proc.stdout)[-300:]}")
        return None
    return time.perf_counter() - t


def check(name: str, tl: Timeline, work: Path) -> bool:
    t = time.perf_counter()
    try:
        video = edit_render.render_video(tl, work)
    except edit_render.EditRenderError as exc:
        print(f"✗ {name}:{exc}")
        return False
    spent = time.perf_counter() - t
    info = _probe(video)
    problems = []
    if (info.get("width"), info.get("height")) != (tl.width, tl.height):
        problems.append(f"尺寸 {info.get('width')}x{info.get('height')}")
    if info.get("pix_fmt") != "yuv420p":
        problems.append(f"像素格式 {info.get('pix_fmt')}")
    frames = int(info.get("nb_frames") or 0)
    if abs(frames - round(tl.duration * tl.fps)) > 1:
        problems.append(f"帧数 {frames}")
    if not render_mod._decodes_clean(video):
        problems.append("解码有错误")
    for k, at in enumerate((1.0, 3.1, 4.6)):
        render_mod._run(["-y", "-v", "error", "-ss", f"{at}", "-i", str(video), "-frames:v", "1",
                         "-q:v", "3", str(work / f"frame_{k}.jpg")], timeout=60)
    stats = edit_render.read_stats(work).get("video", {})
    if problems:
        print(f"✗ {name}({spent:.1f}s):{';'.join(problems)}")
        return False
    print(f"✓ {name}({spent:.1f}s,Remotion {stats.get('remotion_s')}s,"
          f"{stats.get('fps_rendered')} 帧/秒):{video}")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=("land", "port"))
    ap.add_argument("--keep", metavar="DIR")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # Windows 控制台默认 GBK,打不出 ✓ / ✗
        sys.stdout.reconfigure(encoding="utf-8")
    ok, why = caption_layer.available()
    if not ok:
        print(f"Remotion 不可用:{why}")
        return 2
    with tempfile.TemporaryDirectory(prefix="remotion_smoke_") as tmp:
        base = Path(args.keep) if args.keep else Path(tmp)
        base.mkdir(parents=True, exist_ok=True)
        still, video = _assets(base)
        good = True
        b = bundle_seconds(Path(tmp) / "bundle")
        good &= b is not None
        if b is not None:
            print(f"✓ bundle:{b:.1f}s")
        for name, portrait in (("land", False), ("port", True)):
            if args.only and args.only != name:
                continue
            good &= check(f"{'横屏' if not portrait else '竖屏'} {SECONDS:.0f}s",
                          timeline(still, video, portrait=portrait), base / name)
        return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
