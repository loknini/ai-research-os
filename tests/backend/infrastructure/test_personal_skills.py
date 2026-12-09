import asyncio
import sqlite3

import pytest

pytestmark = [pytest.mark.core, pytest.mark.fast]


@pytest.fixture
def db(isolated_runtime):
    from scripts import database

    previous = database.DATA_DIR, database.DB_PATH
    database.configure_paths(data_dir=isolated_runtime.data_dir)
    try:
        yield database
    finally:
        database.configure_paths(data_dir=previous[0], db_path=previous[1])


def _content(name="读论文", description="比较论文中的证据", instructions="先阅读摘要。", enabled=True):
    return dict(name=name, description=description, instructions=instructions, enabled=enabled)


def test_personal_skill_revisions_and_space_boundaries(db):
    async def scenario():
        await db.init_db()
        first = await db.create_personal_skill("A", **_content(name="  Compare  "))
        sid = first["id"]
        assert first["name"] == "Compare" and first["version"] == 1
        assert first["enabled"] is True
        assert first["createdAt"] == first["updatedAt"]
        with pytest.raises(db.PersonalSkillConflict) as conflict:
            await db.create_personal_skill("A", **_content(name="coMPARE"))
        assert conflict.value.code == "PERSONAL_SKILL_NAME_CONFLICT"
        other = await db.create_personal_skill("B", **_content(name="compare"))
        assert other["id"] != sid
        assert await db.get_personal_skill("B", sid) is None
        assert await db.get_personal_skill_version("B", sid, 1) is None
        assert await db.list_personal_skill_versions("B", sid) is None
        with pytest.raises(db.PersonalSkillNotFound):
            await db.restore_personal_skill("B", sid, expected_version=1, version=1)
        with pytest.raises(db.PersonalSkillNotFound):
            await db.update_personal_skill("B", sid, expected_version=1, **_content())

        updated = await db.update_personal_skill("A", sid, expected_version=1, **_content(enabled=False))
        assert updated["version"] == 2 and updated["id"] == sid and updated["enabled"] is False
        same = await db.update_personal_skill("A", sid, expected_version=2, **_content(enabled=False))
        assert same == updated
        assert await db.get_personal_skill("A", sid, enabled_only=True) is None
        assert await db.list_personal_skills("A", enabled_only=True) == []
        with pytest.raises(db.PersonalSkillNotFound):
            await db.restore_personal_skill("A", sid, expected_version=2, version=22)

        restored = await db.restore_personal_skill("A", sid, expected_version=2, version=1)
        assert restored["name"] == "Compare" and restored["version"] == 3 and restored["enabled"] is True
        assert await db.restore_personal_skill("A", sid, expected_version=3, version=3) == restored
        assert await db.get_personal_skill("A", sid, enabled_only=True) == restored
        history = await db.list_personal_skill_versions("A", sid)
        assert [(r["version"], r["restoredFrom"]) for r in history] == [(3, 1), (2, None), (1, None)]
        assert all("instructions" not in r for r in history)
        old = await db.get_personal_skill_version("A", sid, 2)
        assert old["name"] == "读论文" and old["instructions"] == "先阅读摘要。" and not old["enabled"]
        catalog = await db.list_personal_skills("A", query="COMP", enabled_only=True, limit=1)
        assert [r["id"] for r in catalog] == [sid] and "instructions" not in catalog[0]
        assert await db.list_personal_skills("A", query="证据", limit=1, offset=1) == []
        assert await db.list_personal_skills("A", query="%") == []

        await db.create_personal_skill("A", **_content(name="读论文"))
        with pytest.raises(db.PersonalSkillConflict) as collision:
            await db.restore_personal_skill("A", sid, expected_version=3, version=2)
        assert collision.value.code == "PERSONAL_SKILL_NAME_CONFLICT"
        assert await db.get_personal_skill("A", sid) == restored
        assert len(await db.list_personal_skill_versions("A", sid)) == 3

    asyncio.run(scenario())


def test_parallel_skill_edits_keep_only_winning_revision(db):
    async def scenario():
        await db.init_db()
        first = await db.create_personal_skill("A", **_content())
        sid = first["id"]
        results = await asyncio.gather(*(
            db.update_personal_skill("A", sid, expected_version=1, **_content(instructions=value))
            for value in ("读原文", "读笔记")
        ), return_exceptions=True)
        success, = [r for r in results if isinstance(r, dict)]
        conflict, = [r for r in results if isinstance(r, db.PersonalSkillConflict)]
        assert conflict.code == "PERSONAL_SKILL_VERSION_CONFLICT"
        assert success["version"] == 2
        assert await db.get_personal_skill("A", sid) == success
        assert len(await db.list_personal_skill_versions("A", sid)) == 2

    asyncio.run(scenario())


def test_v10_database_upgrades_with_existing_notes(db, monkeypatch):
    async def scenario():
        migrations = db.build_migrations
        with monkeypatch.context() as patch:
            patch.setattr(db, "build_migrations", lambda *a, **kw: migrations(*a, **kw)[:10])
            await db.init_db()
        assert await db.insert_note({"id": "before", "title": "v10 note", "content": "old text"}, "local")
        await db.init_db()
        assert (await db.get_note_by_id("before", "local"))["content"] == "old text"
        assert await db.list_personal_skills("local") == []
        assert (await db.create_personal_skill("local", **_content()))["version"] == 1

    asyncio.run(scenario())


def _change(action="create", *, source_key="chat:question-1", catalog=None, name="论文证据评审",
            instructions="先核对作者的实验数据。", target_id=None, expected_version=None, **fields):
    return dict(action=action, source_key=source_key, catalog=catalog or {}, name=name,
                description="适用于比较论文主张和证据。", instructions=instructions,
                target_id=target_id, expected_version=expected_version, **fields)


def test_apply_retry_replays_the_original_revision_and_rejects_different_request(db):
    async def scenario():
        await db.init_db()
        args = _change()
        results = await asyncio.gather(*(db.apply_personal_skill_change("A", **args) for _ in range(2)))
        assert results[0] == results[1]
        created = results[0]
        skill = created["skill"]
        sid = skill["id"]
        assert created == {"success": True, "action": "created",
                           "skill": {"id": sid, "name": "论文证据评审", "version": 1}}
        await db.update_personal_skill("A", sid, expected_version=1, **_content(name="我的新名称", enabled=False))
        assert await db.apply_personal_skill_change("A", **{**args, "catalog": {sid: 2}}) == created
        assert await db.get_personal_skill_receipt("A", args["source_key"]) == {**created, "targetId": None}
        with pytest.raises(db.PersonalSkillConflict) as conflict:
            await db.apply_personal_skill_change("A", **_change("reuse", target_id=sid, expected_version=2))
        assert conflict.value.code == "PERSONAL_SKILL_RECEIPT_CONFLICT"
        assert await db.get_personal_skill_receipt("B", args["source_key"]) is None
        assert (await db.apply_personal_skill_change("B", **args))["skill"]["id"] != sid
        assert len(await db.list_personal_skills("A")) == 1
        assert len(await db.list_personal_skill_versions("A", sid)) == 2

    asyncio.run(scenario())


def test_parallel_creates_from_the_same_catalog_force_reassessment(db):
    async def scenario():
        await db.init_db()
        results = await asyncio.gather(*(
            db.apply_personal_skill_change("A", **_change(source_key=f"source:{i}", name=name))
            for i, name in enumerate(("论文证据评审", "审阅论文证据"))
        ), return_exceptions=True)
        created, = [r for r in results if isinstance(r, dict)]
        error, = [r for r in results if isinstance(r, db.PersonalSkillConflict)]
        assert error.code == "PERSONAL_SKILL_CATALOG_CONFLICT"
        assert created["action"] == "created"
        catalog = await db.list_personal_skills("A")
        assert [s["id"] for s in catalog] == [created["skill"]["id"]]
        receipts = [await db.get_personal_skill_receipt("A", f"source:{i}") for i in range(2)]
        assert receipts.count(None) == 1

    asyncio.run(scenario())


def test_apply_extend_reuse_replace_and_scope_boundaries(db):
    async def scenario():
        await db.init_db()
        first = await db.create_personal_skill("A", **_content(instructions="保留原步骤。"))
        sid = first["id"]
        args = _change("extend", source_key="node:example", instructions="列出数据。\n记录局限性。",
                       target_id=sid, expected_version=1)
        extended = await db.apply_personal_skill_change("A", **args)
        assert extended["action"] == "updated" and extended["skill"]["version"] == 2
        after = await db.get_personal_skill("A", sid)
        assert after["name"] == first["name"] and after["description"] == first["description"]
        assert after["instructions"] == "保留原步骤。\n\n列出数据。\n记录局限性。"
        assert (await db.get_personal_skill_receipt("A", "node:example"))["targetId"] == sid

        with pytest.raises(db.PersonalSkillConflict) as stale:
            await db.apply_personal_skill_change("A", **{**args, "source_key": "other"})
        assert stale.value.code == "PERSONAL_SKILL_VERSION_CONFLICT"
        with pytest.raises(db.PersonalSkillNotFound):
            await db.apply_personal_skill_change("B", **args)
        duplicate = await db.apply_personal_skill_change("A", **{
            **args, "source_key": "", "instructions": "列出数据。\r\n记录局限性。", "expected_version": 2})
        assert duplicate == {**extended, "action": "reused"}
        assert await db.get_personal_skill_receipt("A", "") is None
        reused = await db.apply_personal_skill_change("A", **_change("reuse", source_key="review",
                                                      target_id=sid, expected_version=2))
        assert reused == duplicate
        assert (await db.get_personal_skill_receipt("A", "review"))["targetId"] == sid
        replacement = {**args, "source_key": "edit", "expected_version": 2,
                       "replacement_instructions": "先列出证据来源，再总结局限。"}
        assert (await db.apply_personal_skill_change("A", **replacement))["skill"]["version"] == 3
        assert (await db.get_personal_skill("A", sid))["instructions"] == replacement["replacement_instructions"]
        assert (await db.get_personal_skill_version("A", sid, 1))["instructions"] == first["instructions"]
        await db.update_personal_skill("A", sid, expected_version=3, **_content(enabled=False))
        with pytest.raises(db.PersonalSkillConflict) as disabled:
            await db.apply_personal_skill_change("A", **{**args, "source_key": "disable", "expected_version": 4})
        assert disabled.value.code == "PERSONAL_SKILL_DISABLED"
        assert await db.get_personal_skill_receipt("A", "disable") is None

    asyncio.run(scenario())


def test_receipt_failure_rolls_back_skill_and_revision_on_migrated_v11(db, monkeypatch):
    async def scenario():
        migrations = db.build_migrations
        with monkeypatch.context() as patch:
            patch.setattr(db, "build_migrations", lambda *a, **kw: migrations(*a, **kw)[:11])
            await db.init_db()
        before = await db.create_personal_skill("A", **_content())
        await db.init_db()
        assert await db.get_personal_skill("A", before["id"]) == before
        async with db.get_db() as conn:
            await conn.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON personal_skill_change_receipts
                                  BEGIN SELECT RAISE(ABORT, 'injected receipt failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="injected receipt failure"):
            await db.apply_personal_skill_change("A", **_change(catalog={before["id"]: 1}))
        with pytest.raises(sqlite3.IntegrityError, match="injected receipt failure"):
            await db.apply_personal_skill_change("A", **_change("extend", target_id=before["id"], expected_version=1))
        assert len(await db.list_personal_skills("A")) == 1
        assert await db.get_personal_skill("A", before["id"]) == before
        assert len(await db.list_personal_skill_versions("A", before["id"])) == 1
        assert await db.get_personal_skill_receipt("A", "chat:question-1") is None

    asyncio.run(scenario())
