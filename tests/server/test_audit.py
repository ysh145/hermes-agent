import sqlite3

from server.audit import AuditLogger
from server.repositories import PlatformRepository
from server.tenant_context import TenantContext, TenantRole


def test_audit_logger_records_tool_event():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()
    logger = AuditLogger(repo)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    logger.tool_started(tenant, session_id="session_1", tool_name="deepparser_parse_document")

    rows = conn.execute("SELECT org_id, workspace_id, user_id, event_type FROM audit_events").fetchall()
    assert rows == [("org_1", "workspace_1", "user_1", "tool.started")]
