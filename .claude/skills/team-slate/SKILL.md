---
name: team-slate
description: AutoReel AI 团队的选题单与成片闸。主编排选题，交用户批，到点开工建项目，成片出来后交用户审、定时发布。适用于定时任务排每日选题或做终审，或用户说"排选题 / 批选题 / 今天发什么 / 审成片"的时候。
---

# team-slate：选题单与成片闸

```bash
python -m app.cli team run editor                     # 主编:给未来几天的空档排选题(会要你写字)
python -m app.cli team plan list --status proposed    # 待批选题;--full 带热点依据
python -m app.cli team plan approve <id> | --all      # 批(用户同意后)
python -m app.cli team plan reject <id> --note "理由"
python -m app.cli team plan patch <id> angle=... duration=120 slot_at="2026-11-22 18:30"
python -m app.cli team plan start <id>                # 马上开工:建项目,然后用 make-video 推进
python -m app.cli team run producer                   # 到开工时间的已批选题建项目、同步项目状态
python -m app.cli team plan list --status review      # 成片待审
python -m app.cli team plan publish <id> --account <acc_id> [--title ...] [--at "YYYY-MM-DD HH:MM"]
python -m app.cli team plan reject-cut <id> --note "理由" [--redo] [--bad 12-18]
python -m app.cli team plan redo <id> | refine open|apply|status <id>
python -m app.cli ops accounts                        # 发布账号 id
```

## 排选题

1. `team run editor`。退出码 3 时，用 `ask show team <id>` 读提示词，写回答，`ask answer team <id> <文件>`，然后再 `team run editor`。和 `team-brief` 的循环一样。
2. 写选题前先读 `python -m app.cli team playbook`，里面有已验证 / 应避免的打法、审核人的口味和观众搜索词。
3. 角度要的是立场，不是话题；钩子 18 字以内。这些规则和 `topic` skill 一样。
4. 排完以后，`plan list --status proposed` 列给用户，每条写清车型、角度、片型、时长、画幅、开工时间。
5. 「柒哥用车冷知识」（theme=tips）按 `vocab.tips_topics` 种子轮转，每天一条，不走 LLM、不受同车冷却；同一类部件不连排。这一条是涨粉主线（目标：每千播放涨粉 ≥ 5，看 `team growth`），每天的 tips 和其他选题一起列，让用户一次批完，别让门禁积压断更。评论区观众留的用车问题，补进 `tips_topics`。

## 批与开工

- **只在用户在对话里点头后**才 `plan approve`、`plan reject` 或 `plan patch`。驳回时把用户的理由写进 `--note`，复盘官会把它归纳成偏好。
- 批过的选题到了开工时间，用 `team run producer` 建项目。用户想马上做，就用 `plan start`。建好的项目由 `make-video` 推进，门禁照旧要用户同意。
- producer 只建项目，不会替人过门禁；项目由 make-video 推进，门禁等用户在对话里同意。

## 成片闸（终审）

1. `plan list --status review --full`：看合规审核单（`review.checklist`，有红项就不能发）、成片路径、候选标题。
2. 把成片、审核单和建议的标题 / 账号 / 时间交给用户。**发布一律等用户确认**，然后再 `plan publish`。
3. 用户说不行，就用 `plan reject-cut --note`。用户想按意见重做，加 `--redo`；有问题的时间段用 `--bad 起-止`（单位秒）标出来。
4. 发布后的上传、状态同步、24 小时数据回收都由 worker 做，这里不用管。
