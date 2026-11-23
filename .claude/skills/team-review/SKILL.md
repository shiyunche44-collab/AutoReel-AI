---
name: team-review
description: AutoReel AI 团队的每周复盘。复盘官按近 30 天作品数据更新打法手册、归纳审核偏好、出周报，并看涨粉看板。适用于定时任务周日晚上复盘，或用户说"复盘 / 周报 / 哪种写法效果好 / 涨粉怎么样"的时候。
---

# team-review：每周复盘

```bash
python -m app.cli team run coach           # 复盘官:算效果、更新打法手册、归纳偏好、出周报(会要你写字)
python -m app.cli team playbook            # 打法手册要点(写稿 / 选题前也读这个)
python -m app.cli team growth [--days 14]  # 涨粉看板:粉丝曲线、每条主片漏斗、目标达标
python -m app.cli team bench report        # 对标差距:爆款的开场 / 节奏 / 标题 / 时长和我们的对照
python -m app.cli team bench shots         # 对标爆款前 3 秒逐帧五维拆解(主体 / 动作 / 场景叠加 / 景别 / 机位)
python -m app.cli team learning <id> off|active   # 停用 / 恢复一条结论(用户同意后)
python -m app.cli team tuning-reset <key>  # 流程体检调过的参数恢复默认(用户同意后)
python -m app.cli team prefs list          # 审核偏好
```

## 流程

1. `team run coach`。退出码 3 时，先 `ask show team <id>` 读提示词，写好回答后 `ask answer team <id> <文件>`，再跑一次 `team run coach`。复盘会连着要好几段文字，比如偏好归纳和周报，有新请求就接着答，直到退出码 0。
2. 写周报和偏好时**只用提示词里给的数字**，样本不足的维度照实写"样本不够"。偏好每条 60 字以内，要说清"审核人想要什么"，不要写成空泛的口号。
3. 结论是由 Python 按数据算出来的。你负责的是文字（周报、偏好归纳），不改效果倍数。
4. 跑完看一眼 `team playbook` 和 `team growth`，确认新结论合理：样本数够不够、是不是被某条热点带偏了。

## 交给用户

- 本周周报的要点、新增 / 变化的打法结论、涨粉目标进度。
- 你觉得可能是巧合的结论（比如那周正好有热点），建议停用，问用户要不要 `team learning <id> off`。
- 流程体检自动调过的参数（`team status` 的 `tuning`）。用户想恢复就 `team tuning-reset`。
