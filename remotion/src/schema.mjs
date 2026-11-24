// 整片合成(Edit)的 props 结构:和 app/pipeline/edit/edl.py 的 Timeline.to_props()
// + render.stage_media 加的字段对齐。挂在 <Composition schema>,Studio 里能按字段改 props;
// 渲染前 Remotion 也按它校验,所以只约束组件真读的字段,其余一律放行(looseObject),
// 老时间线(多出的 notes / plan / 已退役的 chapter / keyword 叠加层)照样能渲。
// tests/test_remotion_schema.py 用 scripts/check-props.mjs 拿 Python 产出的样例校验它。
import { z } from "zod";

const sec = z.number().nonnegative();

export const clipSchema = z.looseObject({
  start: sec,
  dur: sec,
  kind: z.enum(["video", "still", "beat"]),
  src: z.string(),
  src_in: sec.optional(),
  motion: z.string().optional(),
  transition: z.string().optional(),
  crop_edge: z.number().min(0).max(0.5).optional(),
  crop_bottom: z.number().min(0).max(0.5).optional(),
  // 竖屏重构图(render._reframe / _lock):主体位置、平移终点、铺法、宽高比、模糊底图
  focus: z.number().nullable().optional(),
  focus_to: z.number().nullable().optional(),
  fit: z.enum(["cover", "blur"]).optional(),
  ar: z.number().positive().optional(),
  backdrop: z.string().optional(),
});

export const overlaySchema = z.looseObject({
  start: sec,
  dur: sec,
  // hook / headline / stat / card / chapter_card;不认识的类型 Edit.jsx 跳过不画
  type: z.string(),
  props: z.record(z.string(), z.any()).optional(),
});

export const captionSchema = z.looseObject({
  start: sec,
  end: sec,
  words: z.array(z.looseObject({ text: z.string(), start: sec.optional(), hot: z.boolean().optional() })),
  // 逐字点亮:每个字念出的秒数(相对本条 start),caption_layer.build_layer(chars=True)
  ct: z.array(sec).optional(),
});

export const editSchema = z.looseObject({
  width: z.number().int().positive(),
  height: z.number().int().positive(),
  fps: z.number().int().positive(),
  duration: z.number().positive(),
  title: z.string().optional(),
  accent: z.string().optional(),
  font: z.string().optional(),
  clips: z.array(clipSchema),
  overlays: z.array(overlaySchema),
  captions: z.array(captionSchema),
  chapters: z.array(z.looseObject({ name: z.string().optional(), start: sec, end: sec })).optional(),
  theme: z.record(z.string(), z.any()).optional(),
});
