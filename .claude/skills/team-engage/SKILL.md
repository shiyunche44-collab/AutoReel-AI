---
name: team-engage
description: AutoReel AI 团队的评论巡检与分发。运营官拉新评论、分类、拟回复草稿交用户审，用户批过的才发；分发官给成片出小红书笔记和短切片。适用于定时任务巡检评论，或用户说"看看评论 / 回评论 / 出小红书 / 发切片"的时候。
---

# team-engage：评论巡检与分发

```bash
python -m app.cli team run engagement                  # 发已批的回复、拉新评论、改写回复草稿(会要你写字)
python -m app.cli team comments list [--state draft]   # 待审评论和草稿
python -m app.cli team comments edit <id> --reply "..." [--kind question|praise|argue|ad|other]
python -m app.cli team comments decide approve|skip|reset <id> [<id> ...]
python -m app.cli team comments topic <id> on|off      # 问题类评论进 / 出选题池
python -m app.cli team comments auto-thanks on|off     # 夸类模板感谢不等批就发
python -m app.cli team run repurpose                   # 分发官:成片进成片闸后出小红书笔记 + 竖版切片
python -m app.cli team terms <file.json>               # 记一批观众搜索词 [{"term","views","title"}]
```

## 评论

1. `team run engagement`。退出码 3 时，用 `ask show team <id>` 读提示词：它会给出评论列表、作品标题和能引用的事实，按要求逐条分类、拟回复，写好后 `ask answer team <id> <文件>`，再跑一次 `team run engagement`。
2. 回复以作者名义发出，所以：
   - **只引用提示词里给出的事实数字**。没有的数字就不写，改成反问或者"下期讲"。代码会把带了没来源数字的回复退回模板。
   - 杠精不对骂；广告不回；夸的简短道谢。
3. 然后 `comments list` 列给用户看草稿。**只有用户同意的才 `comments decide approve`**，批过的回复由下一次 `team run engagement` 发出。用户改了措辞，就先 `comments edit` 再批。
4. 观众问到的好问题，问用户要不要 `comments topic <id> on`，进了选题池主编排选题时会看到。

## 分发

- 成片进了成片闸后跑 `team run repurpose`。要写笔记正文时会退出码 3，回答方式同上。
- 衍生品和主片一起交 `team-slate` 的成片闸审，发布一样要等用户确认。

## 不做的

- 活跃官（去别人作品下评论、点赞、关注）默认不跑。只有用户明确要求时，才 `team active on` / `team run activator`。
- 登录态失效时 engagement 会跳过，报"登录失效"。这时请用户自己扫码重新登录（`python -m app.cli ops` 里有登录命令），不要重试。
