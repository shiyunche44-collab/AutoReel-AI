// 竖屏顶部标题带 + 章节进度(竖屏三段式版面的上段;剪辑重构阶段 2 改全屏铺满时退役)。
import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { FONT, YELLOW, hotSpans, splitTitle, strokeText } from "./theme.js";

// ---------------------------------------------------------------- 顶部标题带 + 章节进度
export const TitleBar = ({ title, chapters, duration, accent, box, width }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const now = frame / fps;
  const maxSize = box.height * 0.36;
  // 一行时字号能到最大字号的七成以上就不拆行
  const perLine = Math.max(6, Math.floor((width * 0.9) / (maxSize * 0.7)));
  const lines = splitTitle(title, perLine);
  const longest = Math.max(...lines.map((l) => l.length), 1);
  const size = Math.round(Math.min(maxSize, (width * 0.9) / longest, lines.length > 1 ? box.height * 0.33 : maxSize));
  return (
    <div style={{ position: "absolute", top: box.top, height: box.height, left: "5%", right: "5%",
      display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center" }}>
      {lines.map((line, i) => (
        <div key={i} style={{ fontFamily: FONT, fontWeight: 900, fontSize: size, color: "#fff", lineHeight: 1.18,
          textAlign: "center", whiteSpace: "nowrap", ...strokeText(size, 0.07) }}>
          {hotSpans(line).map((s, k) => <span key={k} style={{ color: s.hot ? YELLOW : undefined }}>{s.t}</span>)}
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, marginTop: size * 0.32, width: "100%" }}>
        {chapters.map((c, i) => {
          const p = Math.max(0, Math.min(1, (now - c.start) / Math.max(0.01, c.end - c.start)));
          return (
            <div key={i} style={{ flex: (c.end - c.start) / duration, height: 10, borderRadius: 5,
              background: "rgba(255,255,255,.28)", overflow: "hidden" }}>
              <div style={{ width: `${p * 100}%`, height: "100%", background: accent }} />
            </div>
          );
        })}
      </div>
    </div>
  );
};
