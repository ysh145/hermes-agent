import pytest

from server.tenant_context import TenantContext, TenantRole
from server.tool_policy import ToolPolicy, ToolPolicyDecision


def _ctx(role=TenantRole.MEMBER):
    return TenantContext("org_1", "workspace_1", "user_1", role)


def test_policy_allows_configured_safe_tool():
    policy = ToolPolicy(allowed_tools={"deepparser_parse_document"})

    decision = policy.check("deepparser_parse_document", _ctx())

    assert decision == ToolPolicyDecision.ALLOW


def test_policy_denies_unlisted_tool():
    policy = ToolPolicy(allowed_tools={"deepparser_parse_document"})

    with pytest.raises(PermissionError, match="tool is not enabled"):
        policy.require_allowed("execute_code", _ctx())


def test_policy_denies_write_tool_for_viewer():
    policy = ToolPolicy(allowed_tools={"upload_workspace_file"}, write_tools={"upload_workspace_file"})

    with pytest.raises(PermissionError, match="role cannot use write tool"):
        policy.require_allowed("upload_workspace_file", _ctx(TenantRole.VIEWER))
