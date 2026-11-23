---
name: storyboard
description: AutoReel 分镜。负责逐拍定版式（broll/panel/highlight/hook/card/stat/concept）、填叠字数据，以及门禁 A 改分镜。适用于 step 停在 purpose 为 pipeline.explainer.* 的请求，或者门禁 A 要改分镜的时候。
---

# storyboard：分镜

## 回答分镜请求（`pipeline.explainer.build_beats`）
一段稿子对应一拍。你要定每拍的版式，并填上叠加层的数据。提示词里列了每拍的"可选版式"和"可用事实"，选择范围就在这些里面。
- **叠字上的数字只能来自"可用事实"**，`fact_id` 要填，`values` 要和事实原文逐字一致，单位也一样。核对不过的拍会**被静默降成 broll**，所以写错的代价是这一拍白做。
- **对比卡**：每行只引用一条事实，而且这条事实里要同时写着两台车的取值。找不到这样的事实，就别做对比卡。
- **节奏**（成片只有一套「博主风」包装，实拍优先）：
  - 大多数拍选 broll，让实拍撑场；提示词末尾的"轻包装"一段优先于 broll 上限。节奏检查按刀数算变化，不按 broll 拍数拦。
  - 不用 panel；highlight 和 stat 只给最关键的判断和数字，全片隔很久才出现一次（剪辑时大字之间至少隔 6 秒，挨得近的会被丢掉）。
  - 不要连续两拍 stat 或 concept，card 不要连续 3 拍以上。
  - 概念动画 / 机构画面连着上屏不超过约 6 秒：剪辑会在分句开口自动切出约 2 秒实拍再切回（`edit check` 超限报 `long_non_footage`）。讲原理的段落别排成一长串 concept / mech，中间穿插能对上旁白的实拍拍（部件特写、驾驶画面），切出去的那半句也要说得出能拍到的东西。
  - card / concept / mech 拍出的是**裸画面**，标题、大字、字幕都由 Remotion 叠加，分镜里不用为它们另写标题。
- **concept**：只用在讲看不见的东西时，比如电池、补能、加速、感知、芯片、尺寸。全片 3–6 拍，`scene` 只能从提示词列出的模版里选。（P2 之后可以由你现写场景，见 motion skill。）
- **keywords**：每行 12 字以内，里面的型号和数字必须在这一拍的旁白或事实里出现过。
- `view` 决定从素材池取外观、内饰还是行驶画面：讲座舱给 interior，讲尺寸和驾驶给 exterior 或 driving。
- 交之前在脑子里过一遍：从头到尾看下来，版式有没有穿插开？数字有没有都上屏？
- **开场参考对标**：动笔前跑一次 `python -m app.cli team bench shots`，看近期对标爆款前 3 秒每一秒的五维拆解（主体 / 动作 / 场景与叠加层 / 景别 / 机位），以及第一帧各取值的占比。借的是镜头语言，比如先上特写还是全景、要不要一进来就压大字。不要照搬对方的字和数字，叠字上的数字照样只能来自"可用事实"。`n` 是 0 说明还没拆出来，跳过这一步。

## 关键词拍（`pipeline.explainer.planning_b.add_keyword_beats`）
请求要的是 `items`：给指定的几拍挑最该上屏的词。规则同上，词必须在旁白或事实里出现过。

## 门禁 A 改分镜
```bash
python -m app.cli shots <pid>                    # 现在的分镜(ShotSpec 数组)
python -m app.cli shots-put <pid> shots.json     # 整组写回
```
写回时会按同一套规则核对。改分镜前先把稿子改定，分镜依附在稿子上。
