"""Remotion 吞吐基准:拿一条试过片的项目的时间线,用不同渲染参数各渲同一段帧,比帧/秒。

    python scripts/remotion_bench.py p_xxx                         # 默认几组对比
    python scripts/remotion_bench.py p_xxx --frames 0-449 --variant "gl=angle" \
        --variant "gl=angle concurrency=8"                         # 自定义组合

时间线读 `edit_timeline_trial.json`(先跑 scripts/edit_v2_trial.py);素材预处理复用 `_edit/public`。
每组参数写成空格分隔的 `键=值`,键是 Remotion CLI 的长参数名去掉 `--`(gl、concurrency、
jpeg-quality、x264-preset、hardware-acceleration、offthreadvideo-cache-size-in-bytes……)。
`--strip` 去掉某些层再渲(量每一层的开销):captions / overlays / overlay:<类型> / video / still / beat,
逗号分隔;会叠加在每组参数上。
输出写到 `_edit/bench/`,跑完删掉;只读库,不改项目状态。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.pipeline import caption_layer  # noqa: E402
from app.pipeline.edit import project as edit_project  # noqa: E402
from app.pipeline.edit import render as edit_render  # noqa: E402
from app.pipeline.edit.edl import Timeline  # noqa: E402

DEFAULT_VARIANTS = [
    "",  # 当前默认(EDIT_V2_GL / EDIT_V2_CONCURRENCY)
    "gl=none",  # Chrome 默认 GL
    "gl=vulkan",
    "concurrency=4",
    "concurrency=8",
]


def _flags(variant: str) -> list[str]:
    """`gl=none` 表示不带 --gl(Chrome 默认),其余原样转成 `--键=值`。"""
    return [f"--{kv}" for kv in variant.split() if "=" in kv and kv != "gl=none"]


def strip(props: dict, what: str) -> dict:
    """按 `--strip` 去掉层:被去掉的刀换成纯色(不留空洞,免得省下的是"没画东西"之外的开销)。"""
    out = json.loads(json.dumps(props))
    for w in filter(None, (x.strip() for x in what.split(","))):
        if w == "captions":
            out["captions"] = []
        elif w == "overlays":
            out["overlays"] = []
        elif w.startswith("overlay:"):
            out["overlays"] = [o for o in out["overlays"] if o["type"] != w.split(":", 1)[1]]
        elif w in ("video", "still", "beat"):
            for c in out["clips"]:
                if c["kind"] == w:
                    c["src"] = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="
                    c["kind"] = "still"
        else:
            raise SystemExit(f"不认识的 --strip:{w}")
    return out


def run(props_path: Path, public: Path, out_dir: Path, frames: str, variant: str,
        preview: bool) -> dict:
    _, quality = edit_render._quality(preview)
    out = out_dir / "bench.mp4"
    out.unlink(missing_ok=True)
    cmd = edit_render.remotion_cmd(props_path, out, public, quality,
                                   (f"--frames={frames}", *_flags(variant)),
                                   use_gl="gl=none" not in variant.split())
    t = time.perf_counter()
    proc = subprocess.run(cmd, cwd=caption_layer.REMOTION_DIR, env=caption_layer._env(),
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    spent = time.perf_counter() - t
    a, b = (int(x) for x in frames.split("-"))
    n = b - a + 1
    row = {"variant": variant or "(默认)", "seconds": round(spent, 1),
           "fps": round(n / spent, 2), "ok": proc.returncode == 0 and out.is_file()}
    if not row["ok"]:
        row["error"] = (proc.stderr or proc.stdout or "")[-300:]
    else:
        row["mb"] = round(out.stat().st_size / 1e6, 1)
    return row


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project_id")
    ap.add_argument("--frames", default="0-599", help="帧范围 a-b(默认前 20 秒)")
    ap.add_argument("--variant", action="append", help="一组参数,可多次给")
    ap.add_argument("--preview", action="store_true", help="用门禁 B 预览的画质档")
    ap.add_argument("--strip", action="append", default=[],
                    help="去掉的层,可多次给,每个值单独成一组(见说明)")
    ap.add_argument("--repeat", type=int, default=1, help="每组跑几次(取最快)")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ok, why = caption_layer.available()
    if not ok:
        print(f"Remotion 不可用:{why}")
        return 2
    saved = edit_project.load(args.project_id, trial=True)
    if not saved.get("clips"):
        print("没有试片时间线:先跑 scripts/edit_v2_trial.py")
        return 2
    tl = Timeline.from_props(saved)
    work = config.project_dir(args.project_id) / "_edit"
    out_dir = work / "bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    props = edit_render.stage_media(tl, work / "public")
    print(f"{args.project_id} {tl.width}x{tl.height} 帧 {args.frames},"
          f"默认并发 {edit_render.concurrency()}、gl {edit_render.gl() or 'Chrome 默认'}")
    rows = []
    try:
        for what in [""] + args.strip if args.strip else [""]:
            props_path = out_dir / "timeline.json"
            props_path.write_text(json.dumps(strip(props, what), ensure_ascii=False),
                                  encoding="utf-8")
            for variant in args.variant or ([""] if args.strip else DEFAULT_VARIANTS):
                best = None
                for _ in range(max(1, args.repeat)):
                    row = run(props_path, work / "public", out_dir, args.frames, variant,
                              args.preview)
                    if best is None or (row["ok"] and row["fps"] > best["fps"]):
                        best = row
                if what:
                    best["strip"] = what
                rows.append(best)
                print(json.dumps(best, ensure_ascii=False), flush=True)
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
