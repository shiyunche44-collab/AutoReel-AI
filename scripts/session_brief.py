"""SessionStart hook: 开会话时列出卡着等 Claude 的项目和团队请求(纯文本,几行)。

`.claude/settings.json` 里挂着:`python scripts/session_brief.py`。出任何错都安静退出,
不挡会话启动。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> None:
    from app import db
    from app.llm import handoff

    lines: list[str] = []
    for r in db.list_projects(limit=50):
        pid, state = str(r["id"]), str(r["state"])
        asks = len(handoff.pending(pid))
        if asks or state in ("GATE_A", "GATE_B"):
            extra = f",{asks} 个请求待答" if asks else ""
            lines.append(f"- {pid} {state}{extra}:{r.get('title') or ''}")
    team = len(handoff.pending(handoff.TEAM_SCOPE))
    if team:
        lines.append(f"- 团队:{team} 个请求待答(python -m app.cli team status 看 pending_asks)")
    if lines:
        print("AutoReel 卡着等你的:")
        print("\n".join(lines))
        print("项目用 make-video skill 继续;门禁只在用户同意后 --confirm。")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        main()
    except Exception:  # noqa: S110 - hook 出错不能挡会话启动
        pass
