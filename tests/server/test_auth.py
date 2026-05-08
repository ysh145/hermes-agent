import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_health_is_public():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_workspace_endpoint_requires_bearer_token():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/api/workspaces/workspace_1/sessions")

    assert response.status_code == 401


def test_workspace_endpoint_resolves_membership_from_token():
    client = TestClient(create_app(repository=_repo(), token_map={"token-user-1": "user_1"}))

    response = client.get(
        "/api/workspaces/workspace_1/sessions",
        headers={"Authorization": "Bearer token-user-1"},
    )

    assert response.status_code == 200
    assert response.json() == {"sessions": []}


def test_status_endpoint_returns_authenticated_service_state():
    client = TestClient(create_app(repository=_repo(), token_map={"token-user-1": "user_1"}))

    response = client.get(
        "/api/status",
        headers={"Authorization": "Bearer token-user-1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["user_id"] == "user_1"
    assert body["runner"]["type"] == "EmptyAgentRunner"
    assert body["runtime_count"] == 0
    assert body["workspaces"] == [
        {
            "id": "workspace_1",
            "org_id": "org_1",
            "name": "Default",
            "role": "admin",
        }
    ]
