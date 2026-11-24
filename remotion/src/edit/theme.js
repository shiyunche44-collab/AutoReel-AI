// 剪辑 v2 共用的字体、描边、字宽估算、数字拆分等小工具。
import { Easing, interpolate, spring, staticFile } from "remotion";

// EditFont = EDIT_V2_FONT_FILE 指定的字体(合成时嵌入);没配就按顺序找系统里的粗黑体
export const FONT = '"EditFont","Noto Sans SC Black","Source Han Sans SC Heavy","Source Han Sans CN Heavy",'
  + '"Microsoft YaHei UI","Microsoft YaHei","PingFang SC","WenQuanYi Zen Hei",sans-serif';
export const YELLOW = "#FFE14D";

// ---- 动画曲线和时长:组件里只引用这里的名字,不再各写各的数(节奏统一,要调只改这里)
// 缓动:ease = 快出慢停(入场、滚数、拉线);easeInOut = 两头慢(运镜、甩镜)
export const ease = Easing.bezier(0.16, 1, 0.3, 1);
export const easeInOut = Easing.bezier(0.45, 0, 0.55, 1);
// 弹簧:snap = 砸 / 弹出,有明显回弹(钩子、关键句);pop = 元素入场,轻微回弹(卡片行、眉题、大数字);
// soft = 不回弹(压暗底色)
export const SPRING = {
  snap: { damping: 12, stiffness: 220 },
  pop: { damping: 17, stiffness: 190 },
  soft: { damping: 20, stiffness: 160 },
};
// 时长(秒):in / out = 叠加层整体进出场;slam = 钩子第一行砸下;stagger = 多行依次出的间隔;
// roll = 数字滚到位;grow = 柱子 / 进度条长满;rule = 细线拉开;fade = 小字淡入,晚 fadeAt 出
export const DUR = {
  in: 0.25, out: 0.22, slam: 0.18, stagger: 0.1,
  roll: 0.7, grow: 0.6, rule: 0.4, fade: 0.3, fadeAt: 0.5,
};
export const clamp01 = (x) => Math.max(0, Math.min(1, x));

export const src = (s) => (/^(https?:|data:)/.test(s) ? s : staticFile(s));

// 白字黑描边 + 投影:压在任何画面上都清楚
export const strokeText = (size, w = 0.1, color = "#000") => ({
  WebkitTextStroke: `${Math.max(3, Math.round(size * w))}px ${color}`, paintOrder: "stroke fill",
  textShadow: `0 ${Math.round(size * 0.06)}px ${Math.round(size * 0.12)}px rgba(0,0,0,.55)`,
});

// 估算一行字的宽度(em):汉字 1,英文数字约 0.58
export const textEm = (text) => [...String(text || "")].reduce(
  (n, c) => n + (/[\u0000-ɏ]/.test(c) ? 0.58 : 1), 0);
// 字号上限:这一行在 maxW 像素内放得下(长关键词 / 长标题不出屏)
export const fitSize = (text, size, maxW, extraEm = 0) =>
  Math.max(12, Math.min(size, maxW / Math.max(1, textEm(text) + extraEm)));

// 色块底花字
export const plate = (bg, color, size) => ({
  background: bg, color, padding: "0.06em 0.32em",
  borderRadius: Math.round(size * 0.1), boxDecorationBreak: "clone", WebkitBoxDecorationBreak: "clone",
  boxShadow: `0 ${Math.round(size * 0.08)}px ${Math.round(size * 0.2)}px rgba(0,0,0,.35)`,
});

// 数字 / 英文型号上强调色(只给已经挑好的字上色,不用来挑句子)
export const HOT = /(\d[\d,.]*\s*(?:万元?|公里|km|kWh|秒|马力|匹|英寸|mm|毫米|米|%|倍)?|[A-Za-z][A-Za-z0-9-]*\d[A-Za-z0-9-]*|[A-Z]{2,})/g;
export const hotSpans = (text) => {
  const out = [];
  let pos = 0;
  const t = String(text);
  for (const m of t.matchAll(HOT)) {
    if (m.index > pos) out.push({ t: t.slice(pos, m.index), hot: false });
    out.push({ t: m[0], hot: true });
    pos = m.index + m[0].length;
  }
  if (pos < t.length) out.push({ t: t.slice(pos), hot: false });
  return out;
};

// 标题断成至多两行:一行放得下就不拆;要拆时优先在标点后断,其次离正中最近、
// 且不切开数字 / 型号(HOT 片段)的位置
export const splitTitle = (title, perLine) => {
  const t = String(title || "").trim();
  if (t.length <= perLine) return [t];
  const banned = new Set();
  for (const m of t.matchAll(HOT)) for (let k = m.index + 1; k < m.index + m[0].length; k++) banned.add(k);
  // 英文 / 数字 / 连字符连着的("Model Y"、"DM-i"、"3.23")中间都不断
  const w = (c) => /[A-Za-z0-9.\-]/.test(c || "");
  const inWord = (i) => (w(t[i - 1]) && w(t[i]))
    || (t[i - 1] === " " && w(t[i - 2]) && w(t[i])) || (t[i] === " " && w(t[i - 1]) && w(t[i + 1]));
  const mid = t.length / 2;
  const ok = (i) => !banned.has(i) && !inWord(i) && i > 0 && i < t.length;
  let best = -1;
  for (let i = 1; i < t.length; i++) {
    if (ok(i) && "，,：:？?！!、".includes(t[i - 1]) && Math.abs(i - mid) <= t.length * 0.3
        && (best < 0 || Math.abs(i - mid) < Math.abs(best - mid))) best = i;
  }
  if (best < 0) {
    for (let d = 0; d < t.length; d++) {
      for (const i of [Math.round(mid) - d, Math.round(mid) + d]) if (best < 0 && ok(i)) best = i;
      if (best >= 0) break;
    }
  }
  return [t.slice(0, best).trim(), t.slice(best).trim()];
};

// "620km" → [620, 0 位小数, "", "km"];"1,210匹" → [1210, 0, "", "匹"]
export const splitNumber = (value) => {
  const m = String(value).match(/^([^\d-]*)(-?[\d,]+(?:\.\d+)?)(.*)$/);
  if (!m) return null;
  const num = parseFloat(m[2].replace(/,/g, ""));
  const dec = (m[2].split(".")[1] || "").length;
  return [num, dec, m[1], m[3]];
};

// 数字从 0 滚到目标值(p:0~1);拆不出数字的原样返回
export const countUp = (value, p) => {
  const parts = splitNumber(value);
  if (!parts) return String(value);
  return `${parts[2]}${(parts[0] * clamp01(p)).toFixed(parts[1])}${parts[3]}`;
};

export const popIn = (frame, fps, delay = 0, cfg = SPRING.snap) =>
  spring({ frame: frame - Math.round(delay * fps), fps, config: cfg });

// 进 / 出场:前 inS 秒从 0 到 1,最后 outS 秒回到 0(缓动)
export const inOut = (t, dur, inS = DUR.in, outS = DUR.out) => {
  const a = ease(clamp01(t / inS));
  const b = outS > 0 ? ease(clamp01((dur - t) / outS)) : 1;
  return Math.min(a, b);
};

// 从 at 秒起 d 秒走完的缓动进度(0..1)
export const after = (t, at, d) => ease(clamp01((t - at) / d));
// 小字淡入:晚 DUR.fadeAt 秒、DUR.fade 秒淡完(线性)
export const fadeLate = (t, at) => clamp01((t - at - DUR.fadeAt) / DUR.fade);

export const lerp = (p, a, b) => interpolate(p, [0, 1], [a, b]);
