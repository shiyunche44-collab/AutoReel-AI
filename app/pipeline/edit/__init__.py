"""剪辑 v2:统一时间线(EDL) + Remotion 主合成。设计见 docs/edit-v2.md。

和早先已删的旧合成(每拍先烧成一段 mp4、背景和叠加层一起烧死,再 concat 硬拼)不同:

- 实拍拍不再提前烧死,而是按旁白的**字级时间**在分句处切成 1–3 秒的子镜头,
  每个子镜头按**它那半句在讲什么**单独取材;叠加层、花字字幕、转场、推拉都写进一份
  `timeline.json`,由 Remotion 一次合成。数据卡 / 概念动画 / 机构画面用逐拍渲染的裸画面
(不带标题、章节,见 `explainer.beat_render.render_beat`)。

剪辑重构阶段 1 起这是唯一的合成路径:`EDIT_V2` 开关和旧合成都删了,合成失败就是失败。
"""
from __future__ import annotations

from .edl import Timeline, build_timeline  # noqa: F401
