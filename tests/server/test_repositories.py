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
