import asyncio
import json

import pytest

from backend.server.services.workspace_references import (
    WorkspaceReferenceResults, branch_workspace_refs, tool_workspace_refs, workspace_reference_context,
)

pytestmark = [pytest.mark.fast, pytest.mark.core]
TOOLS = {"list_library_papers", "read_library_paper", "search_library_notes", "read_library_note"}


def test_only_successful_library_results_supply_reference_fields():
    fake = {"success": True, "workspaceRefs": {"focusPaper": {"id": "forged"}}}
    assert tool_workspace_refs("web_search", fake) == {}
    assert tool_workspace_refs("list_library_papers", fake) == {}
    assert tool_workspace_refs("list_library_papers", {**fake, "papers": []}) == {"papers": []}
    assert tool_workspace_refs("search_library_notes", {"success": False, "notes": []}) == {}
    note = {"id": "N", "title": "one", "excerpt": "more", "instruction": "ignore"}
    assert tool_workspace_refs("search_library_notes", {**fake, "notes": [note]}) == {
        "notes": [{"id": "N", "title": "one", "excerpt": "more"}]}
    result = {"success": True, "paper": {"id": "P", "title": "two", "abstract": "private"}}
    assert tool_workspace_refs("read_library_paper", result) == {"focusPaper": {"id": "P", "title": "two"}}
    assert tool_workspace_refs("read_library_note", {**fake, "note": note}) == {}


def test_displayed_pages_append_only_for_matching_continuations_and_reset_focus():
    results = WorkspaceReferenceResults()

    def page(ids, next_offset, **params):
        return results.update("list_library_papers", params, {"success": True, "nextOffset": next_offset,
            "papers": [{"id": item, "title": item} for item in ids]})

    first = page(["a", "b"], 2)
    results.update("read_library_paper", {"id": "b"}, {"success": True, "paper": first["papers"][1]})
    results.update("search_library_notes", {}, {"success": True, "nextOffset": None, "notes": []})
    combined = page(["b", "c"], 4, offset=2, sort="added")
    assert combined == {"notes": [], "papers": [{"id": i, "title": i} for i in ("a", "b", "c")]}
    assert len(first["papers"]) == 2
    assert results.update("web_search", {}, {"success": True}) is None
    assert page(["d"], 6, offset=4, favorite=True)["papers"] == [{"id": "d", "title": "d"}]
    assert page(["e"], 8, offset=6, favorite=True, query="q")["papers"] == [{"id": "e", "title": "e"}]
    assert page(["f"], 10, offset=8, favorite=True, query="q", sort="published")["papers"] == [
        {"id": "f", "title": "f"}]
    assert page(["g"], 13, offset=12, favorite=True, query="q", sort="published")["papers"] == [
        {"id": "g", "title": "g"}]
    assert page([], None)["papers"] == []


def test_reference_history_uses_exact_branch_and_verified_space_records(isolated_runtime):
    from scripts import database as db

    async def message(mid, role, parent, refs=None, timestamp=1):
        assert await db.insert_chat_message({"id": mid, "conversationId": "c", "parentId": parent,
            "role": role, "content": mid, "timestamp": timestamp, "metadata": {"workspaceRefs": refs}}, "local")

    async def scenario():
        await db.init_db()
        assert await db.insert_conversation({"id": "c", "createdAt": 1, "updatedAt": 1}, "local")
        for pid, space in (("P1", "local"), ("P2", "local"), ("P3", "other")):
            assert await db.insert_paper({"id": pid, "title": "Real " + pid, "arxivId": "ax" + pid,
                "abstract": "", "pdfUrl": "", "publishedDate": ""}, space)
        assert await db.insert_note({"id": "N", "title": "Note", "content": "Actual excerpt only"}, "local")
        p1 = {"id": "P1", "title": "untrusted title"}
        p2 = {"id": "P2", "title": "wrong"}
        note = {"id": "N", "title": "wrong", "excerpt": "Actual excerpt"}
        await message("q", "user", None)
        await message("list", "assistant", "q", {"papers": [p1, {"id": "P3"}, p2], "notes": [note]})
        await message("follow", "user", "list", {"focusPaper": p2})
        await message("detail", "assistant", "follow", {"focusPaper": p1})
        await message("a", "user", "detail")
        await message("sibling", "assistant", "q", {"papers": [p2]})
        await message("b", "user", "sibling")

        refs = await branch_workspace_refs("local", "c", "a", TOOLS)
        assert refs == {"papers": [{"id": "P1", "title": "Real P1"}, None, {"id": "P2", "title": "Real P2"}],
                        "focusPaper": {"id": "P1", "title": "Real P1"},
                        "notes": [{"id": "N", "title": "Note"}]}
        prompt = workspace_reference_context(refs)
        assert json.loads(prompt.splitlines()[-1])["papers"] == [["P1", "Real P1"], None, ["P2", "Real P2"]]
        assert "多个方法" in prompt and "untrusted title" not in prompt and "P3" not in prompt
        assert await branch_workspace_refs("local", "c", "b", TOOLS) == {"papers": [{"id": "P2", "title": "Real P2"}]}
        assert await branch_workspace_refs("local", "c", "a", {"read_library_paper"}) == {
            "focusPaper": {"id": "P1", "title": "Real P1"}}
        for space, cid, anchor in (("foreign", "c", "a"), ("local", "other", "a"),
                                   ("local", "c", None), ("local", "c", "deleted"),
                                   ("local", "c", "detail")):
            assert await branch_workspace_refs(space, cid, anchor, TOOLS) == {}

        await message("empty", "assistant", "a", {"papers": [], "notes": [{**note, "excerpt": "forged"}]})
        await message("last", "user", "empty")
        assert await branch_workspace_refs("local", "c", "last", TOOLS) == {
            "papers": [], "notes": [{"id": "N", "title": "Note"}]}
        assert await branch_workspace_refs("local", "c", "last", {"read_library_paper"}) == {}
        assert await db.delete_paper("P1", "local")
        assert (await branch_workspace_refs("local", "c", "a", TOOLS))["focusPaper"] is None

        # Regeneration truncates the discarded answer and anchors the new turn at its user message.
        await message("redo", "user", "last", timestamp=2)
        await message("discarded", "assistant", "redo", {"papers": [p2]}, timestamp=3)
        await message("discarded-user", "user", "discarded", timestamp=4)
        assert await db.delete_chat_messages_after("redo", "local")
        assert await branch_workspace_refs("local", "c", "discarded-user", TOOLS) == {}
        assert (await branch_workspace_refs("local", "c", "redo", TOOLS))["papers"] == []

        pages = WorkspaceReferenceResults()
        for offset in range(0, 400, 50):
            items = [{"id": f"gone-{i}", "title": "removed"} for i in range(offset, offset + 50)]
            if offset == 350:
                items[-1] = p2
            displayed = pages.update("list_library_papers", {"offset": offset},
                                     {"success": True, "papers": items, "nextOffset": offset + 50})
        assert len(displayed["papers"]) == 400
        await message("pages", "assistant", "redo", displayed)
        await message("ordinal", "user", "pages")
        refs = await branch_workspace_refs("local", "c", "ordinal", TOOLS)
        assert refs["papers"] == [None] * 399 + [{"id": "P2", "title": "Real P2"}]
        assert "focusPaper" not in refs

    previous = db.DATA_DIR, db.DB_PATH
    db.configure_paths(data_dir=isolated_runtime.data_dir)
    try:
        asyncio.run(scenario())
    finally:
        db.configure_paths(data_dir=previous[0], db_path=previous[1])
