# Remotion 优化阶段 1:渲染参数实测(2026-11-24)

工具:`python scripts/remotion_bench.py <pid> --frames 0-449 --repeat 2 --variant ...`(同一段 450 帧,
每组跑两次取快的)。本机 16 核 Windows 开发机,8848 worker 同时在跑,单次有 ±10% 噪声。

## 竖屏 p_3975c27c96bd,450 帧

| 参数 | 帧/秒 | 相对默认 |
|---|---|---|
| 原默认(Chrome 默认 GL,并发 4) | 16.5 | — |
| `gl=angle` | 19.7 | +20% |
| 并发 6 | 17.6 | +7% |
| `gl=angle` + 并发 6 | 21.6 | +31% |
| `gl=angle` + 并发 8 / 12 | 21.8 / 21.6 | 不再涨 |
| `gl=swangle`(纯软件) | 10.1 | −39% |
| `gl=angle` + jpeg 90 / x264 medium / offthread 缓存 2GB | 21.0 / 21.0 / 19.9 | 没有收益 |

横屏 p_a3aca0bc1cf7(450 帧):原默认 17.0 → `gl=angle` + 并发 6 18.6(+10%)。

画面:同一段原默认和 angle 的 PSNR 平均 44-46dB(最低 38-41dB),差值图肉眼看不出轮廓。

## 整片(`edit_v2_trial`,`.env` 里 `EDIT_V2_CONCURRENCY=4`,所以只有 angle 生效)

| 项目 | Remotion 前 → 后 | 帧/秒 | compose 合计 |
|---|---|---|---|
| 竖屏 60s | 96.9s → 77.5s(−20%) | 18.5 → 23.2 | 114.0s → 85.1s |
| 横屏 85s | 139.1s → 108.9s(−22%) | 18.3 → 23.3 | 156.2s → 119.0s |

## 修正阶段 0 的结论

阶段 0 记的"compose 之外取材 + 编排 60-114 秒"是**第一次试片**的冷启动(重新取材、调色中间文件
都要现做);复测时整体墙钟和 compose 合计只差 0.1 秒。正式流水线每个项目只会冷启动一次,不算瓶颈。

## 定下来的默认

- `EDIT_V2_GL=angle`(默认);渲染失败自动去掉 `--gl` 重渲一次,记 `degrade.note("remotion.gl_fallback")`。
- `EDIT_V2_CONCURRENCY` 代码默认 6(`.env` 里显式写了 4 的会覆盖它)。
- jpeg 95、x264 slow、crf 16 不动:放宽它们换不来速度。
- `<OffthreadVideo startFrom>` 换成 `trimBefore`;字体 `delayRender` 加 30 秒超时 + 2 次重试,
  加载失败 `cancelRender` 让渲染失败,不再静默退回系统字体。
