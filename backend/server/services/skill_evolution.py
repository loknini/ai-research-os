"""Compare a proposed workflow with this turn's available skills before saving it."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from scripts import database


_SKILL = r"(?:技能|skill\b|工作流|工作流程|评审流程|复用流程|个人方法)"
_WRITE = r"(?:保存|存成|存为|创建|新建|建立|做成|整理成|沉淀|固化|更新|修改|扩展|扩充|补充|新增|加上|添加|改成|改为|替换|记为)"
_DO_NOT_SAVE = re.compile(
    r"(?:只[在用限要]?|仅(?:限|在|供)?)(?:这|本)(?:一)?(?:次|轮)|(?:这|本)(?:一)?(?:次|轮)(?:临时|就好)|临时(?:使用|试|创建|建)|"
    r"(?:不必|不用|不要|无需|不需要|禁止|别|不想|先不|暂不)(?:再|自动|帮我|给我|用来|长期|永久|额外|另外|单独)*"
    r"(?:保存|存[为成档]|记住|记录|固化|持久|写入)|"
    r"\b(?:just this (?:once|time)|only (?:this|for this) (?:turn|time)|(?:do not|don['’]t) (?:save|remember))\b", re.I)
_NO_CREATE = re.compile(r"(?:不要|不用|别|不必|无需|不需要|不打算|先不|暂不)(?:再|另外|单独|重新|自动|总是|每次|都|帮我|给我)*(?:新建|新增|创建|另建)|"
                        r"\b(?:do not|don['’]t) create\b", re.I)
_NO_EDIT = re.compile(r"(?:不要|不用|别|不必|无需|不需要|先不|暂不)(?:再|自动|帮我|给我)*(?:修改|更新|改动|更改|扩展)|"
                      r"\b(?:do not|don['’]t) (?:update|modify|change)\b", re.I)
_DISCUSSION = re.compile(
    r"^(?:请问|我想知道|解释|演示|假如|假设|如果|如何|怎么|怎样|为什么|讨论|举例)|"
    r"(?:如何|怎么|怎样|是否应该|能否支持|能不能支持|为什么).{0,12}(?:创建|保存|修改|更新|记住)|"
    r"(?:有(?:哪些|几[个项])|列出|列举|查看|查找|搜索|看看).{0,30}(?:已保存|已创建|保存过|创建过|技能有哪些)|"
    r"(?:保存|创建|更新)(?:了|过)哪些|(?:是否支持|支持不支持).{0,16}(?:保存|创建|更新)|"
    r"\b(?:how (?:do|can|to)|what if|explain|suppose|example of|what skills|list (?:my |the )?saved skills)\b", re.I)
_PERSIST = re.compile(
    rf"{_WRITE}[^。！？\n]{{0,36}}{_SKILL}|{_SKILL}.{{0,20}}(?:加上|增加|加一|补充|更新为|改成|改为|替换|扩展为|保存下来)|"
    r"把.{0,25}(?:流程|做法|方法|步骤).{0,8}(?:存下来|保存|记下来|记住)|"
    r"(?:记住|保存|存下|记下)(?:刚才|之前|我|这|那|个|一|套|种|的|上述|上面|前面|整套)*(?:流程|做法|方法|步骤)|"
    r"(?:^|[。；，,\n]|请|记住|希望你|要求你)\s*(?:我|你|我们)?(?:以后|今后|往后|从今往后|下次起|每次).{0,65}"
    r"(?:都|要|先|检查|使用|沿用|复用|采用|按|增加|补充|默认|记得|加上)|"
    r"\b(?:save|create|extend|update|modify|revise|replace|add to)\b.{0,65}\b(?:skill|workflow)\b|"
    r"\b(?:from now on|going forward|whenever I|every time (?:I|you)|always use)\b", re.I)
_FOLLOWUP_EDIT = re.compile(r"^(?:请|麻烦|帮我|也|再|另外|还|顺便|给它|把它|这个)*"
                            r"(?:加上|加一|增加|补充|删去|改为|改成|替换|更新)|^(?:also add|add a step|change it|replace the step)\b", re.I)
_REPLACE = re.compile(r"替换|改写|重写|改成|改为|删(?:去|除|掉)|移除|不再|取代|\b(?:replace|rewrite|remove|change .+ to)\b", re.I)
_EDIT_TARGET = re.compile(r"(?:在|给|把|将).{0,10}(?:原有|已有|现有|这个|刚才的).{0,15}(?:技能|流程)|"
                          rf"(?:修改|扩展|更新|替换|改写).{{0,20}}{_SKILL}|\b(?:update|extend|revise) (?:my|the|this|existing)\b", re.I)
_STYLE_PREFERENCE = re.compile(
    r"^(?:请|以后|今后|默认|每次|回答时|回复时|都|要|只|用|使用|我(?:喜欢|希望)|你|一律|尽量|请你|以|总是|回答|回复|保持|[，,\s])*"
    r"(?:中文|英语|英文|简体中文|繁体中文|简洁|简短|精简|简明扼要|表格|列表|项目符号|markdown)"
    r"(?:回答|回复|作答|输出|格式|表达|一些|一点|即可|就好|[。！!\s])*$|"
    r"^(?:please )?(?:from now on[, ]+|always )(?:answer|reply|respond) (?:in (?:chinese|english)|briefly|concisely)[.! ]*$", re.I)
_PERSONAL_READ = "read_personal_skill"
_ASSESS = "assess_skill_change"
_SAVE = "save_personal_skill"


def _request_text(text: str) -> str:
    # Text presented as an example, code or a quote cannot itself authorize persistence.
    return re.sub(r'```[\s\S]*?(?:```|$)|`[^`\n]*`|“[^”]*”|「[^」]*」|"[^"\n]*"|^\s*>[^\n]*',
                  " ", text, flags=re.M).strip()


def allows_skill_save(text: str, *, has_focus: bool = False) -> bool:
    request = _request_text(text)
    if not request or _DO_NOT_SAVE.search(request) or _DISCUSSION.search(request) or _STYLE_PREFERENCE.fullmatch(request):
        return False
    # A prohibition on creation may accompany an explicit request to extend the original.
    positive = _NO_CREATE.sub("", _NO_EDIT.sub("", request))
    return bool(_PERSIST.search(positive) or (has_focus and _FOLLOWUP_EDIT.search(positive)))


def _key(value: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", value).casefold() if ch.isalnum())


def _terms(value: str) -> set[str]:
    tokens = set()
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", unicodedata.normalize("NFKC", value).casefold()):
        if word.isascii() or len(word) == 1:
            tokens.add(word)
        else:
            tokens.update(word[i:i+2] for i in range(len(word) - 1))
    return tokens


def _overlap(left, right) -> float:
    return len(left & right) / max(1, len(left | right))


@dataclass
class Assessment:
    name: str
    description: str
    instructions: str
    catalog: dict[str, int]
    candidates: dict[str, dict]
    close_ids: set[str]
    related: bool


@dataclass
class SkillTurn:
    space_id: str
    user_request: str
    available_tool_names: set[str]
    source_key: str = ""
    focus_id: str | None = None
    chat_anchor: tuple[str, str] | None = None
    read_versions: dict[str, int] = field(default_factory=dict)
    assessment: Assessment | None = None


def _ref(row):
    return {key: row[key] for key in ("id", "name", "description", "version", "enabled")}


def _error(code, message):
    return {"success": False, "error": code, "message": message}


async def assess_skill_change(turn: SkillTurn, *, name: str, description: str, instructions: str) -> dict:
    """Return a bounded shortlist; the calling model compares actual purpose and steps."""
    from ..tool_registry import get_tools

    turn.assessment = None
    if not {_ASSESS, "list_personal_skills"} <= turn.available_tool_names:
        return _error("SKILL_DISCOVERY_NOT_ALLOWED", "当前工具范围不允许比较个人技能。")
    name, description, instructions = name.strip(), description.strip(), instructions.strip()
    if not (0 < len(name) <= 80 and 0 < len(description) <= 512 and 0 < len(instructions) <= 16_000):
        return _error("INVALID_TOOL_ARGUMENTS", "请提供名称、适用场景和具体步骤，并遵守工具长度限制。")
    may_save = _SAVE in turn.available_tool_names and allows_skill_save(turn.user_request, has_focus=bool(turn.focus_id))
    if may_save and turn.source_key:
        receipt = await database.get_personal_skill_receipt(turn.space_id, turn.source_key)
        if receipt:
            return {"success": True, "decision": "already_applied", "receipt": receipt,
                    "message": "这条请求已处理，请使用已有回执，不要重复写入。"}
    rows = await database.skill_assessment_rows(
        turn.space_id, compare_body=_PERSONAL_READ in turn.available_tool_names, instructions=instructions)
    name_key = _key(name)
    title_terms, purpose_terms = _terms(name), _terms(name + " " + description)
    step_terms = _terms(instructions[:384])
    ranked, close_ids = [], set()
    for row in rows:
        if not row["enabled"] and not may_save:
            continue
        candidate_key = _key(row["name"])
        exact = name_key == candidate_key and bool(name_key)
        ratio = SequenceMatcher(None, name_key, candidate_key, autojunk=False).ratio()
        purpose = _overlap(purpose_terms, _terms(row["name"] + " " + row["description"]))
        title = _overlap(title_terms, _terms(row["name"]))
        steps = _overlap(step_terms, _terms(row["steps"] or ""))
        # Reworded names can still describe precisely the same sequence of steps.
        close = (exact or (ratio >= .84 and min(len(name_key), len(candidate_key)) >= 4)
                 or purpose >= .76 or (row["same_body"] and len(step_terms) >= 5)
                 or (steps >= .72 and purpose >= .20))
        if close:
            close_ids.add(row["id"])
        score = max(title, purpose, steps)
        ranked.append(((row["id"] == turn.focus_id, exact, close, score, row["updatedAt"]), row))
    ranked.sort(key=lambda item: item[0], reverse=True)
    # Include some recent descriptions even when a paraphrase has no lexical overlap.
    candidates = {row["id"]: _ref(row) for _, row in ranked[:8]}
    capabilities = []
    for tool in get_tools():
        fn = tool["function"]
        if fn["name"] not in turn.available_tool_names or fn["name"] in {_ASSESS, _SAVE, "list_personal_skills", _PERSONAL_READ}:
            continue
        score = _overlap(purpose_terms, _terms(fn["name"] + " " + fn["description"]))
        if score > 0:
            capabilities.append((score, fn["name"], fn["description"][:240]))
    capabilities.sort(reverse=True)
    related = any(rank[3] >= .20 or rank[0] for rank, _ in ranked) or bool(capabilities)
    turn.assessment = Assessment(name, description, instructions, {r["id"]: r["version"] for r in rows},
                                 candidates, close_ids, related)
    decision = ("preference" if _STYLE_PREFERENCE.fullmatch(_request_text(turn.user_request))
                else "compare" if may_save else "use_for_this_task")
    return {"success": True, "decision": decision,
            "canSave": may_save, "focusId": turn.focus_id if turn.focus_id in candidates else None,
            "candidates": list(candidates.values()),
            "availableCapabilities": [{"name": tool, "description": desc} for _, tool, desc in capabilities[:6]],
            "message": "按任务目的、输入资料、产出和新增步骤比较。已有工具可直接完成时直接用；"
                       "已有个人技能先读正文，完全覆盖则复用，缺步骤才扩展。两个目标难以区分时询问用户。"
                       "停用项可在设置中查看。语言、语气等单一偏好使用会话专家设置或长期记忆。"
                       "只有确实不同且用户要求长期使用的流程才新建。"}


async def save_personal_skill(turn: SkillTurn, *, action: str, targetId: str | None = None,
                              expectedVersion: int | None = None, rationale: str = "",
                              replacementInstructions: str | None = None) -> dict:
    plan = turn.assessment
    if not {_ASSESS, _SAVE, "list_personal_skills"} <= turn.available_tool_names or not allows_skill_save(
        turn.user_request, has_focus=bool(turn.focus_id)
    ):
        return _error("SKILL_SAVE_NOT_REQUESTED", "本轮仅使用已有方法；没有可执行的长期保存或修改请求。")
    if plan is None:
        return _error("SKILL_ASSESSMENT_REQUIRED", "请先在本轮比较拟议流程和已有能力。")
    request = _request_text(turn.user_request)
    if action == "create":
        if _NO_CREATE.search(request) or _EDIT_TARGET.search(request) or (turn.focus_id and _FOLLOWUP_EDIT.search(request)):
            return _error("SKILL_UPDATE_TARGET_REQUIRED", "用户要求修改已有流程，请定位原技能；无法确定时先询问。")
        if targetId is not None or expectedVersion is not None or replacementInstructions is not None:
            return _error("INVALID_TOOL_ARGUMENTS", "新建技能不接受目标 ID、版本或替换正文。")
        if plan.close_ids:
            return _error("SIMILAR_SKILL_EXISTS", "已有高度相似的技能，请核对其用途后复用或扩展。"
                          "若是不同流程，请用能区分任务和产出的名称与描述重新评估。")
        if plan.related and not rationale.strip():
            return _error("SKILL_DISTINCTION_REQUIRED", "请说明新流程与候选技能或现有工具在用途、资料或产出上的差异。")
    elif action in {"reuse", "extend"}:
        candidate = plan.candidates.get(targetId)
        if _PERSONAL_READ not in turn.available_tool_names or not candidate or not candidate["enabled"]:
            return _error("SKILL_TARGET_UNAVAILABLE", "请选择本轮候选中可读取、已启用的个人技能。")
        if not expectedVersion or turn.read_versions.get(targetId) != expectedVersion or candidate["version"] != expectedVersion:
            return _error("SKILL_READ_REQUIRED", "请先读取候选技能的当前版本，再比较或修改。")
        if action == "extend" and _NO_EDIT.search(request):
            return _error("SKILL_EDIT_NOT_REQUESTED", "用户要求保留原有技能。")
        if action == "extend" and turn.focus_id and targetId != turn.focus_id and _FOLLOWUP_EDIT.search(request) and candidate["name"] not in turn.user_request:
            return _error("SKILL_TARGET_AMBIGUOUS", "这条补充指向当前对话里的技能，请核对目标。")
        if action == "extend" and len(plan.close_ids) > 1 and targetId != turn.focus_id and candidate["name"] not in turn.user_request:
            return _error("SKILL_TARGET_AMBIGUOUS", "有多个接近的技能，请先让用户指明要修改哪一项。")
        if action == "extend" and not rationale.strip():
            return _error("SKILL_DELTA_REQUIRED", "请说明已有做法缺少哪一步以及新增步骤的用途。")
        if replacementInstructions is not None and (
            action != "extend" or not _REPLACE.search(_request_text(turn.user_request)) or
            not 0 < len(replacementInstructions.strip()) <= 16_000
        ):
            return _error("SKILL_REPLACEMENT_NOT_REQUESTED", "补充步骤会追加到原指令；整体替换需要明确的改写要求。")
    else:
        return _error("INVALID_TOOL_ARGUMENTS", "未知的技能变更方式。")
    try:
        return await database.apply_personal_skill_change(
            turn.space_id, source_key=turn.source_key, catalog=plan.catalog, action=action,
            name=plan.name, description=plan.description, instructions=plan.instructions,
            target_id=targetId, expected_version=expectedVersion, replacement_instructions=replacementInstructions,
        )
    except database.PersonalSkillConflict as exc:
        return _error(exc.code, str(exc))
    except database.PersonalSkillNotFound:
        return _error("SKILL_TARGET_UNAVAILABLE", "当前空间找不到这项技能。")
    except ValueError as exc:
        return _error("INVALID_TOOL_ARGUMENTS", str(exc))
