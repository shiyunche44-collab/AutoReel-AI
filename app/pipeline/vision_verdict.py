"""视觉判定的共用底座:逐张问视觉模型,它先写描述、再按规则自己给结论 JSON。

素材池打标签(`library.tag_items`)、成片质检(`cut_review`)走这条路。

⚠️ 这套形状是被视觉问答工具的几条实测行为逼出来的:

1. 一次给多张图,它**只描述第一张** —— 所以每张图单独问一次。
2. 只说"输出 JSON"时,它自己的判定比我们的规则严得多 —— 实测把"汉 DM"判成
   不是"汉 EV 2026"、因为看不出年款就判 false,一次剔掉 10 张里的 8 张。原来的
   解法是让它只写散文、再交给文字模型按保守规则转;文字模型撤掉后(Claude 是唯一的
   文字大脑,Python 里不再有文字模型),改成把**同一份规则**连同"先描述、后结论、
   看不出来按没说清处理"的要求一起写进看图提示词(`SELF_VERDICT`)。
3. 它还会**只**回一段 JSON、一句描述都没有 —— 实测小米 YU7 一项目里,网页截图、
   海报、被裁的图全是这样混进成片的。没有描述的结论不可信,所以这类回答**追问一次**;
   追问后仍然没有描述,这张图就没有结论(由调用方按保守原则保留)。

任何一步失败,对应的图只是"没有结论"。
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..providers import images

#: 逐张提问的并发数。视觉问答走 CLI 子进程,开太多会被限流
WORKERS = 8

#: 单张看图的超时(秒)。回答带描述和结论,比只写描述长
DESCRIBE_TIMEOUT = 300


def parse_verdicts(text: str) -> list[dict[str, Any]]:
    """从自由文本里抠出 JSON 数组。解析不出来就返回空列表。

    故意保守:抠不出来就返回空,让调用方按"未校验"处理。**绝不猜** ——
    把解析失败当成"全部不合格"会把素材层变成新的失败源。
    """
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return []
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _verdicts_block(text: str) -> tuple[int, dict[str, Any] | None]:
    """找回答里**最后一个** `{"verdicts": [...]}` 对象。返回 (起始下标, 对象);没有返回 (-1, None)。"""
    dec = json.JSONDecoder()
    at = text.rfind('"verdicts"')
    while at != -1:
        start = text.rfind("{", 0, at)
        if start == -1:
            break
        try:
            obj, _ = dec.raw_decode(text, start)
        except (json.JSONDecodeError, ValueError):
            obj = None
        if isinstance(obj, dict) and isinstance(obj.get("verdicts"), list):
            return start, obj
        at = text.rfind('"verdicts"', 0, at)
    return -1, None


def parse_one(text: str) -> dict[str, Any] | None:
    """从单张图的回答里抠出判定对象。

    优先取 `{"verdicts": [...]}` 的第一项;否则数组取第一项,带 `problem` 的对象直接用。"""
    _, block = _verdicts_block(text)
    if block is not None:
        first = next((v for v in block["verdicts"] if isinstance(v, dict)), None)
        if first is not None:
            return first
    found = parse_verdicts(text)
    if found:
        return found[0]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) and "problem" in data else None


#: 接在看图提示词后面:先描述、再按规则给结论。规则文本原样拼接(里面可能有花括号,不走 format)
#: 实测回答超过约 80 秒会变成空内容,所以描述要短
SELF_VERDICT = ("\n\n---\n先按上面的要求用中文描述画面,**每条一句话,不要展开**。描述写完后,"
                "**另起一行**按下面的规则"
                "给出结论 JSON,放在回答最末尾。规则原本写给\"把视觉模型的描述转成结论\"的人:"
                "这里的\"描述\"就是你上面写的文字,\"视觉模型\"就是你自己;只有这一张图,"
                "index 填 1。规则要求保守、只依据明确写出的内容,你也照办:看不出来的按规则里"
                "\"没说清\"处理,**不要因为看不出年款、版本、配置就判不是**。\n\n规则:\n")

#: 回答只有 JSON、没有描述时追问用的后缀。
PROSE_RETRY = ("\n\n上一次你只给了 JSON 结论,没有任何描述。这次先用几句中文逐条描述你在图里"
               "看到了什么:主体是什么、有哪些文字、主体是否完整;描述写完再按规则给 JSON。")


def describe_each(urls: list[str], prompt: str | Sequence[str], errors: list[str], *,
                  what: str = "图") -> list[str]:
    """每张图单独问一次视觉模型。单张失败只记一条,返回空串(= 这张没有结论)。

    `prompt` 可以是一个(所有图共用)或与 `urls` 对齐的一组。
    """
    if not urls:
        return []
    prompts = [prompt] * len(urls) if isinstance(prompt, str) else list(prompt)

    def _one(pair: tuple[str, str]) -> str:
        url, text = pair
        try:
            # 先描述再给结论,一张要 30–80 秒;并发时超时会被当成空回答(实测 32 张空了 17 张,
            # 单独重问都正常):放宽超时,空了重问一次
            return (images.describe([url], text, timeout=DESCRIBE_TIMEOUT)
                    or images.describe([url], text, timeout=DESCRIBE_TIMEOUT))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"视觉判定调用失败(该{what}保留):{str(exc)[:120]}")
            return ""

    with ThreadPoolExecutor(max_workers=min(WORKERS, len(urls))) as pool:
        return list(pool.map(_one, zip(urls, prompts)))


_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*[\[{].*?```", re.DOTALL)
_VERDICT_OBJ_RE = re.compile(r"\{[^{}]*\"(?:problem|is_target_model|subject_whole)\"[^{}]*\}")


def strip_verdict_json(text: str) -> str:
    """去掉回答里的 JSON 结论,只留对画面的描述(用来判断"有没有描述")。"""
    start, _ = _verdicts_block(text)
    if start != -1:
        text = text[:start]
    text = _FENCED_JSON_RE.sub("", text)
    text = _VERDICT_OBJ_RE.sub("", text)
    return text.strip().rstrip("`").strip()


def judge(urls: list[str], prompt: str | Sequence[str], system: str,
          errors: list[str], *, what: str = "图",
          contexts: Sequence[str] | None = None,
          ) -> tuple[list[dict[str, Any] | None], list[str], dict[str, int]]:
    """逐张判定。返回 (与 urls 对齐的结论或 None, 原始回答, 结论来源计数)。

    `system` 是判定规则(要求输出 `{"verdicts": [{"index": n, ...}]}`),拼在看图提示词
    后面,视觉模型先描述再给结论。只有 JSON、没有描述的回答追问一次(见模块说明)。
    `contexts` 与 `urls` 对齐,逐图拼在提示词前面(如"这个镜头想要的画面"),空串不拼。
    """
    prompts = [prompt] * len(urls) if isinstance(prompt, str) else list(prompt)
    ctx = list(contexts or [])
    asks = [(f"{ctx[i]}\n\n" if i < len(ctx) and ctx[i] else "") + p + SELF_VERDICT + system
            for i, p in enumerate(prompts)]
    texts = describe_each(urls, asks, errors, what=what)
    bare = [i for i, t in enumerate(texts) if t and not strip_verdict_json(t)]
    if bare:
        again = describe_each([urls[i] for i in bare],
                              [asks[i] + PROSE_RETRY for i in bare], errors, what=what)
        for i, t in zip(bare, again):
            texts[i] = t
    verdicts: list[dict[str, Any] | None] = []
    for t in texts:
        # 没有描述的结论不算数
        verdicts.append(parse_one(t) if t and strip_verdict_json(t) else None)
    sources = {
        "json": sum(1 for v in verdicts if v is not None),
        "none": sum(1 for v in verdicts if v is None),
    }
    return verdicts, texts, sources
