import asyncio
import json
import sqlite3

import pytest

from scripts import database


pytestmark = [pytest.mark.fast, pytest.mark.core]
SPACE = {"X-Space-Key": "space-one"}


def add_run(conn, run_id, status, created_at, space="space-one"):
    conn.execute("""
        INSERT INTO agent_runs (id, space_id, requirement, roles, created_at, status)
        VALUES (?, ?, ?, '["future-role"]', ?, ?)
    """, (run_id, space, f"任务 {run_id}", created_at, status))


def add_event(conn, run_id, event_type, created_at, space="space-one", **payload):
    conn.execute("""
        INSERT INTO agent_run_events (run_id, space_id, type, created_at, data) VALUES (?, ?, ?, ?, ?)
    """, (run_id, space, event_type, created_at, json.dumps(payload)))


def test_activity_counts_entire_space_and_pages_waiting_runs_first(app_client):
    with sqlite3.connect(database.DB_PATH) as conn:
        add_run(conn, "waiting", "running", 1)
        add_run(conn, "queue", "pending", 2)
        add_run(conn, "new", "running", 3)
        add_run(conn, "cancelled", "cancelled", 4)
        add_run(conn, "foreign", "running", 5, "space-two")
        for i in range(105):
            add_run(conn, f"done-{i}", "completed", 100 + i)
        add_event(conn, "waiting", "progress", 11, step="阅读摘要", output="private result")
        add_event(conn, "new", "start", 30, message="开始比较")
        add_event(conn, "new", "progress", 50, "space-two", message="wrong event")
        conn.executemany("""
            INSERT INTO agent_run_nodes (run_id, node_id, node_name, space_id, status)
            VALUES ('waiting', ?, ?, ?, ?)
        """, [("n1", "检索", "space-one", "running"), ("n2", "统计", "space-one", "running"),
              ("n3", "报告", "space-one", "pending"), ("other", "隔离", "space-two", "running")])
        conn.executemany("""
            INSERT INTO agent_tool_approvals (id, run_id, space_id, tool, node_id, parameters, created_at)
            VALUES (?, ?, ?, 'save', 'n1', '{"value":"private args"}', ?)
        """, [("a", "waiting", "space-one", 12), ("b", "waiting", "space-one", 13),
              ("c", "cancelled", "space-one", 40), ("other", "new", "space-two", 60)])
    first = app_client.get("/api/agent/activity?limit=1", headers=SPACE).json()
    assert (first["success"], first["activeCount"], first["waitingCount"], first["hasMore"]) == (True, 3, 1, True)
    run, = first["runs"]
    assert run["id"] == "waiting" and run["updatedAt"] == 13
    assert run["activeNodes"] == [{"id": "n1", "name": "检索"}, {"id": "n2", "name": "统计"}]
    assert run["pendingApprovals"] == [
        {"id": aid, "tool": "save", "nodeId": "n1", "createdAt": timestamp}
        for aid, timestamp in (("a", 12), ("b", 13))
    ]
    assert run["lastEvent"] == {"type": "progress", "message": "阅读摘要", "createdAt": 11}
    remaining = app_client.get("/api/agent/activity?offset=1", headers=SPACE).json()
    assert remaining["hasMore"] is False and [r["id"] for r in remaining["runs"]] == ["new", "queue"]
    assert remaining["runs"][0]["lastEvent"] == {"type": "start", "message": "开始比较", "createdAt": 30}
    assert remaining["runs"][1]["lastEvent"] is None and remaining["runs"][1]["activeNodes"] == []
    assert app_client.get("/api/agent/activity?offset=10", headers=SPACE).json() == {
        "success": True, "activeCount": 3, "waitingCount": 1, "hasMore": False, "runs": [],
    }
    with sqlite3.connect(database.DB_PATH) as conn:
        conn.execute("UPDATE agent_tool_approvals SET status='approved', decided_at=35 WHERE id='a'")
        conn.execute("UPDATE agent_tool_approvals SET status='timed_out', decided_at=40 WHERE id='b'")
    refreshed = app_client.get("/api/agent/activity", headers=SPACE).json()
    assert refreshed["waitingCount"] == 0
    assert refreshed["runs"][0]["updatedAt"] == 40 and refreshed["runs"][0]["pendingApprovals"] == []
    assert app_client.get("/api/agent/activity").status_code == 400
    assert app_client.get("/api/agent/activity?limit=101", headers=SPACE).status_code == 422


def test_activity_recovers_legacy_roles_and_current_development_step(app_client):
    with sqlite3.connect(database.DB_PATH) as conn:
        add_run(conn, "roles", "running", 1)
        add_run(conn, "dev", "running", 2)
        conn.execute("""
            UPDATE agent_runs SET run_kind='development', phase='testing', iteration=2, project_id='p',
                team_snapshot=?, lease_owner='test', lease_expires_at=8000000000000 WHERE id='dev'
        """, (json.dumps({"nodes": [{"id": "tester", "name": "测试专家"}]}),))
        conn.executemany("""
            INSERT INTO development_run_steps (id, run_id, space_id, iteration, phase, stage_node_id, status)
            VALUES (?, 'dev', 'space-one', ?, 'testing', ?, 'running')
        """, [("s1", 1, "old"), ("s2", 2, "tester")])
        add_event(conn, "roles", "phase_start", 12, phase="reader", label="研读专家")
        add_event(conn, "roles", "progress", 15, step="阅读")
    page = app_client.get("/api/agent/activity", headers=SPACE).json()
    roles, dev = page["runs"]
    assert roles["activeNodes"] == [{"id": "reader", "name": "研读专家"}]
    assert (dev["runKind"], dev["projectId"], dev["phase"]) == ("development", "p", "testing")
    assert dev["activeNodes"] == [{"id": "tester", "name": "测试专家"}]
    with sqlite3.connect(database.DB_PATH) as conn:
        add_event(conn, "roles", "complete", 16, result="private result")
    roles = app_client.get("/api/agent/activity", headers=SPACE).json()["runs"][0]
    assert roles["activeNodes"] == []
    assert roles["lastEvent"] == {"type": "complete", "createdAt": 16, "message": None}


def test_activity_uses_scoped_task_receipts_for_identical_requirements(app_client):
    async def dispatch(label, space):
        assert await database.insert_project({"id": label, "name": f"项目 {label}"}, space)
        assert await database.insert_conversation({"id": label, "title": label, "createdAt": 1, "updatedAt": 1}, space)
        assert await database.insert_chat_message({"id": label, "conversationId": label, "role": "user",
                                                   "content": "继续执行", "timestamp": 2}, space)
        return await database.record_chat_task_route(space, label, label, {
            "kind": "new", "projectId": label, "taskTitle": f"任务 {label}",
        }, requirement="继续执行")

    a = asyncio.run(dispatch("a", "space-one"))
    b = asyncio.run(dispatch("b", "space-one"))
    asyncio.run(dispatch("other", "space-two"))
    assert asyncio.run(database.update_task(a["taskId"], {"title": "修订实验"}, "space-one"))
    with sqlite3.connect(database.DB_PATH) as conn:
        conn.execute("UPDATE chat_task_routes SET receipt=? WHERE space_id='space-two'",
                     (json.dumps({"runId": a["runId"]}),))
        add_run(conn, "loose", "running", 3)
        conn.execute("UPDATE agent_runs SET project_id='other', requirement='继续执行' WHERE id='loose'")
    result = app_client.get("/api/agent/activity", headers=SPACE).json()
    assert result["activeCount"] == 3
    assert {r["requirement"] for r in result["runs"]} == {"继续执行"}
    assert {r["id"]: (r["taskTitle"], r["projectName"]) for r in result["runs"]} == {
        a["runId"]: ("修订实验", "项目 a"), b["runId"]: ("任务 b", "项目 b"), "loose": (None, None),
    }
