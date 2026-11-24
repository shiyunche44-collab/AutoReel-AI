# Remotion 优化阶段 0 基线(2026-11-24)

测量方法:`python scripts/edit_v2_trial.py <pid> [--landscape] --snap docs/refactor-baseline/remotion_s0`。
分段耗时由 `app/pipeline/edit/render.py` 写进 `_edit/render_stats.json`,trial 报告的 `stats` 里也有。
机器:本机 Windows 开发机,8848 worker 同时在跑。CLI 渲染参数:并发 4、jpeg 95、x264 slow、crf 16。

| 项目 | 片长 | 帧数 | 取材+编排(compose 之外) | 素材预处理 stage | Remotion | 渲染速度 | 混音 | 合流 | 解码/音频校验 | final_qa | compose 合计 | 整体墙钟 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 竖屏 p_3975c27c96bd 卡罗拉锐放 | 59.9s | 1796 | ~114s | 7.9s | 96.9s | 18.5 帧/秒 | 1.0s | 3.3s | 2.2s | 2.7s | 114.0s | 228.2s |
| 横屏 p_a3aca0bc1cf7 RAV4 荣放 | 84.8s | 2543 | ~62s | 4.0s | 139.1s | 18.3 帧/秒 | 1.3s | 2.5s | 5.4s | 4.0s | 156.2s | 218.2s |

`verify_remotion_smoke`(6 秒小时间线):`remotion bundle` 单独 2.2s(webpack 有缓存);
横屏 / 竖屏各约 15.6s(其中大头是浏览器启动和首帧,11.5 帧/秒)。

## 结论(修正计划里的预估)

- **Remotion 渲染占 compose 的 85-90%**,稳定在约 18 帧/秒(并发 4)。速度只能靠提吞吐:`gl`、并发、
  每帧代价(模糊类 CSS、jpeg 95、x264 slow 是编码在渲染里并行做的)。
- **重复打包只花约 2 秒**,计划里估的"每次省 10-30 秒"不成立;改成 `renderMedia` 脚本的收益主要在
  抽帧 / 预览共用同一个服务和浏览器,不在打包。
- **混音只要约 1 秒**,和画面并行没有意义,这一项从阶段 1 删掉。
- **compose 之外的取材 + 编排要 60-114 秒**(`edit_project.compose` 里 `plan()` 那一段),
  和 Remotion 是一个量级,不在 Remotion 的范围内,但值得单独查。

抽帧:`remotion_s0/<pid>_<0-5>.jpg`(片长等分 6 个时刻,阶段 2 起逐帧比对用)。
