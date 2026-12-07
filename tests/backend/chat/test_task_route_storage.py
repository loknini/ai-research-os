import asyncio
import time

import pytest

pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.fixture
def routing_db(isolated_runtime):
    from scripts import database as db

    previous = db.DATA_DIR, db.DB_PATH
    db.configure_paths(data_dir=isolated_runtime.data_dir)
    try:
        asyncio.run(db.init_db())
        assert asyncio.run(db.insert_conversation({"id": "c", "title": "test", "createdAt": 1, "updatedAt": 1}, "s"))
        yield db
    finally:
        db.configure_paths(data_dir=previous[0], db_path=previous[1])


async def message(db, message_id, parent=None):
    assert await db.insert_chat_message({
        "id": message_id, "conversationId": "c", "role": "user", "content": message_id,
        "timestamp": time.time_ns() // 1000000, "parentId": parent,
        "metadata": {"taskRouting": {"kind": "existing", "taskId": "forged"}},
    }, "s")


def test_concurrent_chat_dispatch_creates_one_task_and_worker(routing_db, monkeypatch):
    from backend.server.agents import runner

    db = routing_db
    started = []
    monkeypatch.setattr(runner, "_spawn", lambda *args: started.append(args))
    monkeypatch.setattr(runner, "RUN_CANCEL", {})

    async def scenario():
        await message(db, "request")
        assert (await db.get_chat_routing_message("s", "c", "request"))["metadata"] == {}
        assert await db.get_chat_routing_message("other", "c", "request") is None
        assert await db.get_chat_routing_message("s", "other", "request") is None
        team = {"name": "Reviewer", "id": "review", "nodes": [{"id": "verify"}]}
        decision = {"kind": "new", "taskTitle": "review"}
        receipts = await asyncio.gather(*(
            runner.apply_chat_task_route("s", "c", "request", decision,
                                         requirement="check evidence", team_snapshot=team)
            for _ in range(6)
        ))
        receipt = receipts[0]
        assert receipts == [receipt] * 6
        assert len(started) == 1
        assert started[0][3] == "check evidence"
        assert len(await db.get_all_tasks("s")) == 1
        run_id = receipt["runId"]
        assert (await db.get_agent_run(run_id, "s"))["teamSnapshot"] == team
        assert len(await db.list_agent_run_nodes(run_id, "s")) == 1
        assert (await db.get_conversation_messages("c", "s"))[0]["metadata"]["taskRouting"] == receipt

        # A request can disconnect after recording the durable receipt but before dispatch.
        await message(db, "interrupted")
        pending = await db.record_chat_task_route("s", "c", "interrupted", {
            "kind": "existing", "taskId": receipt["taskId"]}, requirement="verify more")
        assert await db.get_agent_run_status(pending["runId"], "s") == "pending"
        assert await runner.apply_chat_task_route("s", "c", "interrupted", pending) == pending
        assert await db.get_agent_run_status(pending["runId"], "s") == "running"
        assert len(started) == 2
        assert started[-1][3] == "verify more"

    asyncio.run(scenario())


def test_task_routes_use_branch_and_validate_final_choice(routing_db):
    db = routing_db

    async def scenario():
        await message(db, "first")
        first = await db.record_chat_task_route("s", "c", "first", {"kind": "new", "taskTitle": "first"})
        await message(db, "sibling-a", "first")
        await db.record_chat_task_route("s", "c", "sibling-a", {"kind": "new", "taskTitle": "other"})
        await message(db, "sibling-b", "first")
        assert (await db.get_prior_chat_task_route("s", "c", "sibling-b"))["taskId"] == first["taskId"]
        clarify = {"kind": "clarify", "message": "which task?"}
        assert await db.record_chat_task_route("s", "c", "sibling-b", clarify) == clarify
        resolved = await db.record_chat_task_route(
            "s", "c", "sibling-b", {"kind": "existing", "taskId": first["taskId"]},
            resolve_clarification=True,
        )
        assert await db.record_chat_task_route("s", "c", "sibling-b", clarify) == resolved
        history = await db.get_chat_task_history("s", first["taskId"])
        assert [record["messageId"] for record in history] == ["first", "sibling-b"]
        assert await db.get_chat_task_history("other", first["taskId"]) == []
        await message(db, "next", "sibling-b")
        await db.update_task(first["taskId"], {"status": "done"}, "s")
        assert await db.get_prior_chat_task_route("s", "c", "next") is None
        assert await db.insert_task({"id": "foreign", "title": "foreign"}, "other")
        for task_id in (first["taskId"], "foreign"):
            with pytest.raises(ValueError):
                await db.record_chat_task_route("s", "c", "next", {"kind": "existing", "taskId": task_id})
        assert await db.insert_project({"id": "p", "name": "foreign project"}, "other")
        with pytest.raises(ValueError):
            await db.record_chat_task_route("s", "c", "next", {"kind": "new", "taskTitle": "x", "projectId": "p"})
        assert await db.get_chat_task_route("s", "c", "next") is None
        assert len((await db.get_chat_routing_catalog("s"))[0]) == 1

    asyncio.run(scenario())


def test_task_and_receipt_rollback_when_run_cannot_be_created(routing_db):
    db = routing_db

    async def scenario():
        await message(db, "request")
        with pytest.raises(KeyError):
            await db.record_chat_task_route(
                "s", "c", "request", {"kind": "new", "taskTitle": "rollback"},
                requirement="verify", team_snapshot={"nodes": [{}]},
            )
        assert await db.get_chat_task_route("s", "c", "request") is None
        assert await db.get_all_tasks("s") == []
        assert await db.list_agent_runs("s") == []

    asyncio.run(scenario())
