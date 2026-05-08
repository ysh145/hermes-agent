from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server.tenant_context import TenantContext, TenantRole


@dataclass(slots=True)
class PostgresRepository:
    conn: Any

    def apply_schema(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self.conn.cursor() as cursor:
            cursor.execute(schema)
        self.conn.commit()

    def create_user(self, user_id: str, email: str) -> None:
        self.conn.execute(
            "INSERT INTO users (id, email) VALUES (%s, %s)",
            (user_id, email),
        )
        self.conn.commit()

    def upsert_user(self, user_id: str, email: str) -> None:
        self.conn.execute(
            """
            INSERT INTO users (id, email) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email
            """,
            (user_id, email),
        )
        self.conn.commit()

    def create_organization(self, org_id: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO organizations (id, name) VALUES (%s, %s)",
            (org_id, name),
        )
        self.conn.commit()

    def upsert_organization(self, org_id: str, name: str) -> None:
        self.conn.execute(
            """
            INSERT INTO organizations (id, name) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
            """,
            (org_id, name),
        )
        self.conn.commit()

    def add_membership(self, org_id: str, user_id: str, role: str) -> None:
        self.conn.execute(
            "INSERT INTO memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, user_id, role),
        )
        self.conn.commit()

    def upsert_membership(self, org_id: str, user_id: str, role: str) -> None:
        self.conn.execute(
            """
            INSERT INTO memberships (org_id, user_id, role) VALUES (%s, %s, %s)
            ON CONFLICT (org_id, user_id) DO UPDATE SET role = EXCLUDED.role
            """,
            (org_id, user_id, role),
        )
        self.conn.commit()

    def create_workspace(self, workspace_id: str, org_id: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO workspaces (id, org_id, name) VALUES (%s, %s, %s)",
            (workspace_id, org_id, name),
        )
        self.conn.commit()

    def upsert_workspace(self, workspace_id: str, org_id: str, name: str) -> None:
        self.conn.execute(
            """
            INSERT INTO workspaces (id, org_id, name) VALUES (%s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET org_id = EXCLUDED.org_id, name = EXCLUDED.name
            """,
            (workspace_id, org_id, name),
        )
        self.conn.commit()

    def list_workspaces_for_user(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT w.id, w.org_id, w.name, m.role
            FROM workspaces w
            JOIN memberships m ON m.org_id = w.org_id
            WHERE m.user_id = %s
            ORDER BY w.org_id, w.id
            """,
            (user_id,),
        ).fetchall()
        return [
            {
                "id": row[0],
                "org_id": row[1],
                "name": row[2],
                "role": row[3],
            }
            for row in rows
        ]

    def resolve_membership(self, user_id: str, workspace_id: str) -> TenantContext:
        row = self.conn.execute(
            """
            SELECT w.org_id, w.id AS workspace_id, m.user_id, m.role
            FROM workspaces w
            JOIN memberships m ON m.org_id = w.org_id
            WHERE w.id = %s AND m.user_id = %s
            """,
            (workspace_id, user_id),
        ).fetchone()
        if row is None:
            raise PermissionError("user is not a member of workspace organization")
        return TenantContext(row[0], row[1], row[2], TenantRole(row[3]))

    def create_session_index(
        self,
        *,
        session_id: str,
        org_id: str,
        workspace_id: str,
        owner_user_id: str,
        hermes_session_id: str,
        title: str,
        visibility: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO sessions_index
                (id, org_id, workspace_id, owner_user_id, hermes_session_id, title, visibility)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (session_id, org_id, workspace_id, owner_user_id, hermes_session_id, title, visibility),
        )
        self.conn.commit()

    def list_sessions(self, org_id: str, workspace_id: str, user_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, hermes_session_id, title, visibility
            FROM sessions_index
            WHERE org_id = %s AND workspace_id = %s
              AND (visibility = 'workspace' OR owner_user_id = %s)
            ORDER BY updated_at DESC
            """,
            (org_id, workspace_id, user_id),
        ).fetchall()
        return [
            {
                "id": row[0],
                "hermes_session_id": row[1],
                "title": row[2],
                "visibility": row[3],
            }
            for row in rows
        ]

    def create_file(
        self,
        *,
        file_id: str,
        org_id: str,
        workspace_id: str,
        owner_user_id: str,
        relative_path: str,
        content_type: str,
        size_bytes: int,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO files
                (id, org_id, workspace_id, owner_user_id, relative_path, content_type, size_bytes)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (file_id, org_id, workspace_id, owner_user_id, relative_path, content_type, size_bytes),
        )
        self.conn.commit()

    def list_files(self, org_id: str, workspace_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, relative_path, content_type, size_bytes
            FROM files
            WHERE org_id = %s AND workspace_id = %s
            ORDER BY created_at DESC
            """,
            (org_id, workspace_id),
        ).fetchall()
        return [
            {
                "id": row[0],
                "relative_path": row[1],
                "content_type": row[2],
                "size_bytes": row[3],
            }
            for row in rows
        ]

    def get_file(self, org_id: str, workspace_id: str, file_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT id, relative_path, content_type, size_bytes
            FROM files
            WHERE id = %s AND org_id = %s AND workspace_id = %s
            """,
            (file_id, org_id, workspace_id),
        ).fetchone()
        if row is None:
            raise FileNotFoundError(file_id)
        return {
            "id": row[0],
            "relative_path": row[1],
            "content_type": row[2],
            "size_bytes": row[3],
        }

    def record_audit_event(
        self,
        *,
        event_id: str,
        org_id: str,
        workspace_id: str | None,
        user_id: str,
        event_type: str,
        payload_json: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO audit_events
                (id, org_id, workspace_id, user_id, event_type, payload_json)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (event_id, org_id, workspace_id, user_id, event_type, payload_json),
        )
        self.conn.commit()
