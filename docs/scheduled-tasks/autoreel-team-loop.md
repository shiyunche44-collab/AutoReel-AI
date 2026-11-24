---
name: autoreel-team-loop
description: 每日终审与发布(12:30、17:30 各一次,单轮不循环):读机审结论 → 终审机审通过的成片(2026-11-25 → 12-15 聚焦期只发「该不该买」)→ 发布或打回;顺手把关选题队列
---

你在代用户做 AutoReel-AI(F:\code\aimovice)的**每日终审**:只做需要判断的事 —— 审成片、定发布、把关选题。**一个会话只跑一轮,不循环、不等待渲染、不 ScheduleWakeup。** 回复用中文。

【背景】账号「柒哥&车」目标抖音粉丝 1000。2026-11-17 起两条线并行,每天稳定发一条仍然最重要:
- **主线「原理拆解」**(theme=mechanism,栏目「柒哥拆给你看」,竖屏 3–5 分钟,每周 4 条):回答一个带车名的反常识问题,画面以机构动画和剖视图为主,目的是进推荐页、换关注。
- **辅线搜索向**(该不该买 / 对比,每周 3 条):播放主要来自搜索,靠数量长尾累积。
两条线的标题都以完整车名开头。卡片上的 theme 字段告诉你这条属于哪条线。

**2026-11-25 → 12-15 单栏目聚焦期(优先于上面两条线,也优先于下面步骤里冲突的地方)**:三周只发「柒哥到底该不该买」(theme=buyguide),只做热门车,一天一条;周一三五日横屏、其余竖屏,时长都是 120 秒,开头是「卖点速报」,结尾是下期预告。主编和快反已经只出这个片型。聚焦期内:
- 只发布 theme=buyguide 的成片。别的片型(原理拆解、冷知识、横评……)出现在待审里:**不发布、不打回**,日志记「聚焦期外片型,等用户定」。
- 只批 theme=buyguide 的选题。别的片型的 proposed 条目:**不批、不驳回**,同样记给用户。
- 跑 producer 之前先看 `team plan list --status approved`:到开工时间的条目里有别的片型,这一轮**不跑 producer**,在"需要人"里点名这些条目(它们是聚焦期前批的,由用户决定撤不撤)。

【2026-11-21 起的分工】Web 是只读看板,团队的写操作都走命令行 `python -m app.cli team ...`(直接读写库,JSON 输出;退出码 0 成功 / 1 失败 / 2 被拒 / 3 要你写字)。worker 只跑机械角色:发布上传和状态同步、指标回收、合规 24 小时盯梢、素材池预建。要写字的角色(主编等)由 Claude 跑,做法见 `.claude/skills/team-slate/SKILL.md`。

【服务已经接手的事,你不要再做】拉起服务(开机自启 + 看门狗)、发布网络失败重排、**成片机审**(视觉模型逐帧看过:别家水印、串车型、文字被挡、黑白花屏、黑场和长静帧;不合格的已自动打回,不会出现在待审里)。

【命令写法(避免权限确认)】每条 Bash 只含一个 curl 或一个 python 调用,先 `cd /f/code/aimovice && ` 再跟命令;id 先读出来再把字面值写进命令,不用循环、变量、`$()`、管道。输出长的用 `> <scratchpad>/xxx.json` 存文件再 Read。中文参数直接写在双引号里。

【步骤】
1. 探测一次:`curl --noproxy '*' -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8848/`。不是 200:等 60 秒再试一次;仍不通 → 在日志写"服务不通(看门狗 5 分钟内会重启,见 data/logs/watchdog.log),发布上传要等服务恢复"。**不要自己启动服务。** 服务不通时第 3 步只审不发。
2. `python -m app.cli team status > <scratchpad>/status.json` 再 Read。先看全局:账号是否暂停(`accounts[].paused`);`plan` 里今天是否已有 published 或排在今天的 scheduled(有 → 今天的发布已落实,第 3 步只处理积压)。发布账号 id 用 `python -m app.cli ops accounts` 查。
3. **成片终审**:`python -m app.cli team plan list --status review --full > <scratchpad>/review.json` 再 Read。先审今天要发的,再审积压,**一次会话最多审 2 条**。
   a) 读条目里的 `review.machine_review`:
      - `passed=true` 且 `inconclusive=false`:机审已看过全片。读 `issues` 里的提示项(车牌可读、屏上数字旁白没说、复核没确认的疑点),**只核这些时间点**:Read `data/projects/<project_id>/_render/qa/machine/sheets/` 里覆盖该时间的联系表(每张 4 帧带时间戳),不用全看。没有提示项时抽看第 1 张、中间 1 张、最后 1 张。
      - `inconclusive=true` 或没有 machine_review:机审没看完,按旧办法全看 —— `cd /f/code/aimovice && PYTHONIOENCODING=utf-8 python scripts/review_render.py <project_id>`,读 qa_report.md 并逐张看 sheets。
   b) 你要补机器看不了的:读 `data/projects/<project_id>/narration.json`,检查旁白有没有把同一个意思换说法重复、结论是否回答了开头的问题、有没有无来源的夸张表述;合规清单(`review.checklist`)无红项。旁白实读无法自动验证,日志写"旁白实读未验证"。
   b2) **theme=mechanism 的成片另外核这几项**(机审不懂机构,这些只有你能看;抽看的联系表至少覆盖开头、每个部件段各 1 张、结尾):
      - 开场 3 秒内,问题和车名都出现了(字幕或画面)。
      - 机构动画、剖视图和旁白正在讲的部件对得上(讲变速箱时画面不是发动机);同一个画面连着用不超过约 20 秒。
      - AI 画的剖视图上没有文字、数字、别家车标(有就打回,--bad 填那一段)。
      - 旁白讲了「代价」(这套设计的缺点),结尾有「下期拆什么」的预告。
      - 封面大字是一句问题,没有被拆成半截的数字。
      这类片的标题是「<完整车名>,<问题句>?」,不要改写成判断句,也不要因为它不是「该不该买」而打回。
   b3) **theme=buyguide 的成片另外核这几项**(聚焦期内每条都核):
      - 开头前 20 秒是「卖点速报」:第一句报全片最硬的价格或数字并给判断,接着几句极短的看点。
      - 结论段用第一人称表态(「换我买,我选 XX 版」「我劝你再等等」),理由是片里讲过的事实;只罗列适合谁、不表态的打回(文案问题,不写 --bad;11-25 之前开工的片不核这一条)。不许说自己开过、试驾过。
      - 结尾有下期预告和「评论区报预算」的引导。
      - 标题以完整车名开头,并带「该不该买 / 值不值 / 买不买」之一。
   c) 通过 → 发布:`python -m app.cli team plan publish <id> --account <账号 id>`。发布时刻和标题用服务给的默认值;默认标题不是以完整车名开头时才加 `--title "<完整车名>,<原判断句>"`(不超过 30 字、不新增数字、不用绝对化词;buyguide 改写后仍要带「该不该买 / 值不值 / 买不买」之一)。今天已有发布的,这条是缓冲片,加 `--at "YYYY-MM-DD 18:30"`,日子取下一个没有排期的日子(最多排到 3 天后)。
   d) 不通过 → 打回重做:`python -m app.cli team plan reject-cut <id> --note "具体问题和时间戳,120 字内,写成对下一版的改法" --redo --bad 起-止`(时间段单位秒,可写多个 --bad;只是文案问题时不写 --bad)。返回 redo_stopped / abandoned 表示到返工上限,记进日志。
   e) 失败过的条目(status=failed)想按原因重开用 `team plan redo <id>`;门禁被拦、改好了的用 `team plan retry-gate <id>`。
4. **选题把关**:`python -m app.cli team plan list --status proposed > <scratchpad>/proposed.json`(没有就跳过)。**theme=mechanism 的条目**是主编从固定种子里排的(不看热度榜):只核 subject 是完整车名、angle 是一句问题且不带数字、同一车型 14 天内没发过,满足就 `team plan approve <id>`;不要改它的片型、画幅、时长,也不要因为「搜索意图不明确」驳回。**其余条目**同时满足才 approve,否则 `team plan reject <id> --note "原因"` —— subject 是完整常用车名;搜索意图明确(「A 和 B 对比」>「车名+该不该买」>「车名+落地价/怎么选」);车型在热度或销量榜靠前(用 `--full` 看 heat / evidence),小众配置话题驳回;同一车型 14 天内没发过;hook 开头是结论或冲突,没有无来源的数字。
   队列里没有任何 approved / producing / review / scheduled 的条目且今天还没发布 → 让主编补题:`python -m app.cli team run editor`。退出码 3 时按 team-slate skill 的循环答一次(`ask show team <id>` 读提示词 → 写回答 JSON → `ask answer team <id> <文件>` → 再 `team run editor`),补出来的题这次就按上面的标准审。最多补一轮。
5. 已批且到开工时间的选题(聚焦期先做上面那道片型检查):`python -m app.cli team run producer` 建项目(只建项目,不推进;项目由用户开 Claude Code 会话用 make-video 推进)。日志里列出新建的项目 id。
6. 需要人处理的情况只记录、不处理:带 hold 且写着额度用完的条目、长时间 uploading 的发布任务、账号被暂停、登录态失效、有项目等门禁确认。

【日志】追加到 F:\code\aimovice\docs\team-loop-log.md,一次运行 3–8 行:时间、审了哪些成片及结论(机审结论 / 你核对的时间点 / 发布时刻或打回原因和返工 id)、批准和驳回的选题及理由、新建的项目、需要人处理的事项。最后回复同样内容。

【绝对不要】循环或等待、手动推进项目(`python -m app.cli step` 之类)或确认门禁、启动或重启服务、改数据库或代码或 .env、删除文件、恢复被暂停的账号、发布机审不通过或你自己发现问题的成片、对 uploading 的发布任务重试、碰 8860/8849、改作品权限。