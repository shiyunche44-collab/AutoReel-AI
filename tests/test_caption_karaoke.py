"""逐字点亮字幕(Remotion 优化阶段 3):`build_layer(chars=True)` 给量过逐字时刻的句子带 `ct`。"""
from __future__ import annotations

from types import SimpleNamespace

from app.pipeline import caption_layer as cl
from app.pipeline.edit import project as ep

TEXT = "零百加速只要五秒,比上一代快一秒"


def _cue(char_t):
    return {"start": 10.0, "end": 13.0, "text": TEXT, "char_t": char_t}


def test_ct_relative_to_each_piece():
    ct = [round(0.15 * i, 3) for i in range(len(TEXT))]
    cues = cl.build_layer([_cue(ct)], (1080, 1920), 30, (0, 0, 0), hot=False, chars=True)["cues"]
    assert len(cues) == 2
    for c in cues:
        text = "".join(w["text"] for w in c["words"])
        assert len(c["ct"]) == len(text)
        assert c["ct"][0] == 0.0
        assert c["ct"] == sorted(c["ct"])
    # 第二条从"比"开始:它的 start 就是"比"念出的时刻,ct 从 0 重新数
    second = cues[1]
    i = TEXT.index("比")
    assert second["start"] == round(10.0 + ct[i], 3)
    assert second["ct"][1] == round(ct[i + 1] - ct[i], 3)


def test_no_ct_without_measured_times_or_switch():
    ct = [0.1 * i for i in range(len(TEXT))]
    off = cl.build_layer([_cue(ct)], (1080, 1920), 30, (0, 0, 0), hot=False)["cues"]
    assert all("ct" not in c for c in off)
    unmeasured = cl.build_layer([_cue(None)], (1080, 1920), 30, (0, 0, 0), hot=False,
                                chars=True)["cues"]
    assert all("ct" not in c for c in unmeasured)
    stale = cl.build_layer([_cue(ct[:-2])], (1080, 1920), 30, (0, 0, 0), hot=False,
                           chars=True)["cues"]
    assert all("ct" not in c for c in stale)


def test_captions_for_follows_switch(monkeypatch):
    lk = SimpleNamespace(accent=(255, 90, 31))
    ct = [0.1 * i for i in range(len(TEXT))]
    monkeypatch.delenv("EDIT_V2_KARAOKE", raising=False)  # 默认开
    assert all("ct" in c for c in ep.captions_for([_cue(ct)], (1080, 1920), 30, lk, 20.0))
    monkeypatch.setenv("EDIT_V2_KARAOKE", "0")
    assert all("ct" not in c for c in ep.captions_for([_cue(ct)], (1080, 1920), 30, lk, 20.0))
