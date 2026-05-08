import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.executors.local_profile import LocalProfileExecutor
from server.repositories import PlatformRepository
from server.runtime_pool import AgentRuntimePool


class EchoRunner:
    def run(self, tenant, message, session_id):
        yield {"event": "message.delta", "data": {"text": f"{tenant.workspace_id}:{message}"}}
        yield {"event": "message.complete", "data": {"text": f"{tenant.workspace_id}:{message}"}}


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")
    repo.create_workspace("workspace_2", "org_1", "Other")
    return repo


def test_two_workspaces_keep_chat_and_files_separate(tmp_path):
    repo = _repo()
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    client = TestClient(
        create_app(
            repository=repo,
            token_map={"token-user-1": "user_1"},
            runtime_pool=pool,
            agent_runner=EchoRunner(),
        )
    )
    headers = {"Authorization": "Bearer token-user-1"}

    first_chat = client.post(
        "/api/workspaces/workspace_1/chat",
        headers=headers,
        json={"message": "hi"},
    )
    second_chat = client.post(
        "/api/workspaces/workspace_2/chat",
        headers=headers,
        json={"message": "hi"},
    )
    assert "workspace_1:hi" in first_chat.text
    assert "workspace_2:hi" in second_chat.text

    first_upload = client.post(
        "/api/workspaces/workspace_1/files",
        headers=headers,
        files={"file": ("a.txt", b"one", "text/plain")},
    )
    second_upload = client.post(
        "/api/workspaces/workspace_2/files",
        headers=headers,
        files={"file": ("a.txt", b"two", "text/plain")},
    )
    first_file_id = first_upload.json()["file"]["id"]
    second_file_id = second_upload.json()["file"]["id"]

    assert client.get(f"/api/workspaces/workspace_1/files/{first_file_id}", headers=headers).content == b"one"
    assert client.get(f"/api/workspaces/workspace_2/files/{second_file_id}", headers=headers).content == b"two"
    assert client.get(f"/api/workspaces/workspace_1/files/{second_file_id}", headers=headers).status_code == 404
