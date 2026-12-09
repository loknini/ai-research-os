import asyncio

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.fixture
def library(app_client):
    from backend.server.services.chat_tools import execute_chat_tool
    from scripts import database

    async def seed():
        records = [("b", 100, "2025", True), ("a", 100, "2024", False),
                   ("c", 50, "2025", True), ("hidden", 200, "2026", True)]
        for paper_id, added, date, favorite in records:
            space = "other" if paper_id == "hidden" else "home"
            assert await database.insert_paper({
                "id": paper_id, "title": f"Paper {paper_id}", "arxivId": "arxiv-" + paper_id,
                "authors": ["李华"], "abstract": f"Abstract {paper_id}", "summary": "Saved summary",
                "publishedDate": date, "addedAt": added, "isFavorite": favorite, "pdfUrl": "",
            }, space)
        for note_id in ("mine", "private"):
            assert await database.insert_note({
                "id": note_id, "title": note_id, "isFavorite": True,
                "content": "文" * 300 + "100%_MATCH" + "尾" * 4000,
            }, "home" if note_id == "mine" else "other")
        assert await database.insert_note({"id": "empty", "title": "blank", "content": ""}, "home")

    asyncio.run(seed())

    def run(name, params, space="home"):
        return execute_chat_tool(name, params, space_id=space)
    return run


def test_papers_page_filters_stable_sort_and_host_space(library):
    def page(**params):
        result = library("list_library_papers", params)
        assert result["success"]
        return [p["id"] for p in result["papers"]], result["total"], result["nextOffset"]

    assert page(limit=1) == (["a"], 3, 1)
    assert page(limit=1, offset=1) == (["b"], 3, 2)
    assert page(sort="published") == (["b", "c", "a"], 3, None)
    assert page(query="李华", favorite=True) == (["b", "c"], 2, None)
    assert page(favorite=False) == (["a"], 1, None)
    assert page(query="%", offset=1) == ([], 0, None)
    assert page(offset=10) == ([], 3, None)
    for params in ({"space_id": "other"}, {"limit": 1000}, {"offset": -1},
                   {"favorite": "false"}, {"sort": "sql"}):
        assert library("list_library_papers", params)["error"] == "INVALID_TOOL_ARGUMENTS"
    assert library("read_library_paper", {"id": "hidden"})["error"] == "NOT_FOUND"


def test_workspace_counts_match_dashboard_and_stay_in_space(library):
    from scripts import database

    async def seed_tasks_and_projects():
        for key, status in enumerate(("todo", "in_progress", "done", "archived")):
            assert await database.insert_task({"id": str(key), "title": "任务", "status": status}, "home")
        assert await database.insert_task({"id": "other-task", "title": "其他空间任务"}, "other")
        for space in ("home", "other"):
            assert await database.insert_project({"id": space + "-project", "name": "项目"}, space)

    asyncio.run(seed_tasks_and_projects())
    assert library("get_stats", {})["stats"] == {
        "papers": 3, "notes": 2, "projects": 1, "tasks": 4, "openTasks": 2,
    }
    assert library("get_stats", {}, "empty")["stats"] == {
        "papers": 0, "notes": 0, "projects": 0, "tasks": 0, "openTasks": 0,
    }


def test_imported_and_manually_added_papers_share_a_timeline(library):
    from scripts import database

    async def add_papers():
        for pid, added, published in (
            ("z-old", 1_700_000_000_200, "2024-01-02T00:00:00+08:00"),
            ("a-new", 1_700_000_001, "2024-01-01T17:00:00Z"),
        ):
            assert await database.insert_paper({
                "id": pid, "title": "Timeline " + pid, "arxivId": "arxiv-" + pid, "addedAt": added,
                "abstract": "a" * 4500, "pdfUrl": "", "publishedDate": published,
            }, "home")

    asyncio.run(add_papers())
    result = library("list_library_papers", {"query": "Timeline"})
    assert result["sort"] == "added"
    assert [row["id"] for row in result["papers"]] == ["a-new", "z-old"]
    assert result["papers"][0]["addedAt"] == 1_700_000_001_000
    detail = library("read_library_paper", {"id": "a-new"})["paper"]
    assert detail["addedAt"] == result["papers"][0]["addedAt"]
    assert len(detail["abstract"]) == 4000 and detail["abstractTruncated"]
    published = library("list_library_papers", {"sort": "published", "query": "Timeline"})
    assert [row["id"] for row in published["papers"]] == ["a-new", "z-old"]


def test_read_paper_separates_indexed_evidence_and_metadata(library):
    from scripts import database

    result = library("read_library_paper", {"id": "a"})
    assert result["paper"]["abstract"] == "Abstract a"
    assert result["paper"]["summary"] == "Saved summary"
    assert result["paper"]["evidenceSource"] == "abstract"
    assert result["paper"]["evidence"] == []
    assert "localPath" not in result["paper"]

    async def index():
        for space, paper_id, content, generation in (
            ("home", "a", "real PDF text", None), ("other", "b", "private PDF", None),
            ("home", "c", "unpublished PDF", "building"),
        ):
            source = f"{space}-{paper_id}"
            assert await database.create_rag_source(source, space, "Papers", [], False, [], kind="paper")
            doc = {"id": paper_id + "#pdf", "source_id": source, "file_type": "pdf",
                   "section": "fulltext", "generation_id": generation}
            assert await database.store_rag_document_chunks(doc, [
                {"id": source + str(i), "doc_id": doc["id"], "source_id": source,
                 "chunk_index": i, "content": content, "page_start": i + 1, "page_end": i + 1,
                 "provenance": {"sectionPath": ["Methods"]}, "generation_id": generation}
                for i in range(2)], space)

    asyncio.run(index())
    result = library("read_library_paper", {"id": "a", "limit": 1})
    assert result["nextOffset"] == 1 and result["total"] == 2
    assert result["paper"]["evidenceSource"] == "indexed_pdf"
    assert result["paper"]["evidence"] == [
        {"chunkId": "home-a0", "pageStart": 1, "pageEnd": 1, "sectionPath": ["Methods"],
         "text": "real PDF text", "truncated": False}]
    assert library("read_library_paper", {"id": "a", "offset": 1})["paper"]["evidence"][0]["pageStart"] == 2
    empty = library("read_library_paper", {"id": "a", "offset": 2})
    assert empty["total"] == 2 and empty["nextOffset"] is None
    assert empty["paper"]["evidenceSource"] == "abstract" and empty["paper"]["evidence"] == []
    for paper_id in ("b", "c"):
        assert library("read_library_paper", {"id": paper_id})["paper"]["evidenceSource"] == "abstract"


def test_note_search_returns_matching_source_and_paged_original(library):
    matches = library("search_library_notes", {"query": "%_match", "favorite": True})
    assert matches["total"] == 1
    note = matches["notes"][0]
    assert note["id"] == note["title"] == "mine"
    assert len(note["excerpt"]) == 240 and "%_MATCH" in note["excerpt"]
    result = library("read_library_note", {"id": "mine", "offset": note["excerptOffset"], "limit": 240})
    assert result["note"]["excerpt"] == note["excerpt"]
    assert result["nextOffset"] == note["excerptOffset"] + 240
    assert result["total"] == 4310
    assert library("read_library_note", {"id": "private"})["error"] == "NOT_FOUND"
    assert library("search_library_notes", {"favorite": False})["notes"][0]["id"] == "empty"
    assert library("read_library_note", {"id": "empty"})["note"]["excerpt"] == ""
    assert library("read_library_note", {"id": "mine", "offset": 10000})["nextOffset"] is None
