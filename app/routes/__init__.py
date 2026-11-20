"""按业务域拆分的路由。main.py 只负责装配。

Web 是只读看板:项目的推进、门禁、改稿、换刀、发布都在 Claude Code 会话里经
`python -m app.cli` 完成(自审和硬校验才不会被绕过)。新增路由只加 GET。
"""
