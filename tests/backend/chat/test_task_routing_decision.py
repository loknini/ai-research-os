import asyncio
import json

import pytest

from backend.server.services import task_routing as routing


pytestmark = pytest.mark.fast

PROJECTS = [{"id": "p1", "name": "检索实验"}, {"id": "p2", "name": "分类实验"}]
TASKS = [
    {"id": "a", "title": "表 3 复核", "projectId": "p1", "status": "todo"},
    {"id": "b", "title": "笔记索引", "projectId": "p2", "status": "in_progress"},
    {"id": "c", "title": "旧报告", "projectId": "p1", "status": "done"},
]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(type(routing.llm_client), "configured", property(lambda self: False))


def decide(text, *, tasks=TASKS, **kwargs):
    return asyncio.run(routing.decide_task_route(text, tasks=tasks, projects=PROJECTS, **kwargs))


@pytest.mark.parametrize("text", [
    "你好", "为什么需要 macro-F1？", "帮我解释一下这个指标", "macro-F1 和 micro-F1 有什么区别？",
    "上次的表 3 复核进度怎么样？", "只聊，不用执行，分析一下论文", "如果新建一个任务会怎样？",
    "创建一个软件项目", "把结果保存为知识笔记", "请联网搜索新论文", "/web-search 编译器",
    "这是我的一点想法", "帮我介绍一下 DeepSeek Harness",
    "我们昨天聊了什么？", "不要再派发这个任务", "暂时不要做实验",
    "取消刚才那个任务", "我们可以调用 WorkBuddy 吗？",
    "上次你做得很好。", "Don't run it.", "我们上次的讨论很有意思。",
    "新建任务与关联任务有什么区别？", "我们可以创建任务吗？",
    "列出我最近加入的五篇论文。", "列出我论文库里有关图像生成的论文。", "第二篇讲了什么？",
    "我以前在哪篇笔记里讨论过这个方法？",
])
def test_conversation_does_not_create_or_dispatch(text):
    result = decide(text, prior_task_id="a")
    assert result["intent"] == "chat"
    assert not result["dispatch"]


@pytest.mark.parametrize("text", [
    "给我新建一个任务：列出我最近加入的论文。",
    "列出我收藏的论文，再整理成组会报告。",
])
def test_library_lookup_also_requested_as_work(text):
    result = decide(text)
    assert result["intent"] == "new"


@pytest.mark.parametrize(("text", "inventory"), [
    ("我们当前有多少agent呢？", True),
    ("看看本空间有哪些专家团队", True),
    ("列出我们当前的所有 AI Agent。", True),
    ("现在有几个 Agent 在运行？", True),
    ("How many agents do we have in this workspace?", True),
    ("Agent 是什么？", False),
    ("这篇论文有多少个 Agent？", False),
    ("帮我搜 Agent 论文", False),
    ("新建任务：统计当前有多少 Agent", False),
    ("我目前有多少篇论文？", False),
])
def test_agent_inventory_only_matches_workspace_lookups(text, inventory):
    assert routing.is_agent_inventory_query(text) is inventory
    if inventory:
        assert routing.is_plain_chat(text)
        assert decide(text, mode="new")["intent"] == "new"


@pytest.mark.parametrize("text, intent, dispatch", [
    ("帮我写一份周报", "new", True),
    ("顺便把这篇论文的推理速度和我们模型对比一下", "new", True),
    ("新建任务：写实验报告", "new", False),
    ("记一条待办：复核表 3", "new", False),
    ("继续表 3 复核", "existing", True),
    ("再用 macro-F1 算一遍", "existing", True),
    ("补充一下，上次的论文指标其实是 macro-F1", "existing", False),
    ("接着昨天那个任务，只记录，不要运行", "existing", False),
    ("另开一个任务并派给专家，整理实验结果", "new", True),
    ("补充一下，表3用的是 macro-F1", "existing", False),
    ("关联到表 3 复核", "existing", False),
])
def test_clear_work_intents(text, intent, dispatch):
    result = decide(text, prior_task_id="a")
    assert (result["intent"], result["dispatch"]) == (intent, dispatch)
    if intent == "existing":
        assert result["taskId"] == "a"


def test_correct_project_and_matches_across_conversations():
    tasks = [*TASKS, {"id": "d", "title": "表 3 复核", "projectId": "p2"}]
    ambiguous = decide("继续表3复核", tasks=tasks)
    assert ambiguous["intent"] == "clarify" and not ambiguous["dispatch"]
    assert {c["id"] for c in ambiguous["candidates"]} == {"a", "d"}
    assert decide("继续分类实验的表3复核", tasks=tasks)["taskId"] == "d"
    assert decide("接着上次的笔记整理", tasks=tasks)["taskId"] == "b"
    assert decide("接着昨天的任务", tasks=[])["intent"] == "clarify"
    assert decide("帮我给检索实验写一份报告")["projectId"] == "p1"
    assert decide("顺便把这篇论文的推理速度和我们模型对比一下", prior_task_id="a")["projectId"] == "p1"


def test_incidental_word_is_not_a_known_task():
    tasks = [{"id": "x", "title": "记录今年的迁移率结果", "projectId": "p2"}]
    route = decide("继续昨天的评测结果", tasks=tasks)
    assert route["intent"] == "clarify" and not route["dispatch"]


def test_project_clarification_can_be_resolved_with_exact_project_id():
    projects = [{"id": "p1", "name": "检索实验"}, {"id": "p2", "name": "检索实验"}]
    async def route(**kwargs):
        return await routing.decide_task_route("帮我给检索实验写一份报告",
                                               tasks=TASKS, projects=projects, **kwargs)
    result = asyncio.run(route())
    assert result["intent"] == "clarify"
    assert {p["id"] for p in result["projectCandidates"]} == {"p1", "p2"}
    assert asyncio.run(route(project_id="p2"))["projectId"] == "p2"


def test_manual_choices_override_inference_and_validate_ids():
    assert decide("继续表3复核", mode="new")["intent"] == "new"
    assert decide("不要关联", mode="chat")["intent"] == "chat"
    assert decide("单独开一个任务", mode="existing", task_id="b")["taskId"] == "b"
    for task_id in ("deleted-or-foreign", "c"):
        assert decide("执行", mode="existing", task_id=task_id)["intent"] == "clarify"
    assert decide("执行", mode="existing", task_id="a", project_id="p2")["intent"] == "clarify"
    assert decide("执行", mode="new", project_id="foreign")["intent"] == "clarify"


@pytest.mark.parametrize("text", ["交给 Codex 整理论文", "让WorkBuddy执行", "用 DeepSeek Harness 写周报"])
def test_named_external_executor_is_not_replaced(text):
    route = decide(text)
    assert route["intent"] == "clarify"
    assert not route["dispatch"]
    assert "外部" in route["message"]


def test_team_selection_from_eligible_domain_and_named_teams():
    teams = [
        {"id": "builtin-paper-review", "name": "论文研读专家团队"},
        {"id": "my-team", "name": "蛋白质专家"},
        {"id": "dev", "name": "研发专家", "workflowType": "development"},
    ]
    assert routing.select_task_team("复核这篇论文", teams) == "builtin-paper-review"
    assert routing.select_task_team("派给蛋白质专家完成汇总", teams) == "my-team"
    assert routing.select_task_team("让研发专家负责", teams) is None
    assert routing.select_task_team("整理报销发票", teams) is None


def test_semantic_classifier_accepts_only_known_task_ids(monkeypatch):
    monkeypatch.setattr(type(routing.llm_client), "configured", property(lambda self: True))
    result = {"intent": "existing", "taskId": "a", "dispatch": False, "title": "模型标题"}
    monkeypatch.setattr(routing.llm_client, "call_llm", lambda *a, **kw: json.dumps(result))
    # This wording needs the model. The local shortlist still owns task resolution.
    route = decide("表3的指标现在是 macro-F1")
    assert (route["taskId"], route["title"], route["dispatch"]) == ("a", "表 3 复核", False)
    result["taskId"] = "not-in-space"
    assert decide("表3的指标现在是 macro-F1")["intent"] == "clarify"


@pytest.mark.parametrize("reply", [None, "garbage", "[]", '{"intent":"new","dispatch":"false"}'])
def test_model_failure_is_chat_without_side_effects(monkeypatch, reply):
    monkeypatch.setattr(type(routing.llm_client), "configured", property(lambda self: True))
    monkeypatch.setattr(routing.llm_client, "call_llm", lambda *a, **kw: reply)
    result = decide("这项研究还有很多进展空间。")
    assert result["intent"] == "chat"
    assert not result["dispatch"]
