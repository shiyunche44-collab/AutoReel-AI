// 剪辑 v2 主合成:读 app/pipeline/edit/edl.py 产出的时间线,一次合成整片(静音视频,混音另走 ffmpeg)。
//
// 剪辑重构阶段 1 起这是唯一的合成器,包装只有一套(博主风,对标抖音头部说车号):
//   满屏实拍 + 暗角;左上角粗斜体大字、压暗实拍上的大数字(edit/Headline.jsx),
//   整屏纸面 / 深色图表(edit/Charts.jsx),换章 1 秒章节卡(edit/ChapterCard.jsx),
//   白字无底字幕(edit/Captions.jsx);换章 whip 带水平动态模糊、方向交替。
//   调色不在这里:render.stage_media 预裁素材时用 ffmpeg 套 LUT。
//   概念动画 / 机构画面 / 逐拍兜底卡(kind=beat)是裸画面,标题、章节、字幕都由这里叠。
//
// 竖屏版面(剪辑重构阶段 2,对标头部说车号):画面铺满整屏,字按区压在画面上
//   标题区   开场钩子 / 关键句 / 章节卡(都不常驻)
//   数据区   大数字玻璃卡
//   字幕区   下 1/3,底部约 18% 和右侧 12% 留给平台的文案与按钮
//   实拍按主体跟随裁成 9:16(clip.focus → clip.focus_to 缓慢平移);车太宽装不下的
//   刀(clip.fit = "blur")整幅放中间、同一画面模糊铺底
// 横屏:素材带即全屏。
import React, { useMemo } from "react";
import { AbsoluteFill, Sequence, useVideoConfig } from "remotion";
import { YELLOW } from "./edit/theme.js";
import { BandClip, WHIP, grid, useEmbeddedFont } from "./edit/Media.jsx";
import { BigStat, CHook, Headline } from "./edit/Headline.jsx";
import { Chart } from "./edit/Charts.jsx";
import { ChapterCard } from "./edit/ChapterCard.jsx";
import { CleanCue } from "./edit/Captions.jsx";

const OVERLAYS = { hook: CHook, headline: Headline, stat: BigStat, card: Chart, chapter_card: ChapterCard };

// 换章 whip 的方向按次序左右交替;前一刀(紧挨着的)最后几帧跟着甩出去
export const whipPlan = (clips) => {
  let n = 0;
  const out = clips.map((c) => ({ ...c }));
  out.forEach((c, i) => {
    if (c.transition !== "whip") return;
    c.whipDir = n % 2 ? -1 : 1;
    n += 1;
    const prev = out[i - 1];
    if (prev && Math.abs(prev.start + prev.dur - c.start) < 0.05) {
      prev.exit = "whip";
      prev.exitDir = c.whipDir;
    }
  });
  return out;
};

// 暗角:压一点四角,人眼往中间走,也让白字更跳
const Vignette = () => (
  <AbsoluteFill style={{ background:
    "radial-gradient(ellipse 85% 80% at 50% 48%,rgba(0,0,0,0) 55%,rgba(0,0,0,.34) 100%)" }} />
);

// ---------------------------------------------------------------- 整片
export const Edit = (props) => {
  const { fps, width, height } = useVideoConfig();
  const g = grid(width, height);
  const theme = props.theme || {};
  const accent = theme.accent || props.accent || "#FF5A1F";
  // 时间线在整次渲染里不变:换章方向和叠加层的延后只算一次,不随帧重算
  const clips = useMemo(() => whipPlan(props.clips || []), [props.clips]);
  const seq = (start, dur) => ({ from: Math.round(start * fps), durationInFrames: Math.max(1, Math.round(dur * fps)) });
  const box = { w: width, h: g.band.height };
  const band = { ...g.band, w: width, land: !g.portrait, unit: g.unit, safe: g.safe };
  // 和换章 whip 同时开始的叠加层(章节卡、章节首拍的大数字 / 图表)等素材甩到位再出
  const whips = useMemo(() => clips.filter((c) => c.transition === "whip").map((c) => c.start), [clips]);
  const lead = (o) => (whips.some((s) => Math.abs(s - o.start) < 0.08) ? Math.min(WHIP / 2, o.dur / 4) : 0);
  useEmbeddedFont(props.font);

  return (
    <AbsoluteFill style={{ background: "#0b0d10" }}>
      <AbsoluteFill style={{ overflow: "hidden" }}>
        {clips.filter((c) => c.kind !== "beat").map((c, i) => (
          <Sequence key={`c${i}`} {...seq(c.start, c.dur)}>
            <BandClip clip={c} fps={fps} box={box} width={width} />
          </Sequence>
        ))}
      </AbsoluteFill>
      <Vignette />
      {(props.overlays || []).map((o, i) => {
        const C = OVERLAYS[o.type];
        return C ? (
          <Sequence key={`o${i}`} {...seq(o.start + lead(o), o.dur - lead(o))}>
            <C o={{ ...o, dur: o.dur - lead(o) }} accent={accent} fps={fps} band={band} theme={theme} />
          </Sequence>
        ) : null;
      })}
      {clips.filter((c) => c.kind === "beat").map((c, i) => (
        <Sequence key={`b${i}`} {...seq(c.start, c.dur)}>
          <BandClip clip={{ ...c, motion: "none" }} fps={fps} width={width} />
        </Sequence>
      ))}
      <AbsoluteFill>
        {(props.captions || []).map((c, i) => {
          // 每条字幕一个 Sequence(不在场的不参与渲染)。起点取 ceil:和"now >= start 才出"同一帧;
          // 起点取整的零头交还给 CleanCue 的 start,淡入的 t 和放在整片时间轴上一样
          const from = Math.ceil(c.start * fps - 1e-6);
          const to = Math.ceil(c.end * fps - 1e-6);
          if (to <= from) return null;
          return (
            <Sequence key={`s${i}`} from={from} durationInFrames={to - from} layout="none">
              <CleanCue cue={{ ...c, start: c.start - from / fps }} bottom={g.capBottom}
                size={g.portrait ? 0.075 : 0.065} maxW={g.portrait ? g.safe.right - g.safe.left : 0.9}
                hot={YELLOW} />
            </Sequence>
          );
        })}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
