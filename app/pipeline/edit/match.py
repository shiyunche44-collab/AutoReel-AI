"""剪辑 v2 的"语义配画面":每一刀按它念到的半句挑素材,并记下这一刀对没对上题。

**视角意图**(确定性):半句里的说法 → 想要的视角(`vocab.view_words`),
交给 `library.fill(views=...)`,命中视角的素材算对题、排在前面。
排序之外的挑选由 Claude 审片时看候选拼图钉选(`edit.project.set_pins`),不逐刀调文字模型。

对题判定(`judge`)写进时间线,汇总成"对题率",作为这一阶段的回归指标。
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ...categories import Vocab


def views_for(text: str, vocab: Vocab) -> set[str]:
    return vocab.views_in(text) if text else set()


def judge(text: str, item: Any, vocab: Vocab) -> tuple[bool, str]:
    """这一刀对没对上题。返回 (这半句有没有具体可看的东西, 对上的依据)。

    - 半句点到了视角 / 部件 → "需要对题";素材视角命中 → "view",素材描述里认出同一部件 → "detail";
    - 半句没点到任何可看的东西(观点、价格) → 不计入对题率。
    """
    if item is None:
        return bool(views_for(text, vocab) or vocab.detail_types_in(text)), ""
    want_views = views_for(text, vocab)
    want_detail = vocab.detail_types_in(text) if text else set()
    needs = bool(want_views or want_detail)
    if want_views and getattr(item, "view", "") in want_views:
        return needs, "view"
    if want_detail and vocab.detail_types_in(getattr(item, "desc", "") or "") & want_detail:
        return needs, "detail"
    return needs, ""


def match_rate(clips: Sequence[Any]) -> tuple[int, int]:
    """(对上题的刀数, 需要对题的刀数)。clip 带 `need` / `match` 字段。"""
    need = [c for c in clips if getattr(c, "need", False)]
    return sum(1 for c in need if getattr(c, "match", "")), len(need)
