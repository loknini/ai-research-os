"""Bind a paper delegation to the ordered records shown on the originating branch."""
from __future__ import annotations

import re
import unicodedata

from .workspace_references import branch_workspace_refs


class PaperClarification(Exception):
    def __init__(self, message: str, candidates: list[dict] | None = None):
        super().__init__(message)
        self.candidates = (candidates or [])[:20]


_NUMBER = r"[\d零〇一二两三四五六七八九十百]+"
_ORDINAL = re.compile(rf"第\s*({_NUMBER})\s*篇(?!笔记)")
_DEICTIC = re.compile(r"(?:这|那)(?:一|些|几)?篇(?!笔记)|(?:这|那)(?:份|个)论文")
_LIST_GROUP = re.compile(
    rf"(?:前|后|最后)\s*{_NUMBER}\s*篇|第{_NUMBER}篇?\s*[-至到]\s*第?{_NUMBER}篇|"
    rf"第{_NUMBER}\s*[、和及与]\s*{_NUMBER}篇|第{_NUMBER}篇?\s*(?:或(?:者)?|还是)\s*第?{_NUMBER}篇"
)


def _number(value: str) -> int:
    if value.isascii() and value.isdecimal():
        return int(value) if len(value) < 6 else 0
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    # Chat displays at most 400 records. Only canonical 1–3 digit ordinals are needed.
    if not re.fullmatch(r"[一二两三四五六七八九]百(?:零[一二三四五六七八九]|"
                        r"[一二三四五六七八九]十[一二三四五六七八九]?)?|"
                        r"[一二三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九]", value):
        return 0
    total = digit = 0
    for char in value:
        if char in ("十", "百"):
            total += (digit or 1) * (10 if char == "十" else 100)
            digit = 0
        else:
            digit = digits[char]
    return total + digit


async def resolve_branch_papers(space: str, conversation: str, message: str, text: str,
                                allowed_tools: set[str]) -> list[str] | None:
    query = re.sub(r"《[^》]*》", "", unicodedata.normalize("NFKC", text))
    query = re.sub(rf"第\s*({_NUMBER})\s*(?=[、和及与]\s*第)", r"第\1篇", query)
    ordinals = _ORDINAL.findall(query)
    group = _LIST_GROUP.search(query) or re.search(r"(?:这|那)(?:些|几)篇", query)
    if not (ordinals or group or _DEICTIC.search(query)):
        return None
    refs = await branch_workspace_refs(space, conversation, message, allowed_tools)
    papers = refs.get("papers") or []
    candidates = [row for row in papers if row]
    if group:
        raise PaperClarification("请用完整题名或清单序号指定要研读的论文。也可以从清单选择一篇。", candidates)
    if ordinals:
        ids = []
        for ordinal in ordinals:
            index = _number(ordinal) - 1
            if not 0 <= index < len(papers) or not papers[index]:
                raise PaperClarification(f"当前分支展示的清单中，第{ordinal}篇不存在或已不可用。请重新选择。", candidates)
            ids.append(papers[index]["id"])
        return list(dict.fromkeys(ids))
    if "focusPaper" in refs:
        if refs["focusPaper"]:
            return [refs["focusPaper"]["id"]]
    elif len(papers) == 1 and papers[0]:
        return [papers[0]["id"]]
    raise PaperClarification("请指定要研读的论文，可选择清单中的一篇，或提供完整题名或 arXiv ID。", candidates)


_NOTE = re.compile(
    r"(?:保存|存|记|写|记录|整理|创建|生成)(?:成|为|到|入|进|下|在|一[份篇条个]|我的|个人|知识|研究|研读|阅读|\s)*笔记"
    r"|\b(?:save|write|create)\s+(?:(?:it|the (?:result|report))\s+)?(?:as |to |in )?(?:my |a )?notes?\b",
    re.I,
)
_QUOTED = re.compile(
    r'''```[\s\S]*?(?:```|$)|`[^`\n]*`|《[^》]*》|“[^”]*”|‘[^’]*’|「[^」]*」|"[^"\n]*"|(?<!\w)'[^'\n]+'|^\s*>[^\n]*''',
    re.M,
)
_NOTE_DISCUSSION = re.compile(
    r"解释|举例|示例|假设|假如|考虑|原文.{0,6}(?:说|提到|要求)|作者.{0,6}(?:说|提到|要求)|"
    r"(?:是否|要不要|怎么|怎样|如何|能否|可以)(?:把|将)?(?:结果|报告|结论)?(?:自动|直接|手动)?\s*$|"
    r"\b(?:explain|suppose|example|how to|whether to|the paper says)\b", re.I,
)
_NOTE_NEGATED = re.compile(
    r"(?:不用|不要|不必|无需|别|不许|不能|不需要|不想|不|do not|don't|never)"
    r"\s*(?:把|将|内容|结果|报告|结论|我的|我|帮我|额外|另外|自动|再|先|直接|单独|也|都|\s)*$", re.I,
)
_NOTE_DIRECTIVE = re.compile(
    r"(?:^|请(?:你)?|希望你|帮我|替我|记得|务必|并|也|顺便|再|后|时|最后|\band\b|\bthen\b|\bplease\b)"
    r"\s*(?:(?:把|将)(?:这份?|这篇|本次|此次|研读|研究|分析|最终|的)*(?:结果|总结|报告|结论|内容)|自动|直接|另外|单独|\s)*$", re.I,
)


def unquoted_instruction(text: str) -> str:
    """An example, title or excerpt embedded in a request cannot authorize an action."""
    return _QUOTED.sub(" ", text).strip()


def requests_note_delivery(text: str) -> bool:
    intent = False
    for sentence in re.split(r"[；;。！？!?\n]", unquoted_instruction(text)):
        if re.search(r"如果|假如|假设|要是|\b(?:what if|suppose|if)\b", sentence, re.I):
            continue
        for clause in re.split(r"[，,]|并且|并(?=保存|存为|记到|写入)|然后", sentence):
            for match in _NOTE.finditer(clause):
                before, after = clause[:match.start()], clause[match.end():]
                if _NOTE_DISCUSSION.search(before) or re.match(r"(?:的?(?:方法|示例|流程|意思)|是什么意思|吗|么)", after):
                    continue
                if _NOTE_NEGATED.search(before):
                    intent = False
                elif _NOTE_DIRECTIVE.search(before):
                    intent = True
    return intent


def review_focus(text: str) -> str:
    focus = re.search(r"(?:重点|着重|特别)(?:关注|分析|研究|说明|看)?\s*[:：]?\s*([^，,；;。！？\n]{1,240})",
                      unquoted_instruction(text))
    return focus[1].strip() if focus else ""
