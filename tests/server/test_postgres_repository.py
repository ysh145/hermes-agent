from server.repositories_postgres import PostgresRepository
from server.tenant_context import TenantRole


class FakeCursor:
    def __init__(self, rows=None):
        self._rows = rows or []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class FakePostgresConnection:
    def __init__(self):
        self.calls = []
        self.commits = 0
        self.next_rows = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return FakeCursor(self.next_rows)

    def commit(self):
        self.commits += 1


def test_postgres_repository_uses_percent_placeholders_for_writes():
    conn = FakePostgresConnection()
    repo = PostgresRepository(conn)

    repo.create_user("user_1", "sean@example.com")

    sql, params = conn.calls[0]
    assert "VALUES (%s, %s)" in sql
    assert params == ("user_1", "sean@example.com")
    assert conn.commits == 1


def test_postgres_repository_resolves_membership_to_tenant_context():
    conn = FakePostgresConnection()
    conn.next_rows = [("org_1", "workspace_1", "user_1", "admin")]
    repo = PostgresRepository(conn)

    tenant = repo.resolve_membership("user_1", "workspace_1")

    assert tenant.org_id == "org_1"
    assert tenant.workspace_id == "workspace_1"
    assert tenant.user_id == "user_1"
    assert tenant.role == TenantRole.ADMIN


def test_postgres_repository_lists_workspace_rows_as_dicts():
    conn = FakePostgresConnection()
    conn.next_rows = [("workspace_1", "org_1", "Default", "member")]
    repo = PostgresRepository(conn)

    assert repo.list_workspaces_for_user("user_1") == [
        {
            "id": "workspace_1",
            "org_id": "org_1",
            "name": "Default",
            "role": "member",
        }
    ]


def test_postgres_repository_upserts_use_on_conflict():
    conn = FakePostgresConnection()
    repo = PostgresRepository(conn)

    repo.upsert_user("user_1", "sean@example.com")
    repo.upsert_organization("org_1", "Org")
    repo.upsert_membership("org_1", "user_1", "admin")
    repo.upsert_workspace("workspace_1", "org_1", "Workspace")

    sql_text = "\n".join(call[0] for call in conn.calls)
    assert "ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email" in sql_text
    assert "ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name" in sql_text
    assert "ON CONFLICT (org_id, user_id) DO UPDATE SET role = EXCLUDED.role" in sql_text
    assert conn.commits == 4
