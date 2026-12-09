import asyncio

import pytest

from backend.server.services import skill_evolution as evolution
from scripts import database


pytestmark = [pytest.mark.core, pytest.mark.fast]
TOOLS = {"assess_skill_change", "save_personal_skill", "list_personal_skills", "read_personal_skill", "read_library_paper"}


@pytest.mark.parametrize(("text", "expected"), [
    ("把刚才的做法保存为我的个人技能。", True),
    ("帮我更新论文评审技能。", True),
    ("以后审论文时再检查复现性。", True),
    ("不要新建，在原有论文评审技能上加一条成本检查。", True),
    ("怎么把这种流程保存为技能？", False),
    ("演示一下怎么创建这个技能。", False),
    ("列出我已保存的技能。", False),
    ("只这一次参考我的论文评审技能。", False),
    ("把“保存为个人技能”翻译成英语。", False),
    ("使用这个技能创建一条笔记。", False),
    ("不要创建技能。", False),
    ("不要每次都新建技能。", False),
    ("以后都用中文回答。", False),
    ("为什么每次都要先检查复现性？", False),
    ("这次实验每次都跑三轮。", False),
    ("Please save this workflow for next time.", True),
    ("Use the existing workflow just this once.", False),
])
def test_scope_comes_from_user_request(text, expected):
    assert evolution.allows_skill_save(text) is expected


def test_followup_edit_needs_a_focused_skill():
    assert not evolution.allows_skill_save("再加一条复现性检查。")
    assert evolution.allows_skill_save("再加一条复现性检查。", has_focus=True)


def test_reuse_extend_and_distinct_workflow(app_client):
    async def scenario():
        scope = "evolution-test"
        a = await database.create_personal_skill(scope, name="论文评审", description="核查证据和实验局限",
                                                 instructions="逐项写下主张、证据和局限。")
        await database.create_personal_skill("elsewhere", name="别处技能", description="private", instructions="private")
        turn = evolution.SkillTurn(scope, "把论文评审方法保存为技能。", TOOLS)
        assess = await evolution.assess_skill_change(turn, name="论文评审", description="复核证据", instructions="逐项写下主张、证据和局限。")
        assert [x["id"] for x in assess["candidates"]] == [a["id"]]
        assert all("instructions" not in x for x in assess["candidates"])
        assert {x["name"] for x in assess["availableCapabilities"]} <= TOOLS
        assert (await evolution.save_personal_skill(turn, action="create", rationale="想再建一份"))["error"] == "SIMILAR_SKILL_EXISTS"
        await evolution.assess_skill_change(turn, name="证据审阅清单", description="整理研究结论的强弱",
                                           instructions=a["instructions"])
        assert (await evolution.save_personal_skill(turn, action="create", rationale="给它换个名字"))["error"] == "SIMILAR_SKILL_EXISTS"
        assert (await evolution.save_personal_skill(turn, action="reuse", targetId=a["id"], expectedVersion=1))["error"] == "SKILL_READ_REQUIRED"
        turn.read_versions[a["id"]] = 1
        reused = await evolution.save_personal_skill(turn, action="reuse", targetId=a["id"], expectedVersion=1)
        assert (reused["action"], reused["skill"]["version"]) == ("reused", 1)

        edit = evolution.SkillTurn(scope, "不要新建，在原有论文评审技能上加一条复现性检查。", TOOLS, "msg-2", a["id"])
        await evolution.assess_skill_change(edit, name="审稿核查", description="方法复核", instructions="核查复现条件。")
        assert (await evolution.save_personal_skill(edit, action="create"))["error"] == "SKILL_UPDATE_TARGET_REQUIRED"
        edit.read_versions[a["id"]] = 1
        args = dict(action="extend", targetId=a["id"], expectedVersion=1, rationale="旧方法缺少复现实验条件。")
        assert (await evolution.save_personal_skill(edit, **args, replacementInstructions="只有新增步骤。"))["error"] == "SKILL_REPLACEMENT_NOT_REQUESTED"
        updated = await evolution.save_personal_skill(edit, **args)
        assert updated["action"] == "updated" and updated["skill"]["id"] == a["id"]
        head = await database.get_personal_skill(scope, a["id"])
        assert head["version"] == 2 and head["instructions"].startswith(a["instructions"]) and "核查复现条件" in head["instructions"]
        replay = await evolution.assess_skill_change(edit, name="另一个名字", description="新措辞", instructions="重生成的不同措辞。")
        assert replay["decision"] == "already_applied" and replay["receipt"]["skill"]["version"] == 2

        distinct = evolution.SkillTurn(scope, "保存一个每周实验故障归档技能。", TOOLS)
        await evolution.assess_skill_change(distinct, name="每周实验故障归档", description="汇总实验平台的失败日志",
                                           instructions="按运行归档错误日志，再汇总重复原因。")
        result = await evolution.save_personal_skill(distinct, action="create", rationale="输入是实验运行日志，输出为周报。")
        assert result["action"] == "created" and result["skill"]["id"] != a["id"]
        assert len(await database.list_personal_skills(scope)) == 2

    asyncio.run(scenario())


def test_temporary_preference_and_disabled_scope(app_client):
    async def scenario():
        scope = "private-skill-scope"
        paused = await database.create_personal_skill(scope, name="论文评审", description="已停用", instructions="私有正文", enabled=False)
        for query, decision in [("只这一次把摘要整理为三列。", "use_for_this_task"), ("以后都用中文回答。", "preference")]:
            turn = evolution.SkillTurn(scope, query, TOOLS)
            result = await evolution.assess_skill_change(turn, name="论文评审", description="分析摘要", instructions="列三栏。")
            assert result["decision"] == decision and result["candidates"] == []
            assert not (await evolution.save_personal_skill(turn, action="create"))["success"]
        turn = evolution.SkillTurn(scope, "把这个流程保存为技能。", TOOLS)
        result = await evolution.assess_skill_change(turn, name="论文评审", description="分析摘要", instructions="列三栏。")
        assert result["candidates"][0]["enabled"] is False and "私有正文" not in str(result)
        assert not (await evolution.save_personal_skill(turn, action="create", rationale="再建一个"))["success"]
        assert not (await evolution.save_personal_skill(turn, action="extend", targetId=paused["id"], expectedVersion=1, rationale="修改"))["success"]
        restricted = evolution.SkillTurn(scope, turn.user_request, TOOLS - {"list_personal_skills"})
        assert not (await evolution.assess_skill_change(restricted, name="x", description="x", instructions="x"))["success"]
        assert (await database.get_personal_skill(scope, paused["id"]))["version"] == 1

    asyncio.run(scenario())


def test_ambiguous_targets_require_clarification_or_a_named_skill(app_client):
    async def scenario():
        scope = "two-review-skills"
        fields = {"description": "逐项对照作者主张与证据，核查消融实验和局限。", "instructions": "记录证据。"}
        alpha = await database.create_personal_skill(scope, name="会议论文评审A", **fields)
        beta = await database.create_personal_skill(scope, name="会议论文评审B", **fields)
        proposal = dict(name="会议论文评审", description=fields["description"], instructions="另核对运行耗时。")
        turn = evolution.SkillTurn(scope, "更新已有的会议论文评审技能，加上运行耗时。", TOOLS)
        await evolution.assess_skill_change(turn, **proposal)
        turn.read_versions = {alpha["id"]: 1, beta["id"]: 1}
        edit = dict(action="extend", targetId=alpha["id"], expectedVersion=1, rationale="补充耗时。")
        assert (await evolution.save_personal_skill(turn, **edit))["error"] == "SKILL_TARGET_AMBIGUOUS"
        named = evolution.SkillTurn(scope, "把会议论文评审A技能的证据步骤改为核对原文和耗时。", TOOLS)
        await evolution.assess_skill_change(named, **proposal)
        named.read_versions[alpha["id"]] = 1
        changed = await evolution.save_personal_skill(named, **edit, replacementInstructions="核对原文和耗时。")
        assert changed["action"] == "updated" and changed["skill"]["id"] == alpha["id"]
        assert (await database.get_personal_skill(scope, beta["id"]))["version"] == 1

    asyncio.run(scenario())
