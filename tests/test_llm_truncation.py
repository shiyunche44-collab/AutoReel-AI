"""输出被长度上限截断时:`extract_json` 报清楚,不把内层对象当成整份返回。

2026-11-17:8 分钟横评(60 段)的脚本 JSON 被方舟默认的 4096 token 截断,
`extract_json` 捞到第一个段落,报成"缺少必需字段: segments, title, thesis"。
"""
from __future__ import annotations

import pytest

from app.llm.base import LLMOutputInvalid, extract_json

TRUNCATED = ('{\n  "title": "t",\n  "segments": [\n    {"section": "a", "text": "x", '
             '"fact_refs": ["f_1"]},\n    {"section": "b", "te')


def test_truncated_json_is_not_mistaken_for_inner_object():
    with pytest.raises(LLMOutputInvalid, match="不完整"):
        extract_json(TRUNCATED)
    with pytest.raises(LLMOutputInvalid, match="不完整"):
        extract_json("```json\n" + TRUNCATED)


def test_extract_json_still_finds_object_after_prose():
    assert extract_json('说明:用 { 开头。结果如下 {"a": 1}') == {"a": 1}
    assert extract_json('好的:\n{"a": {"b": 2}}\n以上') == {"a": {"b": 2}}
