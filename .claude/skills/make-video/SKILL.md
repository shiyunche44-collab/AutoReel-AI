---
name: make-video
description: 用 AutoReel 做一部产品解说视频，Claude Code 负责推进和写作。适用于用户说"做一期 / 做个视频 / 出片 / 继续那个项目"或给出车型与角度的情况。在对话里完成事实抽取、写稿、分镜、门禁 A/B 和审片，工具层是 `python -m app.cli`。
---

# make-video：Claude 驱动出片（总路由）

项目只靠 `step` 往前走：没有后台调度器，所有文字模型调用都由你来回答，Web 是只读看板。这个 skill 只管**推进和分派**，每一步具体怎么做在对应的 skill 里，先读它再动手。

命令统一写成 `python -m app.cli <cmd> ...`，输出是 JSON。中文参数在 Bash 里没问题，长 JSON 先写进 scratchpad 文件再传路径（`-` 表示从 stdin 读）。

| 退出码 | 含义 | 你该做什么 |
|---|---|---|
| 0 | 成功 | 看 `state` 决定下一步（见下表） |
| 2 | 被拒（lint、门禁、状态不对、项目被占） | 读 `error` 修好再来，**不要**加 `--force` 硬闯 |
| 3 | 有请求等你回答 | `ask show` 看完再 `ask answer`（见下） |
| 1 | 其它错误 | 读报错；网络类可以重试一次 |

## 开工
1. 跟用户对齐：车型、时长、横竖屏（建好后不能改）、主题（buyguide 等）、角度一句话。还没定车型先走 **topic**。
2. 建项目，然后一直 `step`：
```bash
python -m app.cli new "<车型>" --duration 120 --theme buyguide --angle "<角度>" [--aspect 9:16]
python -m app.cli step <pid>      # 推进到要你回答、门禁或终态
python -m app.cli status <pid>    # 进度、待答请求、最近事件
python -m app.cli list            # 所有项目；继续老项目时先看这个
```

## 退出码 3：回答请求
```bash
python -m app.cli ask show <pid> [<id>]          # SYSTEM / USER 原文和必需字段
python -m app.cli ask answer <pid> <id> answer.json
python -m app.cli step <pid>                     # 重跑这一步；答过的请求按提示词指纹复用
```
回答就是提示词要的 JSON，提示词本身是最终规范。按 `needs_claude.purpose` 找 skill：

| purpose | skill |
|---|---|
| `pipeline.intake.*`（事实抽取、口碑） | **facts** |
| `pipeline.script_gen.*`（大纲、钩子、全文、压字数、口语化、自修） | **script** |
| `pipeline.explainer.*`（分镜版式、关键词拍） | **storyboard** |
| `pipeline.packaging.*`（标题、置顶评论、备用回复） | **package** |
| 其它 | 照 SYSTEM 回答，说不准先把 `ask show` 读完 |

同一步可能连着出好几个请求，一个一个答；`step` 输出的 `pending_asks` 是还没答的。原始材料只采一次（`<项目>/_raw_cache/`），重跑时提示词不变。

## 停在哪个状态做什么

| state | 做什么 |
|---|---|
| DRAFT_INTENT → STORYBOARD_READY | 继续 `step`，按上表回答请求；事实不够时在抽取请求答之前补料（**facts**） |
| GATE_A | 自审稿子（**script**）和分镜（**storyboard**），挑 concept 拍现写动画（**motion**），`lint` 清零后交用户看 |
| ASSETS_READY / DRAFT_RENDERING | 继续 `step`（会自己循环渲染）；长片可 `step <pid> --max 200` 放后台。有配音警告看 **voice** |
| GATE_B | 剪辑与审片（**edit**），音频（**voice**），交用户看 |
| COMPOSING | 继续 `step`；出包装请求看 **package** |
| DONE | 封面看 **cover**，要生图看 **visuals**；发布等用户点头后 `ops pick` / `ops publish` |
| PAUSED_BUDGET | 用量上限到了，问用户要不要 `ops budget` 提额 |
| FAILED | `status <pid>` 看最近事件，`ops retry` 重试失败的一拍 |

## 门禁
- 交给用户看的内容：门禁 A 是标题、论点、分段摘要、你改过的地方；门禁 B 是预览路径、改过的刀、留下的 warning、降级记录。
- **用户在对话里明确同意后**才 `python -m app.cli step <pid> --confirm`，每次最多放行一道门禁。
- `--force`（带着 lint error 放行）只在用户明确说"就这样放行"时用。

## 规矩
- 数字只能来自事实，每个数字都挂 `fact_refs`。材料里没有的数字不写。
- 运维操作（删项目、提额、选标题封面、发布、重试发布、登录、过验证码、清冷却）在 `python -m app.cli ops --help`；发布一律等用户点头。
- 降级（概念动画退回数据卡等）记在 `/api/degradations`，审片时看一眼。你自己的 token 不进 `llm_calls` 账本，方舟的 TTS、搜索、数据集、生图照常记。
