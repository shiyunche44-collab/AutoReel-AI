# AutoReel-AI

**一个人加 Claude Code 的产品解说视频工厂**，本地运行。主做汽车，母婴已接入，其它品类加一份 YAML 即可。

输入一个车型（或者交给团队自己找热点），产出带出处的信息型解说视频：横屏 2–8 分钟，或竖屏 60–180 秒。
做法对标「三驱兄弟」：官方宣传片和实拍只当背景，信息靠叠加层传达，包括参数面板、大字关键词、数据卡、大数字、概念动画和章节条。
Claude Code 是唯一的文字大脑：选题、写稿、分镜、审片、回评论、复盘都在对话里（或桌面端定时任务里）做；Python 只做确定性的工具层，包括抓取、TTS、看图、生图、渲染、合成、校验和发布。复盘结论写进打法手册，再回灌下一轮选题和写稿。

```
        ┌──────────── 打法手册回灌(选题加权 / 开场结尾 / 标题写法) ────────────┐
        ▼                                                                      │
 team-brief(情报 / 日历 / 对标 / 快反)→ team-slate 排选题 → [你:批选题]          │
   → make-video(Claude 写稿、分镜、自审门禁 A/B → [你:同意])                   │
   → [你:成片闸] → worker 发布员定时发 → 分析师抓数据 → team-review 复盘 ──────┘
                                  team-engage:评论草稿 → [你:批] → 发
```

### 几条设计原则

- **Claude 负责写，代码负责查。** 脚本里每个数字都必须引用一条事实，并能溯源到原文。十几种 lint 拦截模型的常见毛病：编数字、套话开场、空洞评价、口径冲突、术语写错。统计用确定性代码算，Claude 只写结论文字。
- **不调用视频生成模型。** 花钱的只有 TTS、看图、生图和每台车一次性的素材打标签，单条成本在几分钱量级。
- **人在对话里拍板。** 选题闸、门禁 A（稿子和分镜）、门禁 B（剪辑）、成片闸都是 Claude 先自审、再交你看，你同意了才放行或发布。Web 只是只读看板。
- **失败就降级，不卡住流程。** 概念动画渲不出就退回数据卡，生成的封面质检不过就用老封面，某个事实源挂了就跳过这一源。

---

## 快速开始

### 1. 依赖

| 组件 | 必需? | 说明 |
|---|---|---|
| Python 3.12 | 是 | `pip install -r requirements.txt`；连测试工具一起装用 `pip install -e ".[dev]"`（清单的单一来源是 `pyproject.toml`） |
| ffmpeg | 是 | 本机装在 `C:\ffmpeg\bin`，不在系统 PATH，在 `.env` 的 `FFMPEG_BIN` 里指定 |
| Claude Code | 是 | 唯一的文字大脑：在仓库里开会话推进项目。团队的定时任务用桌面端的 scheduled tasks，要桌面端开着 |
| 火山方舟 Agent Plan 专属 Key | 是 | 语音、生图、图片理解、搜索、专业数据集的通道。见下文「接口后端」 |
| yt-dlp | 是 | 素材池从 B站 / YouTube / TikTok 拉片。YouTube 还需要 PATH 上有 node 或 deno |
| node 22+ 和 HyperFrames | 可选 | 概念动画用。在 `motion/` 下运行 `npm install`。没装时这类拍退回数据卡 |
| playwright | 发布和数据用 | 只装 Python 包，复用本机 Chrome / Edge，**不用** `playwright install` |
| faster-whisper | 可选 | 语音质检的转写复核。没装就只做信号检查 |

### 2. 配置

```bash
copy .env.example .env
```

至少填 `ARK_API_KEY`，其余都有默认值。文字工作不配 Key（由 Claude Code 会话回答）；`.env` 里还留着 `TEXT_LLM`、`DEEPSEEK_*` 这类旧键时，启动自检会提示可以删。常改的几项：

| 变量 | 默认 | 说明 |
|---|---|---|
| `DEFAULT_CATEGORY` | `auto_long` | 默认品类 |
| `TEAM_ENABLED` | `1` | worker 按节奏跑团队的机械角色（素材官、发布员、分析师、合规）。要写字的角色只在 Claude 跑 `team run` 时动 |
| `TEAM_DAILY_SLOTS` / `TEAM_SLOT_TIMES` | `1` / `18:30` | 每天出几条、几点发 |
| `TEAM_ASPECT` / `TEAM_DURATION` | `16:9` / `240` | 团队选题默认的画幅和时长 |
| `COVER_BRAND` | 空 | 封面右下角的账号署名 |
| `BGM_ENABLED` | `1` | 成片是否配 BGM（混音时对旁白做侧链闪避；开头淡入 1.5 秒、结尾淡出 2.5 秒） |
| `OPENFILM_ENABLED` | `0` | 成片精修（`team plan refine`，见下文「成片精修」）。首次要下载约 100 MB 无头浏览器 |
| `CACHE_TTS_MAX_MB` / `CACHE_MOTION_MAX_MB` | `100` / `500` | TTS 与概念动画缓存的体积上限（超出按最久未用淘汰） |
| `YTDLP_PROXY` / `YTDLP_COOKIES` | 空 | 国内访问 YouTube / TikTok 要配代理；B站高清和抖音下载要配 cookies |
| `HYPERFRAMES_BROWSER_PATH` / `MOTION_NODE` | 自动找 | 概念动画用的 Chrome 和 node 22+（nvm 全局是旧版本时手动指定） |
| `PLAN_EXPIRES_ON` | 空 | 方舟套餐到期日（如 `2026-12-31`），填了界面上会显示提醒 |

完整清单见 `.env.example`。

### 3. 启动

```bash
powershell -ExecutionPolicy Bypass -File scripts\serve.ps1 -Port 8848
```

打开 http://127.0.0.1:8848 。首页的环境自检要全绿（ffmpeg、接口通道）才能完整跑通。

- 要长期运行就用 `serve.ps1`：它会起一个独立进程，日志写到 `data/logs/server-*.log`。直接运行 `python run.py` 的话，进程会被托管任务的 1 小时上限一起收走。
- `serve.ps1` 会先**杀掉已经占用该端口的进程**，启动前先确认端口上没有正在渲染的服务。
- **日常的 8848 交给看门狗,默认拆成两个进程。** `scripts\install_autostart.ps1` 注册计划任务 `AutoReel-AI-Server`,登录时和之后每 5 分钟跑一次 `ensure_server.ps1`。它管两个进程:
  - **Web**(`run.py --port 8848 --role web`):只读看板。随便重启,不会打断渲染、上传、团队角色。没有就拉起,连续约 90 秒不应答就杀掉重启。
  - **后台进程 worker**(`run.py --role worker`):后台任务(素材池构建、精修)、发布、指标、团队的机械角色都在这里,没有网页。项目推进不在这里:项目只靠 Claude 会话里的 `step` 往前走。没有就拉起;它每 10 秒写一次心跳文件 `data\AutoReel-AI.db.worker.heartbeat`,超过 3 分钟没更新判卡死,杀掉重启。

  两个进程只通过数据库交流。worker 不在时首页会显示「后台进程没在跑」,排队的后台任务和发布不会丢,worker 起来后接着跑。日志:`data/logs/server-*.log`(Web)、`data/logs/worker-*.log`、`data/logs/watchdog.log`。想要原来的单进程就给两个脚本都加 `-Mode single`;已经在跑的老式单进程服务看门狗不动它,用 `restart_server.ps1` 重启一次就换成两个进程。
- **要重启(比如让新代码生效)用 `restart_server.ps1`:**

  ```bash
  powershell -ExecutionPolicy Bypass -File scripts\restart_server.ps1 -Reason "加载新提交"               # 两个都重启
  powershell -ExecutionPolicy Bypass -File scripts\restart_server.ps1 -Reason "改了页面" -Target web     # 只重启 Web,从不拒绝
  powershell -ExecutionPolicy Bypass -File scripts\restart_server.ps1 -Reason "改了流水线" -Target worker
  ```

  只有重启 worker 时才看忙不忙:有项目在写(库里有没过期的项目租约)、有发布正在上传、有团队角色在跑,就不重启,退出码 1。后台任务(素材池构建、精修)不算忙,重启后会接着跑。加 `-WaitMinutes 30` 会等它空下来,`-Force` 跳过检查,`-DryRun` 只说要做什么。worker 是**优雅停机**的:脚本写停机文件 `data\AutoReel-AI.db.worker.stop`,worker 在拍与拍之间收手、放掉租约后退出,`-StopTimeoutSec`(默认 120)内没退才硬杀。每次重启和拒绝都会带上 `-Reason` 写进 `watchdog.log`。单独看忙不忙:`python -I scripts\server_busy.py --worker`(老式单进程用 `--port 8848`)。
- **一个库只能有一个后台循环。** 两个 worker 会重复发布、重复抓数据;实例锁兜底,抢不到锁的 worker 直接退出(退出码 3),抢不到锁的单进程服务只开 Web。`serve.ps1` 仍是老式单进程,只适合临时调试。开发调试用 `.claude/launch.json` 里的 `AutoReel-AI-dev`（端口 8849），并且要另配 `DATA_DIR`。
- 给 AI 助手和协作者的避坑规则（服务器与 worker、测试隔离、Git 习惯、平台抓取限制）集中在 [CLAUDE.md](CLAUDE.md)。

### 4. 出第一条片

在这个仓库里打开 Claude Code,说「做一期 xx 车型」或输入 `/make-video`。开会话时 SessionStart hook(`scripts/session_brief.py`)会列出停在门禁或有请求待答的项目。

- Claude 是编排者:选题、事实抽取、写稿、分镜、配音导演、生图、**现写概念动画**、剪辑钉选画面、封面、包装、审片都在对话里做。
- 工具层是 `python -m app.cli <命令>`(输出 JSON,`--help` 看全部命令),硬校验照旧由代码拦:无来源数字、节奏、音频数包、解码完整性、竖屏安全区。外部能力全走火山方舟(TTS、Seedream、豆包搜索、专业数据集、看图)。
- 流水线里要写字的地方会把请求落盘(`<项目>/_claude/*.request.json`),`step` 停下并以退出码 3 返回;Claude `ask show` 读提示词、`ask answer` 回填,再 `step` 接着走。
- 各环节的写法在 `.claude/skills/`:make-video(总路由)、topic、facts、script、storyboard、voice、visuals、motion、edit、cover、package;团队用 team-brief、team-slate、team-review、team-engage。
- 门禁 A / B 都是 Claude 自审后在对话里交你确认,你同意了才执行 `step <pid> --confirm`。
- 原来在网页上点的运维操作(删项目、提额、选标题封面、发布、重试、扫码登录、过验证码、清冷却)在 `python -m app.cli ops --help`。

---

## AI 团队（`app/team/`）

角色共用一个 SQLite 库，分两类：

- **机械角色**（素材官、发布员、分析师、合规，`Role.auto`）：worker 按下表节奏自动跑（`app/team/scheduler.py`），不写字。
- **要写字的角色**（其余）：只在 Claude 跑 `python -m app.cli team run <角色>` 时动。要写字时请求落在 `data/_claude/team/`，退出码 3；Claude `ask show team <id>` / `ask answer team <id> <文件>` 后重跑这个角色。平时由桌面端定时任务调 team-brief / team-slate / team-review / team-engage 这几个 skill 来跑。

每次运行都记一条 `team_runs`，`team status` 和 `/team` 页能看到每个角色上次运行的时间。团队的写操作（批选题、审成片、批回复、改偏好……）都在 `python -m app.cli team --help`，`/team` 页的按钮只负责复制对应的命令。下表的节奏是机械角色的自动节奏，和要写字角色的定时任务建议节奏。

| 角色 | 节奏 | 做什么 |
|---|---|---|
| 情报员 `scout` | 每天 08:00 / 18:00 | 抓懂车帝销量榜和热度榜、新闻、抖音热搜、B站热门，写入 `trend_snapshots`，并计算车型名次的涨跌 |
| 行业日历 `events` | 每天 08:20 / 18:20 | 从新闻里挑出带日期的上市、发布会、车展、OTA、降价事件。提前 3–7 天交给主编，事件当天交给快反 |
| 对标分析员 `benchmark` | 每天 07:30 | 抓对标账号主页，记录每条作品的数据和爆款倍数（点赞除以该号中位数）。对标账号在 `/team` 上按链接添加 |
| 快反 `rapid` | 每小时 | 车型榜单急升进前 5，或遇到事件当天，就单独出一条竖版 60–90 秒的选题。素材不够时会写明 |
| 主编 `editor` | 每天 09:00 | 给未来几天的空档排选题：去重、冷却、按热度排，并乘上打法手册的权重。结果进**选题闸** |
| 素材官 `asset` | 每 30 分钟 | 选题批准后，提前给这台车建或补素材池 |
| 制片 `producer` | 跟着选题单 | 选题到开工时间就建项目，之后由 Claude 用 make-video 推进。**不替你过门禁** |
| 分发官 `repurpose` | 每 10 分钟 | 顺带产出小红书图文笔记（3:4 封面加数据卡加正文）和 1–2 条 30–45 秒竖版切片，跟主片一起审 |
| 发布员 `publisher` | 每 5 分钟 | 成片闸通过后按排期定时发布：图文在主片后 3 小时发，切片在主片后第 k 天发 |
| 分析师 `analyst` | 每 30 分钟 | 从抖音创作者中心把发出去的作品对上号，在发布后 1h、24h、72h、7d 各抓一次播放、完播率、平均观看时长、2 秒跳出率和涨粉 |
| 合规审核官 `compliance` | 每小时 | 发布前出审核单，有红项就不让过闸。发布后 24 小时播放低于账号中位数的 20% 时判为疑似限流，**暂停该账号的自动发布**，需要人工恢复 |
| 运营官 `engagement` | 每 2 小时 | 拉新评论，分成问题、夸奖、抬杠、广告四类并拟好回复，**你批量审核过才发**。问题类评论回灌给主编当选题。断更 3 天会提醒 |
| 活跃官 `activator` | 每 10 分钟看一眼 | 按当天的计划，**低频**去别人作品下评论 / 点赞 / 分享 / 关注（每天 ≤10 评论、≤30 赞，时间点随机分散在 09:00–22:30）。评论文案过硬规则校验（禁数字、禁引流、必须说到对方作品里的词），不合格就不发。任一动作失败 → 当天停手 |
| 复盘官 `coach` | 每周日 20:00 | 按开场、结尾、标题写法、车型、主题等维度统计效果，更新打法手册，出周报和下周的实验建议 |

**闭环是怎么接上的**：复盘官写出 `learnings` 后，`playbook.install()`（在命令行入口 `app/cli/__main__.py` 里调用）把权重挂到三个地方：主编选题、`variety` 选开场和结尾、`packaging` 排标题写法。三处都保留 30% 探索。效果统计对小样本做收缩，同一取值不到 3 条样本时不下结论，效果差异在 15% 以内的也不算数。

写稿和包装前，script / package skill 还会先读一遍 `team playbook`。**没有打法手册时，行为和不开团队完全一样**；测试直接调 `main()`，不经命令行入口，所以测试和 golden 快照不受影响。

---

## 单条视频流水线（`pipeline/orchestrator.py`）

```
选题 → 事实采集 → 解说脚本 → 逐拍版式 → [门禁 A]
    → 旁白 TTS（决定每拍时长）→ 逐拍渲染 → [门禁 B] → 拼接混音 → output.mp4 + 封面
```

- **画幅在建项目时就定死**（`projects.aspect`，由 `pipeline/aspect.py` 统一管理）。横屏时长可选 120/240/360/480 秒，竖屏可选 60/90/120/180 秒。竖屏是三段式布局：顶部标题带，中间是 16:9 的素材带，底部放数据和字幕，并避开平台安全区。概念动画有真正的竖版模版。
- **成片长度跟着旁白走**：横屏按实测语速 6.0 字/秒估算，竖屏按 4.7 字/秒；稿子超长时会再出一个压字数请求（`script_gen.fit`）。
- **项目只靠 `python -m app.cli step <pid>` 往前走**，没有后台调度器。自动态一路推进，停在要 Claude 回答的请求、门禁 A / B 或终态；门禁只在你同意后 `step <pid> --confirm`。
- 同一个项目同一时刻只有一个写入者（项目写锁 + 库里的租约），撞上的一方收到"项目被占"（退出码 2）。不同项目之间可以并行。
- `step` 被打断时，渲染在拍与拍之间收手，再 `step` 从断点接着跑。

### 门禁 A：机器先查，人只看判断题

`script-put` 写回稿子时会立刻跑一遍预审（`lint <pid>` 也能单独看）：

- **error（必须改）**：`step --confirm` 会被拦下。确实要带着问题继续，要你明确说"就这样放行"，Claude 才加 `--force`。
- **warning（提醒）**：不拦，但值得扫一眼。

脚本保存后会同步写进分镜（`explainer.sync_narration`），因为旁白是按分镜合成的。照抄旁白的大字、引用了已删数字的大字会被丢掉，两行都丢光的拍退回 `broll`。

### 剪辑 v2(试点,默认关)

`EDIT_V2=1` 后竖屏成片改由 Remotion 按统一时间线合成:实拍在分句处切成 1–3 秒的子镜头、每刀按它那半句取材(按半句推视角,画面由 Claude 看刀表拼图钉选),开头 3 秒快切钩子,换章 whip 转场,叠加层和花字字幕都是 Remotion 动效。失败自动退回旧合成。需要先在 `remotion/` 下 `npm ci`。建议在 `.env` 配 `EDIT_V2_FONT_FILE` 指向一个粗黑体文件(如思源黑体 Heavy),否则字体随机器变化。设计和后续阶段见 [docs/edit-v2.md](docs/edit-v2.md)。

### 门禁 B 和收尾

- 门禁 B 由 Claude 看刀表拼图、钉选画面、出整片预览做 QA（见 edit skill），整拍坏了 `rerender <pid> <拍号>`，然后交你看。
- 合成时先单独混出音频 `_render/mix.wav`，再交给主命令。原因是 loudnorm 和视频编码放在同一条命令里时，ffmpeg 会掉 3 秒左右的音频块。出片前会数音频包，发现空洞就不放行。
- **成片级 QA**（`final_qa.py`）：出片后用一遍 ffmpeg 测综合响度（偏离目标超过 1.5 LU）、真峰值（高于 -1 dBTP）、黑场（≥0.5 秒）和画面静止（≥4 秒）。结果只写进 `RenderResult.warnings`，**不拦成片**：转场和静态数据卡上的黑场、静止可能是有意的，由人看警告决定。
- 语音质检（`voice_qa.py`）：所有句子做信号检查（哑音、过轻、语速离群），可疑的句子再用 whisper 转写，核对它念的是不是本句。不合格的句子自动重新合成，最多 `VOICE_QA_RETRY_ROUNDS` 轮。

---

## 内容：品类、主题、多样性

### 品类 = 一份 YAML（`app/categories/profiles/`）

| 品类 | 文件 | 静图来源 | 专属事实源 |
|---|---|---|---|
| 汽车 | `auto_long.yaml` | 懂车帝图库（需登录）、汽车之家官图 | 懂车帝在售车型表 `dongchedi.lineup` |
| 母婴 | `baby_long.yaml` | 品牌官网、图片检索 | 企查查召回和抽检记录 |

**新增品类只加 YAML，引擎不改。** 引擎里所有随品类变化的文字都在 `vocab:` 块里，字段说明见 `categories.Vocab`，包括：

- 称呼和举例、素材视角表、细节部件词表
- 术语纠错 `term_guard`、读音 `pronounce`、硬料词 `hero_terms`
- 概念动画场景和取值刻度 `concept_ranges`
- 原理清单 `principles`（`k_` 开头，里面不许写数字）

改了提示词就重新生成 golden 快照：

```bash
python tests/test_profile_vocab.py --regen
```

改完 YAML 要重启服务，因为 `load_profile` 有进程内缓存。

### 主题（`themes`）

| 主题 | 用途 |
|---|---|
| `buyguide` | 单车选购深讲（默认） |
| `deepdive` | 围绕一个角度深挖（必须带角度，≤240 秒） |
| `qa` | 一问一答，每个问题一章 |
| `pk` | 两台车按维度对决 |
| `debate` | 围绕争议事实展开 |
| `roundup` | 3–5 台车横评，每台车一章、各用自己的素材池；时长短时按层级砍段落 |
| `priceband` | 价位段选购：先讲这个价位该看的标准，车只是例子 |

每个主题声明自己的事实来源、所需事实层级、脚本规则和段落块。`plan_for()` 按时长和段落权重确定性地铺出段落序列。

### 不让每条片子都长一个样

- **变体**（`pipeline/variety.py`）：每个项目选一种开场（冲突三段式 / 问题 / 场景冷开 / 破除说法 / 硬数字）和一种结尾（提问或预告 / 二选一 / 下期预告 / 一句判决 / 决策卡），会避开同品类最近 4 条用过的组合。有打法手册时按效果加权。
- **视觉包**（`pipeline/looks.py`）：工程 HUD（默认）、暗场电影、工程蓝图、杂志编排，另有只能手动指定的「轻包装」（无常驻章节条、白字描边字幕、信息靠口播）。每个包整套换掉面板、字幕、broll 样式、概念模版和 BGM 曲风。在项目页挑选，样图在 `app/web/static/looks/`。
- **热点选题**（`pipeline/topics.py` + `providers/trends.py`）：4 个热点源各自独立失败、缓存 2 小时。只推荐出现在热点里的车，并附上证据。证据会随项目进入事实采集。

### 脚本规则（`pipeline/script_gen/`）

- **开头三段式**（默认开场）：0–3 秒抛冲突（第一句不超过 18 字，不许用套话），3–10 秒兑现那个数字，10–15 秒亮出处（全片只说一次）。
- **每个数字后面要跟一句「所以呢」**，并给出立场；结尾必须有提问或预告。
- **一段 = 一拍 = 一个版式**，每拍不超过 28 字，太长就按标点拆开。
- **主论点**（`thesis`）：一句不超过 30 字的判断，和脚本在同一个写稿请求里产出。结论段必须原样包含它，它同时也是封面副标题。

---

## 画面

### 版式（`pipeline/explainer/`）

| 版式 | 画面 |
|---|---|
| `broll` | 全屏宣传片，自动轮换全屏 / 角标 / 分屏样式 |
| `panel` | 宣传片加左侧参数面板 |
| `highlight` | 宣传片缩成小窗，加两行大字关键词 |
| `card` | 整屏数据卡（参数 / 对比 / 柱状 / 时间线），带本地动画 |
| `stat` | 宣传片压暗，中央大数字从 0 滚到目标值，可带一行注释 |
| `concept` | HyperFrames 概念动画，场景包括电池包、补能、加速、尺寸、激光雷达、芯片、对比 |

- 面板、卡片、大数字上的每个数字都会逐行对照事实核对（`cards.ground`）。核不过时先尝试救回（改成面板或单行），救不回才退回 `broll`。
- **节奏硬约束**（`rhythm.py`）：每 5–6 秒必须出现一次信息层变化，`broll` 的拍数占比和秒数占比都超过三成才算超标。体检结果写进 `rhythm.json`。
- 概念动画有下限：`min(6, max(3, round(拍数 × 0.13)))`。不够时把 `panel` / `card` 升级成概念动画，前提是关键词命中场景，配错图宁可不配。
- 每个数字旁边都标口径（如「CLTC · 标准版 | 官方 / 媒体 / 推算」），底部压一行来源。这是本片最难被抄走的东西。

### 概念动画（`motion/`，HyperFrames：HTML + GSAP → mp4）

- `motion/scenes/*.html`：7 个场景专用模板（`studio`，默认），用实车棚拍图做标注，或画 X 光扫描和引线。
- `motion/templates/*.html`：4 套通用模版，分别是 `cinema`、`blueprint`、`racing`、`editorial`，风格参照懂车帝和汽车之家官方动画。已退役的模版 id 会自动回落到 `studio`。
- `_viz.js` 绘制 7 种场景图形，刻度取自 `vocab.concept_ranges`，没有真实比例就不画数量图。每行数据的出现时间对齐到旁白念出那个数字的时刻（`explainer.mark_reveal_times`）。
- 渲染结果按模板、数据、时长和底图缓存在 `data/_cache/motion/`。GPU 挂起时自动切换到软件渲染，也可以设 `MOTION_BROWSER_GPU=off` 强制软件渲染。

### 素材池（`pipeline/library/`）

**先攒、再切、再看、最后铺**，按车型存在 `data/library/<车型>/`，跨项目复用。

1. **攒**：**官方号优先**。用 B站空间接口按官方账号拉投稿（`official.bilibili_official`），官方源最多 8 个；有 4 个以上官方源时，第三方源限 3 个。再加上手动贴的链接和官方图库。另有**官网发布会回放**：YAML 的 `launch` 登记回放页（或 `launch_list` 登记官网直播列表，自动找标题含车型名的发布会），解析出 1080p 无水印的 m3u8 直链。回放是舞台讲解加 PPT 加官方渲染片，选料时会避开大字 PPT 页、讲解口播段和黑场。
2. **切**：用 ffmpeg 场景检测，按原片自己的剪辑点切段。
3. **看**：每段抽一帧给视觉模型打标签，标视角、是不是这台车、有没有字幕、水印或主持人。为了省钱，废段率高的源提前停，可用背景攒够就停，近重复的段直接继承标签。
4. **铺**（`library.fill`）：2–4 秒一刀，排序依次是确认本车的干净视频、官图、带字幕的段（裁掉底部）、有主持人的段。第三方视频裁掉四角的水印。开场钩子只用确认本车的素材。近重复簇在最近 6 刀里不复用，不连续两刀同一视角。旁白点名某个部件时，不配其它部件的特写。

```bash
python -m app.pipeline.library build 小米YU7 --brand 小米         # 构建 / 续建（--category baby_long 换品类）
python -m app.pipeline.library add 小米YU7 <链接>...               # 加自动搜不到的素材（抖音只能走这里）
python -m app.pipeline.library add-images <主体> <图片|详情页>... --category baby_long
python -m app.pipeline.library show 小米YU7                        # 统计（含授权汇总）
python -m app.pipeline.library sheet 小米YU7 [--usable]            # 导出联系表，人工过一遍标签
python -m app.pipeline.library license 小米YU7                     # 列出各源的授权状态
python -m app.pipeline.library license 小米YU7 --source <id|地址> --status allowed \
    --scope background --expires 2027-01-01 --proof "授权邮件 2026-10-30" --review approved
```

**素材授权。** "公开""官方号发布""能在线播放"都不等于允许二次剪辑发布。授权不明的源照常下载、分析，但**取材**（`library.fill` / `long_take`）要过闸门。每个源有授权状态：`unverified` 未核验、`pending` 待确认、`allowed` 允许使用、`restricted` 限制使用（只许 `--scope` 里列的用途，没写就只许背景）、`denied` 禁止使用、`expired` 授权过期（到期自动判定）；审核 `rejected` 的源一律不取。没人工标过的按来源推断：车企官网视频（含官网发布会回放页）和官方图库是 `restricted`，B站 / YouTube / 手动链接是 `unverified`。

- 闸门由环境变量 `LICENSE_GATE` 控制。默认 `warn`：不拦，只在使用记录里标出授权状态（存量素材池几乎全是未核验，直接拦会让出片没有背景）。核验完常用来源后改成 `enforce`，授权不明、过期、禁止、用途不符的素材就不再进成片。
- 使用记录：每拍的 `beats/NNN.json` 带每段素材的原始来源地址、平台和取材时的授权状态；渲染完汇总成项目下的 `materials_used.json`，其中 `uncleared` 是授权没核验的来源，发布前复核。收到版权投诉时用 `explainer.projects_using(来源地址, 项目 id 列表)` 反查哪些成片用过。

**画面质量的上限是素材池。** 项目页会显示「确认本车」视频的秒数；少于 180 秒时会提示，并提前重新找源。

懂车帝图库从 2026-10 起需要登录：跑 `python -m app.cli ops login dongchedi` 扫码，登录态存在 `data/_browser/dongchedi.json`。

### 封面（`pipeline/cover_art/`）

全站只有一套版式，方便观众认出是同一个号：浅色影棚底、左上角超大粗黑主标题、强调色带副标题（主论点）、车名胶囊、右下角署名。横屏出图后，自动再补一张 3:4（小红书 / 抖音网格）和一张 4:3。

车的图片有三级来源：

1. **真车抠图（首选）**：用素材池里的白底棚拍官图抠出车身，放到方舟 Seedream 生成的空影棚底上。影棚底按色调和画幅缓存，所有项目共用。
2. **AI 生图兜底**（`COVER_AI_CAR`）：拿官方图做参照，图生图出一台白底车，过四道质检门（能抠图 / 朝向对 / 画面干净 / 和官方图是同一款），任何一道拿不到结论都判不通过。用了 AI 车的项目，简介里会自动加一句声明。
3. **老模板**（`narration.make_cover`）：只用来保证封面永远不会拦住成片。

标题按像素宽度自适应换行，不会把一个词截成两半。汽车之家图上的车牌 logo 在封面上会被抹掉。

```bash
python -m app.pipeline.cover_art --project p_xxxxxxxx    # 只重出封面
python -m app.pipeline.cover_art --all
```

### 虚拟主持人「柒哥」（`pipeline/host.py`，默认开）

- 观众要看到一个固定的「人」才有关注的理由。Q 版角色只在「轻包装」视觉包里出现，位置是竖屏数据区左侧；卡片、概念动画、数字卡和面板段落会让开。
- 口型按旁白逐帧音量切换（闭 / 半张 / 张嘴），旁白间隙闭嘴，每 3–5 秒眨一次眼。合成时只多一层 overlay，失败会自动去掉主持人重试。
- 素材在 `app/assets/host/qige/`（4 张透明 PNG），由 `scripts/host_sprites.py` 调 Seedream 图生图后抠图、对齐得到；换角色就重跑 `candidates` → `poses`。
- 封面署名旁有角色头像。开了主持人后，音色维度不再参与探索，始终是同一个声音。
- `HOST_ENABLED=0` 可以整体关掉。

### 栏目与期号（`pipeline/series.py`）

- 选题按发布日的选题类型挂栏目：车型 → 「柒哥一分钟看车」，价位段 → 「柒哥帮你挑」，热点 / 快反 → 「柒哥聊热点」。栏目名写在品类 YAML 的 `vocab.series` 里。
- 期号存在项目 variant 里，等于同栏目里有效项目的最大期号 + 1；返工沿用原项目的期号。
- 有栏目时，结尾固定为「下期预告 + 请关注」，封面角标写「栏目名·第N期」，标签里带栏目名。
- **抖音「合集」需要你自己在创作者中心建好**（名字和栏目名一致）。代码不会建合集，但栏目片发出去 30 分钟后，发布员会把它加进同名合集（审核中搜不到就隔 2 小时再试，最多 6 次，结果记在项目目录 `douyin_collection.json`）。`DOUYIN_COLLECTIONS=0` 关掉。

### 旁白与 BGM（`pipeline/narration.py`）

- TTS 不做句子缓存，每次确认都整段重新合成（缓存会把语气不对的音频一直复用）。字幕用原稿（阿拉伯数字、kWh），TTS 用规范化后的文本，并按 `vocab.pronounce` 纠正读音。
- BGM 来源：方舟套餐没有音乐模型，所以从 Mixkit 自动收集免费可商用的曲子，放在 `data/bgm/<品类>/`，许可证记在 `_licenses.json`。也可以把自己的曲子放进 `BGM_DIR`。`BGM_AUTO_COLLECT=0` 关闭自动收集。

### 磁盘与缓存（`app/maintenance.py`）

`data/` 只会涨。TTS 和概念动画缓存有体积上限（LRU）；成片、封面、脚本、分镜永不自动删，素材池只能显式驱逐，共享 BGM 曲库默认不清。

```bash
python -m app.maintenance report          # 看体积分布
python -m app.maintenance prune           # 按策略清理（缓存按龄 + 临时物）
python -m app.maintenance prune --dry-run # 只报告不删
```

### 成片精修（`pipeline/refine.py`，默认关）

`OPENFILM_ENABLED=1` 后，可以用 `team plan refine` 把成片导出成 OpenFilm 项目，在 Studio 里改字幕，再读回改动：应用时改 `narration.json` 和 ASS 里的字，用我们自己的合成重出成片，OpenFilm 不参与渲染。

---

## 事实与合规

### 事实（`pipeline/intake.py`）

- 每条事实都带 `scope`（`company` / `product` / `industry`）、`basis`（口径）、`source_kind`（官方 / 媒体 / 推算），以及来源工具、查询串和取数日期。
- **推算事实**（`derive.py`）：马力换算千瓦、充电倍率、百公里电耗等。脚本里引用推算数字时必须写「约」或「粗算」。
- **旧款年份去重**（`mark_stale_years`）：新款改了同一个参数时，旧款的那条事实停用。懂车帝的在售车型表事实不参与停用。
- **竞品对比事实**（`compare_with`）：一条事实里同时写清两台车的同一维度，只能用在对比段。只讲别家车的事实直接丢弃。
- 超过 12 个月的参数必须注明年份，并降为 `low` 置信度。所需层级的事实少于 3 条时，界面会提示补料。

### 合规与质量 lint（`script_gen`）

| 判据 | 级别 |
|---|---|
| 含数字但没有事实引用 / 引用了不存在的事实 | error |
| 品类禁用词、广告法绝对化用语、术语写错（`term_lint`） | error |
| 开场第一句是套话或超过 18 字（只查开场段） | error |
| 空洞评价（「很猛」「闭眼入」）、贬低竞品、拿厂商口径当对比论据 | error |
| 对比事实出现在本车段落、横评里引用了别家车的事实 | error |
| 同一参数出现两个取值（`conflict_lint`）、充电区间没说明（`range_lint`） | warning |
| 推算数字没写「约」、硬料没用上、对比段没点名对手 | warning |
| 数字后面没跟「所以呢」、没有立场、没讲原理、缺少口径 | warning |
| 同一事实或数字反复出现、结论段没回扣主论点、结尾没有行动 | warning |

模型偶尔整篇用中文数字写稿来绕过数字 lint，所以 lint 前会先统一转成阿拉伯数字（`grounding.arabicize`）。**仍然拦不住的是编出来的定性缺点**（如「天际屏反光」），这类问题要靠成片闸上的人工把关。

---

## 发布与数据

页面：分发台 `/publish`、数据看板 `/analytics`、团队 `/team`。

| 平台 | 发布通路 | 数据来源 |
|---|---|---|
| 抖音 | 创作者中心网页版（浏览器自动化）；有企业资质时可走开放平台 `create_video` | 创作者中心作品列表接口（完播率、2 秒跳出、涨粉等） |
| 小红书 | 浏览器自动化，支持视频和图文笔记 | 后台页面文字解析 |
| B站 | 创作中心 Web 投稿（Cookie） | 公开接口 `archive/stat` |
| YouTube | Data API v3 + OAuth | `videos.list` |
| 视频号 | 浏览器自动化 | 助手页面文字解析 |

- **发布是任务，不是一次函数调用。** 每次发布写一条 `publications` 记录，状态依次是 `pending → uploading → submitted → published`，失败会进 `failed` 并按次数重试。唯一键是（项目, 账号, 画幅, 分件），保证不会重复发；进程重启后任务还在。同一账号的任务严格串行，跨账号可以并行。
- 有 `scheduled_at` 的任务到点才会被领取。账号被合规审核官暂停时，它的任务都不领。
- 文案由 `publish/metadata.py` 生成：按平台字数上限裁标题，不切在词中间；简介带上免责声明和素材来源；发布前会再跑一遍禁用词检查。
- **标题必须带车型名**（全名、型号或车系都算，只带品牌不算），这样才能吃到抖音的搜索流量。标题最多 20 字。标签按「车型 → 栏目 → 车型+怎么选 → 事实主题 → 品类通用词」的顺序排，抖音只取前 5 个。
- 浏览器登录态存在 `data/_browser/<平台>.json`，跑 `python -m app.cli ops login <平台>` 扫码一次即可。登录过期时，相关角色会停下并提示你重新登录，不会反复重试。
- 凭据存在 `data/accounts.json`，对外接口只返回 `has_credential` 和末 4 位。应用级密钥放 `.env`。
- **缺失的数据就是 None，不用 0 顶替。** 0 和「没权限」在看板上是两回事。

---

## 接口后端与成本

所有外部能力都走 `providers/cli.call(工具名, 参数)`，实际去向是火山方舟 Agent Plan（`providers/direct.py`），用专属 `ARK_API_KEY`：

- **配音**：豆包 seed-tts-2.0（`ark_tts.py`）。**生图**：Seedream（`ark_image.py`，模型 `IMAGE_MODEL`，默认 `doubao-seedream-5-0-flash`，封面影棚底、AI 车、图生图参考图都走它）。**图片理解**：`ARK_VLM_MODEL`。**搜索**：豆包搜索（`ark_search.py`），**专业数据集**：`ark_datapro.py`。
- 图片检索走 Bing。同花顺、企查查、音乐、语音识别套餐里没有，这几个来源会记为失败，其余照常。BGM 见上文。
- 文字:全部由 Claude Code 会话写,不走接口,也不进 `llm_calls` 账本。
- 自检命令：`python -m tests.verify_direct`（方舟各能力各发一次）。

⚠️ 套餐接口的路径里带 `/plan`，不要和按量接口混用，否则会产生额外费用。

**成本**：界面上的金额是按标价折算的**等效用量**（`costs.py`），不是账单。每个项目有额度上限（`quota_budget`），花钱的步骤在调用前先预留额度，超限时项目转入 `PAUSED_BUDGET`，不算失败。`python -m app.cli ops budget <pid> <上限>` 提高上限后，再 `step` 接着跑。

---

## 目录结构

```
app/
  cli/               Claude 用的工具层 python -m app.cli（main / ops / team），JSON 输出
  main.py            FastAPI 应用装配与页面路由（只读看板）
  routes/            按领域拆出的只读路由：projects / library / publish / team
  background.py / worker.py   worker 的后台循环：jobs、发布、指标、团队机械角色
  maintenance.py     磁盘与缓存清理
  config.py          配置（.env）
  models.py / state.py / db.py   领域模型、状态机、SQLite（运行态）+ JSON（可编辑内容）
  costs.py           等效用量估算与额度
  llm/               交接 handoff（NeedsClaude / ClaudeHandoff）、看图通道、调用账本 ledger
  providers/         外部通道：cli / direct / 素材源 / 热点 trends / 车型表 car_lineup / BGM / 浏览器抓取
  categories/        品类规格 spec、Profile、构建与校验 build（profiles/*.yaml）
  pipeline/
    orchestrator.py      流水线编排与门禁
    topics.py            热点选题
    intake.py / derive.py / grounding.py   事实采集、推算、数字与口径工具
    script_gen/          脚本生成 + 全部 lint（prompt / hook / segments / lint_*）
    explainer/           逐拍版式、核对、时长、渲染、合成（planning_a/b / beat_render / ffmpeg 等）
    rhythm.py            节奏体检
    variety.py / looks.py   开场结尾变体、视觉包
    cards.py / overlays.py / overlays_portrait.py / hud.py   本地绘制的叠加层
    motion.py / motion_assets.py / concept_styles.py         概念动画
    library/ / vision_verdict.py / logo_detect.py            素材池（含授权闸门 licensing.py）
    narration.py / voice_qa.py / render.py / final_qa.py / timeline.py   旁白、质检、ffmpeg 合成、成片 QA、字幕
    refine.py            成片精修（OpenFilm）
    cover_art/ / packaging.py / repurpose.py                 封面、标题包装、一稿多发
    aspect.py            画幅规格（横 / 竖的唯一来源）
  team/              AI 团队：各角色 + scheduler（只跑机械角色）+ features/stats/playbook（复盘统计）+ views
  publish/           多平台发布：适配器契约、账号、文案、发布任务、浏览器会话、platforms/
  metrics/           数据抓取、快照、聚合
  db/                SQLite 访问层（按表拆分）
  web/               Jinja2 模板 + 原生 ES Module（零构建）
motion/              HyperFrames 子工程：_shell.html / _lib.js / _viz.js / scenes / templates / regress
scripts/             ensure_server / restart_server / serve.ps1、session_brief.py（SessionStart hook）、motion_regress.py 等
tests/               pytest 用例 + verify_*（花钱自检）+ probe_*（网络探针）+ golden/
data/                运行数据（gitignore）：projects / library / _cache / _browser / bgm / logs
```

---

## 测试

```bash
python -m pytest tests/ -q                     # 单元测试，不联网、不花额度
python -m pytest tests/test_full_pipeline.py -q   # 端到端：走真的状态机与 lint
python -m tests.verify_direct                  # 方舟自检（花少量额度）
python -m tests.verify_number_grounding        # 核对脚本数字是否真在引用的事实里
ruff check app tests
npm run check                                  # 前端：eslint + tsc(checkJs) + vitest
```

- 调用 `orchestrator.create_project` 的测试必须用 `fresh_db` fixture，否则会往真实库里写数据。
- 不要并行跑两个 pytest，它们会互相污染 `data/`。确实要并行，就给每个进程单独的 `DATA_DIR`。
- 发布相关的测试一律不发真稿，走 fake adapter 和样例 JSON。

**概念动画渲染回归**：改了模版或骨架后跑一遍。基线存的是原始像素的哈希。这个回归只能在装了 HyperFrames、Chrome 和中文字体的本机上跑，别放进 CI。

```bash
python scripts/motion_regress.py                  # 和基线逐像素比
python scripts/motion_regress.py --save-png out/  # 顺便存 PNG 肉眼看
python scripts/motion_regress.py --update         # 确认改动后重建基线
```

**检查成片**：

```bash
ffmpeg -v error -i output.mp4 -f null -
```

有输出就说明视频有坏帧。音频空洞要另外用 ffprobe 看包的时间戳，间隔大于 0.05 秒就算空洞。

---

## 已知限制与注意事项

- **闭环还没被真实数据转过。** 打法手册要等每个取值都有 3 条以上带 24 小时数据的作品才会出结论。单账号日更时，需要几周的积累。
- **以下真实路径还没跑过，第一次用时要盯着**：小红书图文上传、评论回复的真实发送、对标账号抓取、多车横评的完整一条。
- **活跃官的"对外互动"已经在真实账号上跑过**：点赞、分享（复制链接）、关注都验证过了；**评论那次没发出去** —— 抖音弹了二次验证遮罩（`#uc-second-verify`）把点击吃掉了。代码现在认得这个遮罩，撞上就停当天、等人处理（见 `app/publish/platforms/douyin_outreach.py`）。抖音网页版的**作品详情页没有评论输入框**，能评论的是推荐流弹层 `?modal_id=`，页面一改版就得跟进。
- **平台接口全是逆向得来的**，包括 B站投稿、抖音创作者中心、小红书和视频号后台，平台一改版就得跟进。解析失败会明确报错并降级，不会假装成功。
- **登录态会过期**，涉及抖音、小红书、懂车帝、YouTube cookies。B站空间接口探测几次就会被限流 30 分钟以上，测试时别反复请求。
- **素材决定画面上限**：新车和小众车的官方素材少。素材池可能混进标错车型或带主持人的片段，建池后先看一眼联系表。
- **Windows 环境的坑**：
  - `python -c` 参数里的中文会乱码，改用 UTF-8 脚本文件。
  - 临时脚本别用标准库模块名命名。
  - 用 curl 访问本机服务时加 `--noproxy '*'`。
- 母婴品类的原理清单和推算规则还没补齐；美妆、数码、家居还没做，可以从 `git show 9b7e42f:app/categories/profiles/` 里的旧草稿起步。
