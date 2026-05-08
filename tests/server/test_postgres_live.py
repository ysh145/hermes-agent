import os
import uuid

import pytest

from server.db import repository_from_url


pytestmark = pytest.mark.skipif(
    not os.environ.get("HERMES_SAAS_TEST_DATABASE_URL"),
    reason="HERMES_SAAS_TEST_DATABASE_URL is not set",
)


def test_postgres_repository_live_smoke():
    import psycopg

    database_url = os.environ["HERMES_SAAS_TEST_DATABASE_URL"]
    schema = "hermes_saas_test_" + uuid.uuid4().hex[:12]
    with psycopg.connect(database_url, connect_timeout=5) as setup_conn:
        setup_conn.execute(f"CREATE SCHEMA {schema}")
        setup_conn.commit()

    try:
        with psycopg.connect(database_url, connect_timeout=5) as conn:
            conn.execute(f"SET search_path TO {schema}")
            conn.commit()
            with repository_from_url(database_url) as repo:
                repo.conn = conn
                repo.apply_schema()
                repo.upsert_user("user_1", "user_1@example.test")
                repo.upsert_organization("org_1", "Org 1")
                repo.upsert_membership("org_1", "user_1", "admin")
                repo.upsert_workspace("workspace_1", "org_1", "Workspace 1")

                tenant = repo.resolve_membership("user_1", "workspace_1")
                assert tenant.workspace_key == "org_1:workspace_1"
                assert repo.list_workspaces_for_user("user_1")[0]["id"] == "workspace_1"
    finally:
        with psycopg.connect(database_url, connect_timeout=5) as cleanup_conn:
            cleanup_conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            cleanup_conn.commit()
