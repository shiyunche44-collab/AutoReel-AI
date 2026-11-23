// 素材带里的一刀:运镜(缓推 / 慢推)、转场、主体对准、嵌入字体。
import React, { useEffect, useState } from "react";
import {
  AbsoluteFill, Img, OffthreadVideo, staticFile, useCurrentFrame,
  continueRender, delayRender,
} from "remotion";
import { clamp01, ease, easeInOut, src } from "./theme.js";

// 版面网格。竖屏(剪辑重构阶段 2)画面铺满整屏,和 app/pipeline/aspect.py 的 PORTRAIT_ZONES 同一套:
//   title 9–30% 标题区(钩子 / 关键句 / 章节卡)、data 48–70% 数据区、字幕底边在 80%,
//   底部 18% 和右侧 12% 是平台的文案与按钮,字不放那里(safe 是相对宽度的左右边界)。
// unit 是叠加层字号的基准长度:横屏 = 画面高;竖屏取原来素材带的高度(宽 × 0.82),字号不跟着整屏变大。
export const grid = (w, h) => {
  if (w >= h) return { band: { top: 0, height: h }, portrait: false, unit: h, capBottom: 0.1,
    safe: { left: 0.05, right: 0.95 } };
  return {
    band: { top: 0, height: h },
    portrait: true,
    unit: w * 0.82,
    title: { top: h * 0.09, height: h * 0.21 },
    data: { top: h * 0.48, height: h * 0.22 },
    capBottom: 0.2,
    safe: { left: 0.06, right: 0.88 },
  };
};

// 嵌入字体:FontFace 加载完才放行出帧,避免前几帧用了回退字体
export const useEmbeddedFont = (file) => {
  const [handle] = useState(() => (file ? delayRender("edit-font") : null));
  useEffect(() => {
    if (!file) return;
    const face = new FontFace("EditFont", `url(${staticFile(file)})`);
    face.load().then((f) => { document.fonts.add(f); continueRender(handle); })
      .catch(() => continueRender(handle));
  }, [file, handle]);
};

// 运镜:视频 ≤3% 缓推(drift)、静图朝主体慢推(push_slow),缓动。
// 老时间线里的 push / pull / pan_* 一律按 drift 画(edit_timeline.json 重合成时会遇到)
export const motionTransform = (motion, p) => {
  switch (motion) {
    case "push": case "pull": case "pan_l": case "pan_r":
    case "drift": return `scale(${1 + 0.03 * easeInOut(p)})`;
    case "push_slow": return `scale(${1.03 + 0.09 * easeInOut(p)})`;
    default: return "none";
  }
};

// ------------------------------------------------------------------ 转场
// 换章 whip:前一刀最后 WHIP/2 秒带水平动态模糊甩出去,后一刀前 WHIP/2 秒甩进来,
// 方向按换章次序交替;模糊用 SVG 的单向高斯(CSS blur 只能各向同性)
export const WHIP = 0.24;
const WHIP_SHIFT = 9; // %:位移不大,主要靠模糊;放大 1.2 盖住边
const ZOOM_IN = 0.26;

// 运镜之外的转场位移:返回 { style, blur };blur 是这一帧的水平模糊像素(0 = 不用滤镜)
const transitionMove = (clip, t, dur, width) => {
  const half = WHIP / 2;
  const maxBlur = width * 0.045;
  if (clip.transition === "whip" && t < half) {
    const k = 1 - easeInOut(clamp01(t / half)); // 1 → 0
    const dir = clip.whipDir || 1;
    return { style: { transform: `translateX(${dir * k * WHIP_SHIFT}%) scale(${1 + 0.2 * k})` },
      blur: maxBlur * k };
  }
  if (clip.exit === "whip" && dur - t < half) {
    const k = easeInOut(clamp01(1 - (dur - t) / half)); // 0 → 1
    const dir = clip.exitDir || 1;
    return { style: { transform: `translateX(${-dir * k * WHIP_SHIFT}%) scale(${1 + 0.2 * k})` },
      blur: maxBlur * k };
  }
  if (clip.transition === "zoom" && t < ZOOM_IN) {
    const k = 1 - ease(clamp01(t / ZOOM_IN));
    return { style: { transform: `scale(${1 + 0.14 * k})`, filter: `blur(${(k * 10).toFixed(1)}px)` },
      blur: 0 };
  }
  return { style: {}, blur: 0 };
};

// 主体在原片的水平位置 fx → object-position 百分比:让主体尽量落在框的正中。
// cover 时原片按高度撑满,横向多出 (sw - bw);窗口左边 = p × 多出的部分
export const objectX = (fx, srcAR, box) => {
  if (fx == null || !box) return 0.5;
  const sw = box.h * (srcAR || 16 / 9);
  if (sw <= box.w + 1) return 0.5;
  return Math.min(1, Math.max(0, (fx * sw - box.w / 2) / (sw - box.w)));
};

// 主体跟随:focus → focus_to 在整刀里缓动平移(Python 端按主体左右跨度算好,幅度有上限)
export const focusAt = (clip, p) => {
  if (clip.focus == null) return null;
  if (clip.focus_to == null) return clip.focus;
  return clip.focus + (clip.focus_to - clip.focus) * easeInOut(p);
};

export const Media = ({ clip, fps, cover = true, box = null }) => {
  const frame = useCurrentFrame();
  const total = Math.max(1, Math.round(clip.dur * fps));
  const p = Math.min(1, frame / total);
  if (clip.fit === "blur" && box) return <BlurFit clip={clip} p={p} fps={fps} />;
  // 去角标 / 去烧录字幕:四边收 crop_edge,底部再裁 crop_bottom
  const crop = 1 / Math.max(0.5, 1 - 2 * (clip.crop_edge || 0) - (clip.crop_bottom || 0));
  const shiftY = (clip.crop_bottom || 0) * 50;
  // 自动重构图:裁切窗口和推拉中心都对准主体(focus 由 Python 按边缘能量算出,缺省居中)
  const fx = `${(objectX(focusAt(clip, p), clip.ar, box) * 100).toFixed(1)}%`;
  const style = {
    width: "100%", height: "100%", objectFit: cover ? "cover" : "contain",
    objectPosition: `${fx} 50%`, transformOrigin: `${fx} 50%`,
    transform: `${motionTransform(clip.motion, p)} scale(${crop}) translateY(-${shiftY}%)`,
  };
  if (clip.kind === "still") return <Img src={src(clip.src)} style={style} />;
  return (
    <OffthreadVideo src={src(clip.src)} muted startFrom={Math.round((clip.src_in || 0) * fps)}
      style={style} />
  );
};

// 车太宽、裁成 9:16 装不下(Python 端判的 fit = "blur"):整幅放在略高于正中,同一画面模糊压暗铺底。
// 是兜底:取材阶段优先换一刀,真用上了 Python 端记 degrade(reframe.blur_fill)
const BlurFit = ({ clip, p, fps }) => {
  const crop = 1 / Math.max(0.5, 1 - 2 * (clip.crop_edge || 0) - (clip.crop_bottom || 0));
  const fg = {
    width: "100%", height: "100%", objectFit: "contain", objectPosition: "50% 42%",
    transformOrigin: "50% 42%", transform: `${motionTransform(clip.motion, p)} scale(${crop})`,
  };
  const media = clip.kind === "still"
    ? <Img src={src(clip.src)} style={fg} />
    : <OffthreadVideo src={src(clip.src)} muted startFrom={Math.round((clip.src_in || 0) * fps)} style={fg} />;
  return (
    <AbsoluteFill>
      {clip.backdrop && (
        <Img src={src(clip.backdrop)} style={{ position: "absolute", width: "100%", height: "100%",
          objectFit: "cover", transform: "scale(1.12)" }} />
      )}
      <AbsoluteFill style={{ background: "rgba(0,0,0,.28)" }} />
      <AbsoluteFill style={{ overflow: "hidden" }}>{media}</AbsoluteFill>
    </AbsoluteFill>
  );
};

// 首刀的 flash 不画白闪(第 0 帧整张白,信息流首帧 / 自动截图像坏片),按硬切处理
export const BandClip = ({ clip, fps, box = null, width = 1920 }) => {
  const frame = useCurrentFrame();
  const t = frame / fps;
  const mv = transitionMove(clip, t, clip.dur, width);
  const fid = `whip-${Math.round(clip.start * 1000)}`;
  const blur = mv.blur > 0.5;
  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      {blur && (
        <svg width="0" height="0" style={{ position: "absolute" }}>
          <filter id={fid} x="-10%" y="0" width="120%" height="100%">
            <feGaussianBlur stdDeviation={`${mv.blur.toFixed(1)} 0`} />
          </filter>
        </svg>
      )}
      <AbsoluteFill style={{ ...mv.style, ...(blur ? { filter: `url(#${fid})` } : {}) }}>
        <Media clip={clip} fps={fps} box={box} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
