---
name: team-brief
description: AutoReel AI 团队的每日简报：跑情报员、行业日历、对标分析员、快反和总管，回答它们要写字的请求，最后把"等你处理的事"报给用户。适用于定时任务早上开工，或用户说"今天有什么事 / 团队简报 / 看看热点"的时候。
---

# team-brief：每日简报

AI 团队里要思考的角色只由 Claude 跑，worker 只按节奏跑机械角色（发布状态同步、分析师、合规、素材官）。工具层：

```bash
python -m app.cli team status              # 总览:待批 / 待审、角色上次结果、待回答的团队请求
python -m app.cli team run <角色>           # 跑一次;退出码 3 = 要你写字
python -m app.cli ask show team <id>       # 看请求的 SYSTEM / USER 原文
python -m app.cli ask answer team <id> a.json   # 写回答(JSON,字段见 required_keys)
```

## 顺序

依次跑 `scout`（热点快照）→ `events`（从新闻里挑有日期的事件）→ `benchmark`（对标号主页，每天一次就够）→ `rapid`（榜单急升或事件当天出快反选题）→ `chief`（今日简报）。

每个角色都按同一个循环走：

1. `team run <角色>`。退出码 0 就看 `summary`，接着跑下一个。
2. 退出码 3：输出里有 `needs_claude.id`。先 `ask show team <id>` 读提示词，按里面的规则写 JSON 回答，再 `ask answer team <id> <文件>`。
3. 再 `team run <角色>` 一次，它会用上你的回答。如果又出了一个新请求，就再答一次（同一个角色可能要写好几段，比如快反先出选题再写钩子）。
4. 退出码 2 或 1：记下错误，跳过这个角色，最后报给用户。

## 写回答时

- **不编数字。** 提示词里给了哪些榜单、新闻、作品数据，就只用这些。简报只复述状态，不给指令。
- `events` 抽事件时，只收标题里写明日期的。猜出来的日期宁可不收。
- `rapid` 的选题要能在素材不够时直说"素材不够"，不要硬凑。
- 抓取类角色碰到冷却（B站 412、抖音验证码）就跳过，**不要连续重跑**。冷却状态在 `/api/health` 的 `cooldowns`。

## 交给用户

最后跑一次 `team status`，用几行话报告：

- 简报原文（`brief.text`）和待办（`brief.todo`）。
- 有几条选题等批（`pending`）、几条成片等审（`reviews`）。要处理的话转 `team-slate`。
- 哪个角色失败、为什么（`escalations`、`roles[].last_status`）。

这里不批选题、不发布、不回评论。这些都要用户在对话里点头。
