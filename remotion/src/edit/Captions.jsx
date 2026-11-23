// 字幕:大号白字、细描边 + 柔和阴影、不带底框(对标头部说车号);数字 / 型号换强调色,不做花字动效。
// 字号 = 短边 × size(竖屏 0.075 ≈ 80px);字幕底边离画面底 bottom(竖屏 20%,让出抖音底部文案区)。
// maxW 是可用宽度占画宽的比例:竖屏右侧 12% 是点赞评论按钮,字幕在左 6%–88% 之间居中。
import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { FONT, clamp01, fitSize, hotSpans } from "./theme.js";

export const CleanCue = ({ cue, bottom = 0.075, size: rel = 0.065, maxW = 0.9, hot = null }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const t = frame / fps - cue.start;
  const text = (cue.words || []).map((w) => w.text).join("") || cue.text || "";
  const fs = fitSize(text, Math.round(Math.min(width, height) * rel), width * maxW);
  const side = maxW >= 0.9 ? "5%" : "6%";
  return (
    <div style={{
      position: "absolute", left: side, width: `${maxW * 100}%`, bottom: `${bottom * 100}%`, textAlign: "center",
      fontFamily: FONT, fontWeight: 900, fontSize: fs, lineHeight: 1.2, color: "#fff", letterSpacing: fs * 0.02,
      WebkitTextStroke: `${Math.max(2, Math.round(fs * 0.045))}px rgba(0,0,0,.85)`, paintOrder: "stroke fill",
      textShadow: `0 ${Math.round(fs * 0.05)}px ${Math.round(fs * 0.16)}px rgba(0,0,0,.6)`,
      opacity: clamp01(t / 0.07),
    }}>
      {hot ? hotSpans(text).map((s, k) => <span key={k} style={{ color: s.hot ? hot : undefined }}>{s.t}</span>) : text}
    </div>
  );
};
