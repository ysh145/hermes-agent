from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from server.repositories import PlatformRepository
from server.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class AuditLogger:
    repository: PlatformRepository

    def tool_started(self, tenant: TenantContext, *, session_id: str | None, tool_name: str) -> None:
        self.repository.record_audit_event(
            event_id=f"audit_{uuid.uuid4().hex}",
            org_id=tenant.org_id,
            workspace_id=tenant.workspace_id,
            user_id=tenant.user_id,
            event_type="tool.started",
            payload_json=json.dumps(
                {"session_id": session_id, "tool_name": tool_name},
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
