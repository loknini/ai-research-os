import asyncio
import json

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


def test_agent_stats_match_team_and_activity_pages_in_this_space(app_client):
    from backend.server.services.chat_tools import execute_chat_tool
    from scripts import database

    home = {"X-Space-Key": "home"}
    builtin = app_client.get("/api/agent/teams", headers=home).json()["teams"]
    role_templates = app_client.get("/api/agent/role-templates", headers=home).json()["roleTemplates"]
    for space in ("home", "other"):
        headers = {"X-Space-Key": space}
        team = {**builtin[0], "name": f"{space}-team"}
        team["nodes"][0]["systemPrompt"] = "private instructions"
        assert app_client.post("/api/agent/teams", headers=headers, json=team).is_success
        assert app_client.post("/api/agent/role-templates", headers=headers,
                               json={**role_templates[0], "name": f"{space}-role"}).is_success

    async def seed_runs():
        for run_id, space, status in [("one", "home", "running"), ("two", "home", "pending"),
                                      ("done", "home", "completed"), ("three", "other", "running")]:
            assert await database.create_agent_run(run_id, space, None, "private input", status=status)
        for approval_id in ("a", "b"):
            assert await database.create_agent_tool_approval(approval_id, "one", "home", "save", {"private": True})

    asyncio.run(seed_runs())
    result = execute_chat_tool("get_stats", {"scope": "agents"}, space_id="home")
    assert result["success"]
    agents = result["stats"]["agents"]
    teams, roles = agents["teams"], agents["roleTemplates"]
    assert (teams["total"], teams["builtin"], teams["custom"]) == (len(builtin) + 1, len(builtin), 1)
    assert (roles["total"], roles["builtin"], roles["custom"]) == (len(role_templates) + 1, len(role_templates), 1)
    assert "home-team" in [row["name"] for row in teams["items"]]
    assert "home-role" in [row["name"] for row in roles["items"]]
    assert agents["teamNodeCount"] == sum(len(team["nodes"]) for team in [*builtin, builtin[0]])
    activity = app_client.get("/api/agent/activity", headers=home).json()
    assert agents["runs"] == {"active": activity["activeCount"], "waitingApproval": activity["waitingCount"]}
    assert agents["runs"] == {"active": 2, "waitingApproval": 1}
    payload = json.dumps(result)
    assert "other-team" not in payload and "other-role" not in payload and "private" not in payload


def test_stats_keep_paper_count_and_separate_workspace_and_agent_queries(app_client, monkeypatch):
    from backend.server.agents import teams
    from backend.server.services.chat_tools import execute_chat_tool

    monkeypatch.setattr(teams, "get_agent_inventory", lambda *_: pytest.fail("unexpected team catalog access"))
    workspace = execute_chat_tool("get_stats", {}, space_id="home")
    assert workspace["success"] and workspace["stats"]["papers"] == 0 and "agents" not in workspace["stats"]
    assert execute_chat_tool("get_stats", {"scope": "workspace"}, space_id="home") == workspace
    for params in ({"scope": "other"}, {"scope": "agents", "space_id": "foreign"}):
        assert execute_chat_tool("get_stats", params, space_id="home")["error"] == "INVALID_TOOL_ARGUMENTS"
