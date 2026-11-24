# Remotion 优化阶段 3:画面质感(2026-11-24)

## 逐字点亮字幕(默认开,`EDIT_V2_KARAOKE=0` 关)

- 数据:旁白配音后 `word_timing` 已经量出每个字念出的时刻(`cue.char_t`,两条基准片覆盖
  22/24、30/34 句)。`caption_layer.build_layer(chars=True)` 给切好的每条字幕带 `ct`(相对这一条
  `start` 的逐字秒数);没量过的句子不带,画面上整条照常白字,不按字数比例瞎估。
- 画面(`remotion/src/edit/Captions.jsx`):没念到的字 55% 白,念到前 0.04 秒开始、0.1 秒亮成实色;
  描边、阴影、字号、位置都不变。数字 / 型号(HOT)整块一起亮,亮的时候直接变强调黄——数字踩着旁白跳出来。
- 开关只影响 props。用户看过 A/B 后定为默认开:之后重新合成的片会带逐字时刻(props 变了,渲染缓存自然失效);
  已经出好的成片不受影响。
- 没用 `@remotion/captions` 的 `createTikTokStyleCaptions`:它按空格分词翻页,中文没有空格;我们的字幕
  本来就按标点 / 字数切好了,只缺逐字时刻,`char_t` 直接给。

A/B 对比(左:现在;右:开关打开,每条字幕取念到 30% / 60% 两个时刻):
`remotion_s3/karaoke_portrait.jpg`、`remotion_s3/karaoke_landscape.jpg`。

试色记录:第一版没念到的字 42% 白、没念到的数字暗黄,压在浅色路面上发灰、暗黄发脏,改成现在这版。

## 评估后不做的

- **`@remotion/transitions` 换掉换章 whip**:`TransitionSeries` 的转场要两刀重叠、总长缩短,
  刀口会和旁白错开;内置的 slide / wipe / fade 也没有单向动态模糊。现在的 whip 在各自那一刀里做,
  不重叠,保留。
- **缓动收拢**:`theme.js` 早就只有 `ease` / `easeInOut` 两条贝塞尔,弹簧都走 `popIn`,组件里只有
  6 组 damping/stiffness;硬并成几档会改动画手感,收益只是少几个数字,不做。
- **`fitSize` 换 `measureText`**:`Captions.jsx` 的 `fitSize` 改动是另一个会话还没提交的,
  等它提交后再换,不覆盖。
