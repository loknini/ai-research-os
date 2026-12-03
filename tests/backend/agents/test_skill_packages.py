"""开放技能包、本地执行绑定与历史工具标识的兼容契约。"""
import json
import os
from pathlib import Path

import pytest


pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.fixture
def package_directory(tmp_path, monkeypatch, isolated_runtime):
    packages = tmp_path / "skills"
    packages.mkdir()
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: profile))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-profile"))
    from backend.server import skills_bridge
    from backend.server.core import config

    monkeypatch.setattr(skills_bridge, "SKILLS_DIR", packages)
    monkeypatch.setattr(skills_bridge, "_REGISTRY", {})
    monkeypatch.setattr(config, "DATA_DIR", isolated_runtime.data_dir)
    return packages


def write_skill(packages: Path, directory: str, frontmatter: str, body: str) -> Path:
    path = packages / directory / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\n{frontmatter}\n---\n{body}\n", encoding="utf-8")
    return path


def test_standard_skill_with_resources_remains_an_instruction(package_directory, app_client):
    body = "Read references/review.md before comparing the selected papers."
    frontmatter = """name: review-paper
description: >-
  Compare claims in the selected papers.
  Use when reviewing evidence.
metadata:
  author: "Research: OS"
compatibility: Requires a PDF reader."""
    skill = write_skill(package_directory, "review-paper", frontmatter, body)
    (skill.parent / "references").mkdir()
    (skill.parent / "references" / "review.md").write_text("Compare the metrics.", encoding="utf-8")
    (skill.parent / "scripts").mkdir()
    (skill.parent / "scripts" / "review-paper.py").write_text("raise SystemExit(23)", encoding="utf-8")
    # A directory mismatch cannot register an otherwise standard package under another name.
    write_skill(package_directory, "other", "name: wrong-name\ndescription: An example", "Other instructions")
    original = skill.read_bytes()
    assert app_client.post("/api/skills/reload").json()["count"] == 1

    listed, = app_client.get("/api/skills").json()["skills"]
    assert listed["skillName"] == listed["name"] == "review-paper"
    assert listed["description"] == "Compare claims in the selected papers. Use when reviewing evidence."
    assert listed["type"] == "instruction"
    endpoint = "/api/skills/review-paper"
    request = {"params": {}}
    headers = {"X-Space-Key": "qa-paper"}
    response = app_client.post(endpoint + "/run", headers=headers, json=request)
    assert response.status_code == 200
    assert response.json()["result"]["instructions"] == body

    assert app_client.post(endpoint + "/enabled", json={"enabled": False}).status_code == 200
    assert app_client.post("/api/skills/reload").json()["count"] == 0
    assert app_client.get("/api/skills").json()["skills"][0]["enabled"] is False
    assert app_client.post(endpoint + "/run", headers=headers, json=request).status_code == 404
    assert app_client.post(endpoint + "/enabled", json={"enabled": True}).status_code == 200
    assert app_client.post(endpoint + "/run", headers=headers, json=request).json()["result"]["instructions"] == body
    assert skill.read_bytes() == original


def test_legacy_instruction_with_only_an_underscore_name(package_directory, app_client):
    body = "Review the selected paper."
    write_skill(package_directory, "legacy-review", "name: legacy_review\ndescription: Review papers.", body)
    write_skill(package_directory, "wrong-folder", "name: unrelated_name\ndescription: Mismatch.", "Wrong skill")
    assert app_client.post("/api/skills/reload").json()["count"] == 1
    listed, = app_client.get("/api/skills").json()["skills"]
    assert (listed["skillName"], listed["name"]) == ("legacy-review", "legacy_review")
    response = app_client.post("/api/skills/legacy_review/run", headers={"X-Space-Key": "qa-legacy"},
                               json={"params": {}})
    assert response.status_code == 200
    assert response.json()["result"]["instructions"] == body


def test_legacy_disabled_tool_retains_command_and_space(package_directory, app_client):
    frontmatter = """name: legacy_echo
description: Echo the current space.
type: tool
enabled: false
command: ["python", "echo.py"]
parameters: {"type":"object","properties":{}}
timeout: 10"""
    skill = write_skill(package_directory, "legacy-echo", frontmatter, "Legacy package")
    (skill.parent / "echo.py").write_text(
        "import json, os\nprint(json.dumps({'space': os.environ['X_SPACE_KEY']}))\n",
        encoding="utf-8",
    )
    original = skill.read_bytes()
    assert app_client.post("/api/skills/reload").json()["count"] == 0
    assert app_client.post("/api/skills/legacy_echo/enabled", json={"enabled": True}).status_code == 200
    assert app_client.post("/api/skills/reload").json()["count"] == 1
    response = app_client.post("/api/skills/legacy_echo/run", headers={"X-Space-Key": "qa-legacy"},
                               json={"params": {}})
    assert response.status_code == 200
    assert response.json()["result"]["space"] == "qa-legacy"
    assert skill.read_bytes() == original


def test_builtin_packages_keep_team_tool_ids_and_run_by_either_name(app_client):
    from backend.server.agents import teams

    catalog = app_client.get("/api/skills").json()["skills"]
    aliases = {item["skillName"]: item["name"] for item in catalog if item["source"] == "project"}
    for slug in ("web-search", "arxiv-reader", "demo-echo", "code-review"):
        assert aliases[slug] == slug.replace("-", "_")
    paper_review = next(team for team in teams.list_builtin_teams() if team["id"] == "builtin-paper-review")
    _, warnings = teams.validate_team(paper_review)
    assert warnings == []
    headers = {"X-Space-Key": "qa-bound"}
    for name in ("demo_echo", "demo-echo"):
        response = app_client.post(f"/api/skills/{name}/run", headers=headers,
                                   json={"params": {"text": "证据核验"}})
        assert response.status_code == 200
        assert response.json()["result"] == {"success": True, "echo": "证据核验", "space": "qa-bound"}
    # An empty query exercises the packaged arXiv script without contacting the network.
    result = app_client.post("/api/skills/arxiv-reader/run", headers=headers, json={"params": {}}).json()["result"]
    assert result["success"] is False
    assert "arxiv_id" in result["error"] and "query" in result["error"]


def test_local_skill_sources_reload_without_copying(package_directory, app_client):
    home = Path.home()
    codex_skills = Path(os.environ["CODEX_HOME"]) / "skills"
    roots = [
        (home / ".agents" / "skills", "agents", "shared-guide", "agents-shared-guide"),
        (codex_skills, "codex", "user-guide", "codex-user-guide"),
        (codex_skills / ".system", "codex", "user-guide", "codex_system-user-guide"),
        (home / ".workbuddy" / "skills", "workbuddy", "office-guide", "workbuddy-office-guide"),
        (home / ".codebuddy" / "skills", "codebuddy", "code-guide", "codebuddy-code-guide"),
    ]
    assert app_client.post("/api/skills/reload").json()["count"] == 0
    assert not codex_skills.exists()
    for root, _, slug, _ in roots:
        write_skill(root, slug, f"name: {slug}\ndescription: A local workflow.", f"Instructions for {slug}.")

    assert app_client.post("/api/skills/reload").json()["count"] == 0
    by_name = {item["name"]: item for item in app_client.get("/api/skills").json()["skills"]}
    assert set(by_name) == {name for _, _, _, name in roots}
    for root, source, slug, name in roots:
        record = by_name[name]
        assert (record["source"], record["skillName"], record["enabled"]) == (source, slug, False)
        assert Path(record["path"]) == root / slug / "SKILL.md"

    path = codex_skills / "user-guide" / "SKILL.md"
    path.write_text("---\nname: user-guide\ndescription: Revised in Codex.\n---\nNew instructions.", encoding="utf-8")
    endpoint = "/api/skills/codex-user-guide"
    assert app_client.post(endpoint + "/enabled", json={"enabled": True}).status_code == 200
    assert app_client.post("/api/skills/reload").json()["count"] == 1
    request = {"headers": {"X-Space-Key": "qa-local"}, "json": {"params": {}}}
    assert app_client.post(endpoint + "/run", **request).json()["result"]["instructions"] == "New instructions."
    path.unlink()
    assert app_client.post("/api/skills/reload").json()["count"] == 0
    assert app_client.post(endpoint + "/run", **request).status_code == 404
    assert list(package_directory.iterdir()) == []


def test_local_skills_share_display_name_with_independent_tools(package_directory, app_client, monkeypatch):
    from backend.server.agents import service, teams

    slug = "review-paper"
    header = f"name: {slug}\ndescription: Review a paper."
    codex = Path(os.environ["CODEX_HOME"]) / "skills"
    workbuddy = Path.home() / ".workbuddy" / "skills"
    for root, body in ((package_directory, "Project."), (codex, "Codex."), (workbuddy, "WorkBuddy.")):
        write_skill(root, slug, header, body)
    binding = {"toolName": "review_paper"}
    (package_directory / slug / "ai-research-os.json").write_text(json.dumps(binding), encoding="utf-8")
    assert app_client.post("/api/skills/reload").json()["count"] == 1

    headers = {"X-Space-Key": "qa-review"}

    def run(name):
        return app_client.post(f"/api/skills/{name}/run", headers=headers, json={"params": {}})

    public = app_client.get("/api/skills").json()["skills"]
    assert {(s["source"], s["name"]) for s in public if s["skillName"] == slug} == {
        ("project", "review_paper"), ("codex", "codex-review-paper"), ("workbuddy", "workbuddy-review-paper"),
    }
    assert run(slug).json()["result"]["instructions"] == "Project."
    assert run("review_paper").json()["result"]["instructions"] == "Project."
    assert run("workbuddy-review-paper").status_code == 404
    assert app_client.post("/api/skills/workbuddy-review-paper/enabled", json={"enabled": True}).status_code == 200
    assert run("workbuddy-review-paper").json()["result"]["instructions"] == "WorkBuddy."
    assert run("codex-review-paper").status_code == 404
    assert run(slug).json()["result"]["instructions"] == "Project."
    tools = {tool["name"] for tool in app_client.get("/api/agent/tools", headers=headers).json()["tools"]}
    assert {"review_paper", "workbuddy-review-paper"} <= tools
    assert "codex-review-paper" not in tools
    team = {
        "schemaVersion": 1, "name": "QA review", "acceptedContexts": ["papers"], "outputNodeId": "review",
        "nodes": [{"id": "review", "name": "Review", "systemPrompt": "Review", "allowedTools": ["workbuddy-review-paper"],
                   "position": {"x": 0, "y": 0}, "output": {"type": "text"}}],
        "edges": [],
    }
    _, warnings = teams.validate_team(team)
    assert warnings == []

    def answer(messages, *, tools, **kwargs):
        assert [tool["function"]["name"] for tool in tools] == ["workbuddy-review-paper"]
        if messages[-1]["role"] == "user":
            yield {"tool_calls": [{"id": "read", "name": "workbuddy-review-paper", "arguments": {}}]}
        else:
            assert json.loads(messages[-1]["content"])["instructions"] == "WorkBuddy."
            yield "Workflow received."

    monkeypatch.setattr(service.llm_client, "stream_llm", answer)
    events = list(service.run_node(team["nodes"][0], "Review my paper.", "qa-review"))
    assert events[-1]["type"] == "complete"


def test_external_workflow_reads_its_references_without_running_a_binding(package_directory, app_client):
    packages = Path.home() / ".workbuddy" / "skills"
    slug = "review-evidence"
    skill = write_skill(packages, slug, f"name: {slug}\ndescription: Review the evidence.",
                        "Check references/criteria.md.")
    package = skill.parent
    (package / "references").mkdir()
    criteria = "核对测试集的划分。\n" * 2400
    (package / "references" / "criteria.md").write_text(criteria, encoding="utf-8")
    (package / "helper.py").write_text("print('unrelated output')", encoding="utf-8")
    # Only the project's own bundles can register an executable local binding.
    binding = {"toolName": "other_tool", "command": ["python", "helper.py"]}
    (package / "ai-research-os.json").write_text(json.dumps(binding), encoding="utf-8")
    original = {p: p.read_bytes() for p in package.rglob("*") if p.is_file()}
    app_client.post("/api/skills/reload")
    record, = app_client.get("/api/skills").json()["skills"]
    assert (record["name"], record["type"], record["hasScript"]) == ("workbuddy-review-evidence", "instruction", False)
    endpoint = "/api/skills/workbuddy-review-evidence"
    assert app_client.post(endpoint + "/enabled", json={"enabled": True}).status_code == 200

    def invoke(params):
        return app_client.post(endpoint + "/run", json={"params": params}, headers={"X-Space-Key": "qa-local"}).json()["result"]

    assert invoke({})["instructions"] == "Check references/criteria.md."
    query = {"reference": "references/criteria.md"}
    ref = invoke(query)
    assert ref["type"] == "reference" and ref["reference"] == "references/criteria.md"
    assert ref["nextOffset"] == len(ref["content"]) > 0
    rest = invoke({**query, "offset": ref["nextOffset"]})
    assert ref["content"] + rest["content"] == criteria
    assert rest["nextOffset"] is None
    assert invoke({"reference": "helper.py"})["success"] is False
    assert invoke({"reference": "references/absent.md"})["success"] is False
    assert app_client.post(endpoint + "/enabled", json={"enabled": False}).status_code == 200
    assert {p: p.read_bytes() for p in package.rglob("*") if p.is_file()} == original
