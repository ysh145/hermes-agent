import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    return repo


def test_saas_ui_is_served_without_local_dashboard_controls():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/")

    assert response.status_code == 200
    assert "Hermes Workspace" in response.text
    assert "/api/workspaces/" in response.text
    assert "/api/status" in response.text
    assert "parseSseText" in response.text
    assert "/api/config" not in response.text
    assert "/api/env" not in response.text
