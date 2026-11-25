// 字幕:大号白字、细描边 + 柔和阴影、不带底框(对标头部说车号);数字 / 型号换强调色,不做花字动效。
// 字号 = 短边 × size(竖屏 0.075 ≈ 80px);字幕底边离画面底 bottom(竖屏 20%,让出抖音底部文案区)。
// maxW 是可用宽度占画宽的比例:竖屏右侧 12% 是点赞评论按钮,字幕在左 6%–88% 之间居中。
// 逐字点亮(EDIT_V2_KARAOKE,cue 带 ct = 每个字念出的秒数):没念到的字半透明白,念到就亮成实色,
// 描边和阴影不变;没量过逐字时刻的句子不带 ct,整条照常白字。
import React from "react";
import { interpolateColors, useCurrentFrame, useVideoConfig } from "remotion";
import { FONT, clamp01, fitSize, hotSpans } from "./theme.js";

// 念到前 LEAD 秒开始亮、LIT 秒亮满(提前一点:人眼读字比耳朵听到快)
const LEAD = 0.04;
const LIT = 0.1;
const DIM = 0.55;

const rgba = (hex, a) => {
  const n = parseInt(String(hex).replace("#", ""), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};

const KaraokeText = ({ text, ct, t, hot }) => {
  const chars = [...text];
  const hotAt = new Array(chars.length).fill(false);
  // 数字 / 型号整块一起亮(按它第一个字的时刻),不出现"15 亮了 00 还暗着"
  const at = [...ct];
  let i = 0;
  for (const s of hotSpans(text)) {
    const n = [...s.t].length;
    if (s.hot) {
      hotAt.fill(Boolean(hot), i, i + n);
      at.fill(ct[i], i, i + n);
    }
    i += n;
  }
  return chars.map((ch, i) => {
    const full = hotAt[i] ? rgba(hot, 1) : "rgba(255,255,255,1)";
    // 没念到的数字也是半透明白(暗黄发脏),念到才亮成强调色:数字踩着旁白跳出来
    const dim = `rgba(255,255,255,${DIM})`;
    const k = clamp01((t - at[i] + LEAD) / LIT);
    return <span key={i} style={{ color: interpolateColors(k, [0, 1], [dim, full]) }}>{ch}</span>;
  });
};

export const CleanCue = ({ cue, bottom = 0.075, size: rel = 0.065, maxW = 0.9, hot = null }) => {
  const frame = useCurrentFrame();
  const { fps, width, height } = useVideoConfig();
  const t = frame / fps - cue.start;
  const text = (cue.words || []).map((w) => w.text).join("") || cue.text || "";
  // 字间距(每字 0.02em)和描边也占宽度:不算进去,11 字的句子在竖屏会把最后一个字挤到第二行
  const fs = fitSize(text, Math.round(Math.min(width, height) * rel), width * maxW,
    [...text].length * 0.02 + 0.2);
  const side = maxW >= 0.9 ? "5%" : "6%";
  return (
    <div style={{
      position: "absolute", left: side, width: `${maxW * 100}%`, bottom: `${bottom * 100}%`, textAlign: "center",
      fontFamily: FONT, fontWeight: 900, fontSize: fs, lineHeight: 1.2, color: "#fff", letterSpacing: fs * 0.02,
      WebkitTextStroke: `${Math.max(2, Math.round(fs * 0.045))}px rgba(0,0,0,.85)`, paintOrder: "stroke fill",
      textShadow: `0 ${Math.round(fs * 0.05)}px ${Math.round(fs * 0.16)}px rgba(0,0,0,.6)`,
      opacity: clamp01(t / 0.07),
    }}>
      {Array.isArray(cue.ct) && cue.ct.length === [...text].length
        ? <KaraokeText text={text} ct={cue.ct} t={t} hot={hot} />
        : hot ? hotSpans(text).map((s, k) => <span key={k} style={{ color: s.hot ? hot : undefined }}>{s.t}</span>) : text}
    </div>
  );
};
