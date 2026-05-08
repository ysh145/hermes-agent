import sqlite3

from server.repositories import PlatformRepository


def test_repository_creates_org_workspace_and_membership():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()

    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")

    ctx = repo.resolve_membership("user_1", "workspace_1")

    assert ctx.org_id == "org_1"
    assert ctx.workspace_id == "workspace_1"
    assert ctx.user_id == "user_1"
    assert ctx.role == "admin"


def test_repository_session_index_is_scoped_to_workspace():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    repo.create_workspace("workspace_2", "org_1", "Other")

    repo.create_session_index(
        session_id="session_1",
        org_id="org_1",
        workspace_id="workspace_1",
        owner_user_id="user_1",
        hermes_session_id="hermes_1",
        title="First",
        visibility="private",
    )

    assert len(repo.list_sessions("org_1", "workspace_1", "user_1")) == 1
    assert repo.list_sessions("org_1", "workspace_2", "user_1") == []


def test_repository_lists_only_workspaces_available_to_user():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_user("user_2", "alex@example.com")
    repo.create_organization("org_1", "Acme")
    repo.create_organization("org_2", "Other")
    repo.add_membership("org_1", "user_1", "member")
    repo.add_membership("org_2", "user_2", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")
    repo.create_workspace("workspace_2", "org_2", "Other")

    assert repo.list_workspaces_for_user("user_1") == [
        {
            "id": "workspace_1",
            "org_id": "org_1",
            "name": "Default",
            "role": "member",
        }
    ]


def test_repository_upserts_seed_data_idempotently():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()

    repo.upsert_user("user_1", "old@example.com")
    repo.upsert_user("user_1", "new@example.com")
    repo.upsert_organization("org_1", "Old")
    repo.upsert_organization("org_1", "New")
    repo.upsert_membership("org_1", "user_1", "member")
    repo.upsert_membership("org_1", "user_1", "admin")
    repo.upsert_workspace("workspace_1", "org_1", "Old")
    repo.upsert_workspace("workspace_1", "org_1", "New")

    assert repo.resolve_membership("user_1", "workspace_1").role == "admin"
    assert repo.list_workspaces_for_user("user_1") == [
        {
            "id": "workspace_1",
            "org_id": "org_1",
            "name": "New",
            "role": "admin",
        }
    ]
