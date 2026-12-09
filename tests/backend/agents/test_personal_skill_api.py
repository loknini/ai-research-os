"""个人技能管理使用空间键和乐观并发版本，部署级技能由另一组路由管理。"""
import pytest


pytestmark = [pytest.mark.core, pytest.mark.fast]
BASE = "/api/personal-skills"
HEADERS = {"X-Space-Key": "research-alpha", "X-Forwarded-For": "192.0.2.22"}
DRAFT = {"name": "论文速读", "description": "读论文时提炼方法和实验。", "instructions": "列出方法、证据与局限。"}


def test_manage_revise_and_restore_without_admin_token(app_client):
    assert app_client.get("/api/skills", headers=HEADERS).status_code == 403
    assert app_client.get(BASE, headers=HEADERS).json()["skills"] == []
    created = app_client.post(BASE, headers=HEADERS, json=DRAFT)
    assert created.status_code == 201, created.text
    skill = created.json()["skill"]
    path = f"{BASE}/{skill['id']}"
    assert skill["version"] == 1 and skill["enabled"]
    assert app_client.get(path, headers=HEADERS).json()["skill"] == skill
    listed, = app_client.get(BASE, headers=HEADERS).json()["skills"]
    assert listed["id"] == skill["id"] and "instructions" not in listed

    edit = {**DRAFT, "enabled": False, "name": "复核论文", "instructions": "核对实验基线。", "expectedVersion": 1}
    updated = app_client.put(path, headers=HEADERS, json=edit).json()["skill"]
    assert updated["id"] == skill["id"] and updated["version"] == 2 and not updated["enabled"]
    stale = app_client.put(path, headers=HEADERS, json=edit)
    assert stale.status_code == 409 and stale.json()["error"] == "PERSONAL_SKILL_VERSION_CONFLICT"
    duplicate = app_client.post(BASE, headers=HEADERS, json={**DRAFT, "name": " 复核论文 "})
    assert duplicate.status_code == 409 and duplicate.json()["error"] == "PERSONAL_SKILL_NAME_CONFLICT"
    restored = app_client.post(f"{path}/versions/1/restore", headers=HEADERS, json={"expectedVersion": 2}).json()["skill"]
    assert restored["id"] == skill["id"] and restored["instructions"] == DRAFT["instructions"]
    assert restored["name"] == DRAFT["name"] and restored["version"] == 3 and restored["enabled"]
    history = app_client.get(f"{path}/versions", headers=HEADERS).json()["versions"]
    assert [v["version"] for v in history] == [3, 2, 1]
    assert history[0]["restoredFrom"] == 1 and all("instructions" not in v for v in history)
    assert app_client.get(f"{path}/versions/2", headers=HEADERS).json()["version"]["instructions"] == edit["instructions"]


def test_skill_and_history_are_private_to_space(app_client):
    skill = app_client.post(BASE, headers=HEADERS, json=DRAFT).json()["skill"]
    path = f"{BASE}/{skill['id']}"
    edit = {**DRAFT, "enabled": True, "expectedVersion": 1}
    other = {"X-Space-Key": "research-beta"}
    assert app_client.get(BASE).status_code == 400
    assert app_client.get(BASE, headers=other).json()["skills"] == []
    for endpoint in [path, f"{path}/versions", f"{path}/versions/1"]:
        assert app_client.get(endpoint, headers=other).status_code == 404
    assert app_client.put(path, headers=other, json=edit).status_code == 404
    assert app_client.post(f"{path}/versions/1/restore", headers=other, json={"expectedVersion": 1}).status_code == 404
    assert app_client.post(BASE, headers=other, json=DRAFT).status_code == 201
    assert app_client.get(f"{path}/versions/9", headers=HEADERS).status_code == 404
    assert app_client.get(path, headers=HEADERS).json()["skill"] == skill


def test_content_contract_accepts_instructions_and_validates_writes(app_client):
    for invalid in [
        {"instructions": " \n "}, {"name": "n" * 81}, {"description": "d" * 513},
        {"instructions": "x" * 16_001}, {"enabled": "true"}, {"space_id": "other"},
        {"command": ["python", "test.py"]},
    ]:
        assert app_client.post(BASE, headers=HEADERS, json={**DRAFT, **invalid}).status_code == 422
    assert app_client.get(BASE, headers=HEADERS).json()["skills"] == []
    skill = app_client.post(BASE, headers=HEADERS, json=DRAFT).json()["skill"]
    path = f"{BASE}/{skill['id']}"
    for missing in [{"enabled": True}, {"expectedVersion": 1}, {"enabled": True, "expectedVersion": True}]:
        assert app_client.put(path, headers=HEADERS, json={**DRAFT, **missing}).status_code == 422
