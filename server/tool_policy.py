from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from server.tenant_context import TenantContext


class ToolPolicyDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    allowed_tools: set[str] = field(default_factory=set)
    write_tools: set[str] = field(default_factory=set)

    def check(self, tool_name: str, tenant: TenantContext) -> ToolPolicyDecision:
        self.require_allowed(tool_name, tenant)
        return ToolPolicyDecision.ALLOW

    def require_allowed(self, tool_name: str, tenant: TenantContext) -> None:
        if tool_name not in self.allowed_tools:
            raise PermissionError(f"tool is not enabled for workspace: {tool_name}")
        if tool_name in self.write_tools and not tenant.can_write_workspace:
            raise PermissionError(f"role cannot use write tool: {tool_name}")
