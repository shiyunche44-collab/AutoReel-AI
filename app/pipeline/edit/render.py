"""剪辑 v2 的合成:时间线 → Remotion 出静音视频 → 与单独混好的 mix.wav 合流 → 校验。

音频仍走 `render._mix_audio`(旁白 + BGM + 音效单独混成 wav,见 CLAUDE.md「渲染与音频」),
Remotion 只出画面,合流用 `-c:v copy`,不在同一条命令里做 loudnorm。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from PIL import Image

from ... import config, degrade
from .. import caption_layer, final_qa
from .. import render as render_mod
from .. import timeline as timeline_mod
from . import grade, reframe
from .edl import Timeline

log = logging.getLogger(__name__)

#: 版本进缓存键:组件 / 规则改了升这个数
EDIT_VERSION = 4
RENDER_TIMEOUT = int(os.getenv("EDIT_V2_TIMEOUT", "3600"))


class EditRenderError(RuntimeError):
    pass


def _public_name(path: str) -> str:
    # 名字带上大小和修改时间:同一路径上的片段重渲过(比如机构画面改了版式),要换新名字,
    # 否则 public 里留着旧链接、整片缓存键也不变,合成出来还是旧画面
    p = Path(path)
    st = p.stat()
    ident = f"{p.resolve()}|{st.st_size}|{st.st_mtime_ns}"
    return hashlib.sha1(ident.encode("utf-8")).hexdigest()[:16] + p.suffix.lower()


FONT_SUFFIXES = (".ttf", ".otf", ".woff", ".woff2")


def font_file() -> Path | None:
    """`EDIT_V2_FONT_FILE` 指定的字体(建议思源黑体 Heavy / Noto Sans SC Black,OFL 可商用);
    没配就用 `scripts/fetch_fonts.py` 下好的 `data/fonts/NotoSansSC-Black.otf`。
    都没有、文件不在、格式不对返回 None:Remotion 按系统字体回退。.ttc 浏览器认不了,不收。"""
    raw = os.getenv("EDIT_V2_FONT_FILE", "").strip().strip('"')
    if not raw:
        default = config.edit_font_default()
        return default if default.is_file() else None
    path = Path(raw)
    if not path.is_file() or path.suffix.lower() not in FONT_SUFFIXES:
        log.warning("EDIT_V2_FONT_FILE 不可用(不存在或不是 ttf/otf/woff/woff2):%s", raw)
        return None
    return path


def stage_media(tl: Timeline, public: Path) -> dict[str, Any]:
    """把时间线里用到的本地文件链进 Remotion 的 public 目录,返回改好 src 的 props。
    竖屏顺带给每刀定裁切窗口和平移(`_reframe`)。视觉包要调色(theme.grade)时,
    实拍 / 静图换成预裁好、套过 LUT 的中间文件(`edit/grade.py`,失败的刀用原色)。"""
    public.mkdir(parents=True, exist_ok=True)
    props = tl.to_props()
    props.pop("music", None)  # 配乐编排只给混音用,画面不需要(也别让它进渲染缓存键)
    portrait = tl.height > tl.width
    font = font_file()
    if font:
        dest = public / f"editfont{font.suffix.lower()}"
        if not dest.exists():
            shutil.copy2(font, dest)
        props["font"] = dest.name
    sources: dict[int, Path] = {}
    box = (int(props.get("width") or tl.width), int(props.get("height") or tl.height))
    blurred: list[int] = []
    n_reframed = 0
    for i, clip in enumerate(props["clips"]):
        src = clip["src"]
        if not src or src.startswith(("http:", "https:", "data:")):
            continue
        if not Path(src).is_file():
            raise EditRenderError(f"素材不存在:{src}")
        name = _public_name(src)
        dest = public / name
        if not dest.exists():
            try:
                os.link(src, dest)
            except OSError:
                shutil.copy2(src, dest)
        clip["src"] = name
        sources[i] = Path(src)
        lock = float(clip.pop("lock", -1.0))
        if clip["kind"] != "beat" and portrait and lock >= 0:
            _lock(clip, Path(src), public, lock)
            n_reframed += 1
        elif clip["kind"] != "beat" and portrait:
            _reframe(clip, Path(src), public, box, flip=n_reframed % 2 == 1)
            n_reframed += 1
            if clip.get("fit") == "blur":
                blurred.append(i)
    if blurred:
        degrade.note("reframe.blur_fill",
                     f"{len(blurred)} 刀主体太宽装不进竖屏,整幅 + 模糊铺底:第 {blurred[:12]} 刀")
    grade.apply(props, sources, public)
    return props


def _lock(clip: dict[str, Any], src: Path, public: Path, focus: float) -> None:
    """竖屏、窗口外有主持人的刀:窗口定在取材时算好的不带人位置(`person_crop.safe_focus`),
    不平移、不模糊铺底。宽高比照样抽一帧量(读不到按 16:9)。"""
    clip.update({"fit": "cover", "focus": round(focus, 3), "ar": round(16 / 9, 4)})
    clip.pop("focus_to", None)
    at = float(clip.get("src_in") or 0.0)
    frame = public / f"fr_{Path(clip['src']).stem}_{int(at * 10)}.jpg"
    if not frame.is_file():
        proc = render_mod._run(["-y", "-v", "error", "-ss", f"{max(0.0, at):.3f}", "-i", str(src),
                                "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "3", str(frame)],
                               timeout=60)
        if proc.returncode != 0 or not frame.is_file():
            return
    try:
        with Image.open(frame) as im:
            clip["ar"] = round(im.width / max(1, im.height), 4)
    except OSError:
        pass


def _reframe(clip: dict[str, Any], src: Path, public: Path, box: tuple[int, int],
             flip: bool = False) -> None:
    """竖屏:抽一帧,定这一刀怎么铺满整屏(`reframe.plan`):对准主体的 `focus`、
    缓慢平移到 `focus_to`,或主体太宽时 `fit = "blur"` 配模糊底图 `backdrop`。
    失败就居中铺满,不拦出片。"""
    at = float(clip.get("src_in") or 0.0) + min(1.0, float(clip.get("dur") or 0.0) / 2)
    stem = f"{Path(clip['src']).stem}_{int(at * 10)}"
    frame, bd = public / f"fr_{stem}.jpg", public / f"bd_{stem}.jpg"
    if not frame.is_file():
        args = ["-y", "-v", "error"]
        if src.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            args += ["-ss", f"{max(0.0, at):.3f}"]
        args += ["-i", str(src), "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "3", str(frame)]
        proc = render_mod._run(args, timeout=60)
        if proc.returncode != 0 or not frame.is_file():
            return
    try:
        out = reframe.analyse_plan(frame, box, float(clip.get("dur") or 0.0), flip, bd)
    except (OSError, ValueError):
        log.warning("重构图分析失败:%s", src, exc_info=True)
        return
    clip.update(out)
    if out.get("fit") == "blur":
        if bd.is_file():
            clip["backdrop"] = bd.name
        else:  # 底图没做出来:退回居中铺满
            clip["fit"] = "cover"


def source_digest() -> str:
    """Remotion 组件源码的哈希:改了组件,旧缓存自动作废(不靠记得手动升 EDIT_VERSION)。"""
    h = hashlib.sha1()
    for f in sorted((caption_layer.REMOTION_DIR / "src").rglob("*")):
        if f.is_file():
            h.update(f.name.encode("utf-8"))
            h.update(f.read_bytes())
    return h.hexdigest()[:12]


#: 门禁 B 审片预览的画质:半尺寸、快编码。只给人看刀口和取材,不是成片
PREVIEW_SCALE = 0.5
PREVIEW_CRF = 28
PREVIEW_PRESET = "veryfast"


def _quality(preview: bool) -> tuple[str, list[str]]:
    """(缓存文件名前缀, Remotion 画质参数)。"""
    if preview:
        return "preview", [f"--scale={PREVIEW_SCALE}", f"--crf={PREVIEW_CRF}",
                           "--jpeg-quality=80", f"--x264-preset={PREVIEW_PRESET}"]
    # 画质:JPEG 帧质量 95(默认 80 时字边有压缩噪点)
    return "video", [f"--crf={os.getenv('EDIT_V2_CRF', '16')}", "--jpeg-quality=95",
                     f"--x264-preset={os.getenv('EDIT_V2_X264_PRESET', 'slow')}"]


def concurrency() -> str:
    """并发渲染的标签页数。16 核开发机实测(docs/refactor-baseline/remotion_s1.md):
    4 → 6 快约 10%,再往上不涨(瓶颈转到解码 / 编码)。"""
    return os.getenv("EDIT_V2_CONCURRENCY", "6")


def gl() -> str:
    """Chrome 的 GL 后端。angle(走显卡)竖屏比默认快约 20%、横屏约 10%,画面一致(PSNR 44dB,
    差值肉眼不可见);swangle(纯软件)慢一半。没显卡 / 驱动挂了渲染失败时 render_video 退回默认。
    `EDIT_V2_GL=default` 关掉。"""
    v = os.getenv("EDIT_V2_GL", "angle").strip().lower()
    return "" if v in ("", "default", "off") else v


def remotion_cmd(props_path: Path, out: Path, public: Path, quality: list[str],
                 extra: tuple[str, ...] = (), *, use_gl: bool = True) -> list[str]:
    """Remotion CLI 渲染命令(render_video 和 scripts/remotion_bench.py 共用)。`extra` 里的
    `--键=值` 替换掉同名的默认参数(CLI 遇到重复参数会报错)。"""
    keys = {e.split("=", 1)[0] for e in extra}
    cmd = [
        config.motion_node(), str(caption_layer.REMOTION_DIR / caption_layer._CLI), "render",
        "src/index.jsx", "Edit", out.as_posix(),
        # 输出标准范围 yuv420p + bt709:默认的 yuvj420p 全范围在平台转码时常被当成标准范围,
        # 画面发灰 / 暗部死黑
        "--codec=h264", "--muted", "--image-format=jpeg", "--pixel-format=yuv420p",
        "--color-space=bt709", *quality,
        f"--public-dir={public.as_posix()}",
        f"--props={props_path.as_posix()}", f"--browser-executable={caption_layer.browser()}",
        f"--concurrency={concurrency()}", *([f"--gl={gl()}"] if use_gl and gl() else []),
        "--timeout=90000", "--log=error", "--overwrite",
    ]
    return [a for a in cmd if a.split("=", 1)[0] not in keys] + list(extra)


STATS_FILE = "render_stats.json"


def _record(work: Path, stage: str, **fields: Any) -> None:
    """分段耗时(阶段 0 基线):`_edit/render_stats.json` 里每段一条,同名段后写的覆盖前面的。
    只是测量,写失败不影响出片。"""
    path = work / STATS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        data = {}
    data[stage] = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in fields.items()}
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    log.info("edit-v2 %s:%s", stage, data[stage])


def read_stats(work: Path) -> dict[str, Any]:
    try:
        return json.loads((work / STATS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _drop_stale(work: Path, prefix: str, keep: Path) -> None:
    """同一档画质只留最新的一份(换一刀 / 重合成每次都是新哈希,旧的几百 MB 留着没用)。"""
    for f in work.glob(f"{prefix}_*.mp4"):
        if f != keep and ".part" not in f.name:  # 正在渲的临时文件不动
            f.unlink(missing_ok=True)


def render_video(tl: Timeline, work: Path, *, preview: bool = False) -> Path:
    """Remotion 渲出静音 h264,按内容哈希缓存。失败抛 EditRenderError。
    `preview`:门禁 B 审片用的半尺寸快编码版(和成片分开缓存)。"""
    ok, why = caption_layer.available()
    if not ok:
        raise EditRenderError(why)
    prefix, quality = _quality(preview)
    t0 = time.perf_counter()
    props = stage_media(tl, work / "public")
    staged = time.perf_counter() - t0
    key = hashlib.sha1(json.dumps([EDIT_VERSION, source_digest(), props, quality], sort_keys=True,
                                  ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    out = work / f"{prefix}_{key}.mp4"
    if out.is_file() and out.stat().st_size > 0:
        _record(work, prefix, stage_s=staged, remotion_s=0.0, cached=True)
        return out
    props_path = work / f"timeline_{key}.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    tmp = work / f"{prefix}_{key}.part.mp4"
    t1 = time.perf_counter()
    used_gl = gl() or "default"
    proc = _run_remotion(remotion_cmd(props_path, tmp, work / "public", quality), tmp)
    if not _rendered(proc, tmp) and gl():
        # GL 后端起不来(远程桌面 / 没显卡 / 驱动问题):退回 Chrome 默认再渲一次
        degrade.note("remotion.gl_fallback",
                     f"--gl={gl()} 渲染失败,退回默认:" + _tail(proc)[-200:])
        used_gl = "default"
        proc = _run_remotion(remotion_cmd(props_path, tmp, work / "public", quality,
                                          use_gl=False), tmp)
    if not _rendered(proc, tmp):
        tmp.unlink(missing_ok=True)
        raise EditRenderError("Remotion 渲染失败:" + _tail(proc)[-500:])
    spent = time.perf_counter() - t1
    os.replace(tmp, out)
    props_path.unlink(missing_ok=True)
    _drop_stale(work, prefix, out)
    frames = round(tl.duration * tl.fps)
    # remotion_s 含 CLI 每次重新打包(webpack)的时间;单独的打包耗时见 verify_remotion_smoke
    _record(work, prefix, stage_s=staged, remotion_s=spent, cached=False, frames=frames,
            fps_rendered=round(frames / spent, 2) if spent > 0 else None,
            concurrency=concurrency(), gl=used_gl)
    return out


def _run_remotion(cmd: list[str], tmp: Path) -> subprocess.CompletedProcess[str]:
    tmp.unlink(missing_ok=True)
    try:
        return subprocess.run(cmd, cwd=caption_layer.REMOTION_DIR,
                              env=caption_layer._env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=RENDER_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        tmp.unlink(missing_ok=True)
        raise EditRenderError(f"Remotion 调用失败:{exc}") from exc


def _rendered(proc: subprocess.CompletedProcess[str], tmp: Path) -> bool:
    return proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0


def _tail(proc: subprocess.CompletedProcess[str]) -> str:
    return proc.stderr or proc.stdout or ""


def mux(video: Path, mix: Path | None, dest: Path, seconds: float) -> None:
    """画面 + 混好的音轨合流(视频流直接拷贝)。"""
    args = ["-y", "-v", "error", "-i", str(video)]
    if mix:
        args += ["-i", str(mix), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]
    args += ["-c:v", "copy", "-t", f"{seconds:.3f}", "-movflags", "+faststart", str(dest)]
    proc = render_mod._run(args, timeout=900)
    if proc.returncode != 0 or not dest.is_file():
        raise EditRenderError("合流失败:" + (proc.stderr or "")[-300:])


def compose(project_id: str, tl: Timeline, *, narration_path: Path | None,
            bgm_path: Path | None, sfx_path: Path | None,
            output_name: str) -> render_mod.RenderResult:
    project_dir = config.project_dir(project_id)
    work = project_dir / "_edit"
    work.mkdir(parents=True, exist_ok=True)
    warnings = list(tl.notes)
    if font_file() is None:
        # 系统里的粗黑体各机器不一样,成片字幕 / 大字的字重和字宽跟着变
        warnings.append("没有剪辑字体(python scripts/fetch_fonts.py),字幕用了系统字体")
        degrade.note("edit_v2.font", "没有 EDIT_V2_FONT_FILE / data/fonts 字体,用系统字体",
                     project_id=project_id)
    t0 = time.perf_counter()
    mix, err = render_mod._mix_audio(narration_path, bgm_path, tl.duration,
                                     project_dir / "_render" / "mix.wav", sfx_path=sfx_path,
                                     pad=True)
    t_mix = time.perf_counter()
    if (narration_path or bgm_path) and not mix:
        raise EditRenderError(f"混音失败:{err}")
    video = render_video(tl, work)
    t_video = time.perf_counter()
    output = project_dir / output_name
    tmp = project_dir / f"{Path(output_name).stem}.part{Path(output_name).suffix}"
    tmp.unlink(missing_ok=True)
    mux(video, mix, tmp, tl.duration)
    t_mux = time.perf_counter()
    if not render_mod._decodes_clean(tmp):
        tmp.unlink(missing_ok=True)
        raise EditRenderError("成片解码有错误")
    if mix:
        problem = render_mod._audio_intact(tmp, tl.duration)
        if problem:
            tmp.unlink(missing_ok=True)
            raise EditRenderError(problem)
    os.replace(tmp, output)
    # 调色中间文件一条片上 G,成片出来就不需要了(再改刀会按需重做)
    grade.prune(work / "public")
    duration = timeline_mod.probe_safe(output, default=0.0)
    t_checks = time.perf_counter()
    if mix:
        warnings.extend(final_qa.inspect(output))
    _record(work, "compose", seconds=tl.duration, mix_s=t_mix - t0, video_s=t_video - t_mix,
            mux_s=t_mux - t_video, checks_s=t_checks - t_mux,
            qa_s=time.perf_counter() - t_checks, total_s=time.perf_counter() - t0)
    return render_mod.RenderResult(ok=True, output_path=output, duration=duration,
                                   warnings=warnings, log="edit-v2")


def preview(project_id: str, tl: Timeline, *, narration_path: Path | None,
            bgm_path: Path | None, sfx_path: Path | None, output_name: str) -> Path:
    """门禁 B 审片预览:半尺寸快编码 + 同一套混音,写到项目目录的 `output_name`。

    混音放 `_edit/`(`_render/` 在成片合成时整个清掉);不做成片的 final_qa,只查能不能解码。"""
    project_dir = config.project_dir(project_id)
    work = project_dir / "_edit"
    work.mkdir(parents=True, exist_ok=True)
    mix, err = render_mod._mix_audio(narration_path, bgm_path, tl.duration,
                                     work / "preview_mix.wav", sfx_path=sfx_path, pad=True)
    if (narration_path or bgm_path) and not mix:
        raise EditRenderError(f"混音失败:{err}")
    video = render_video(tl, work, preview=True)
    output = project_dir / output_name
    tmp = project_dir / f"{Path(output_name).stem}.part{Path(output_name).suffix}"
    tmp.unlink(missing_ok=True)
    mux(video, mix, tmp, tl.duration)
    if not render_mod._decodes_clean(tmp):
        tmp.unlink(missing_ok=True)
        raise EditRenderError("预览解码有错误")
    os.replace(tmp, output)
    return output
