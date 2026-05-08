import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.executors.local_profile import LocalProfileExecutor
from server.repositories import PlatformRepository
from server.runtime_pool import AgentRuntimePool


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_file_upload_list_and_download_are_workspace_scoped(tmp_path):
    repo = _repo()
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    client = TestClient(
        create_app(
            repository=repo,
            token_map={"token-user-1": "user_1"},
            runtime_pool=pool,
        )
    )
    headers = {"Authorization": "Bearer token-user-1"}

    upload = client.post(
        "/api/workspaces/workspace_1/files",
        headers=headers,
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert upload.status_code == 200
    file_id = upload.json()["file"]["id"]

    listing = client.get("/api/workspaces/workspace_1/files", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["files"][0]["id"] == file_id

    download = client.get(f"/api/workspaces/workspace_1/files/{file_id}", headers=headers)
    assert download.status_code == 200
    assert download.content == b"hello"
