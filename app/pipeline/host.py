"""虚拟主持人「柒哥」的贴图:封面署名旁的头肩像用它(`cover_art.layout._host_badge`)。

素材(`app/assets/host/<id>/` 的 closed / half / open / blink 四张透明 PNG)由
`scripts/host_sprites.py` 一次性生成。

成片里常驻角落、嘴型跟旁白动的主持人层只有旧合成(`render.compose`)画过,
剪辑重构阶段 1 随旧合成一起退役;Remotion 主合成没有主持人层。
"""
from __future__ import annotations

from pathlib import Path

from .. import config

ASSET_ROOT = Path(__file__).resolve().parents[1] / "assets" / "host"
STATES = ("closed", "half", "open", "blink")


def sprite_dir(host_id: str | None = None) -> Path:
    return ASSET_ROOT / (host_id or config.HOST_ID)


def available(host_id: str | None = None) -> bool:
    d = sprite_dir(host_id)
    return all((d / f"{s}.png").is_file() for s in STATES)
