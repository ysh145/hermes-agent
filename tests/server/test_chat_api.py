import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


class FakeAgentRunner:
    def run(self, tenant, message, session_id):
        assert tenant.workspace_id == "workspace_1"
        yield {"event": "message.delta", "data": {"text": "hello"}}
        yield {"event": "message.complete", "data": {"text": "hello"}}


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_chat_endpoint_streams_events():
    client = TestClient(
        create_app(
            repository=_repo(),
            token_map={"token-user-1": "user_1"},
            agent_runner=FakeAgentRunner(),
        )
    )

    response = client.post(
        "/api/workspaces/workspace_1/chat",
        headers={"Authorization": "Bearer token-user-1"},
        json={"message": "hi", "session_id": "session_1"},
    )

    assert response.status_code == 200
    assert "event: message.delta" in response.text
    assert "event: message.complete" in response.text
