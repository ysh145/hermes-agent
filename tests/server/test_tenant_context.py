import pytest

from server.tenant_context import TenantContext, TenantRole, normalize_id


def test_normalize_id_accepts_safe_lowercase_ids():
    assert normalize_id("org_123", field="org_id") == "org_123"
    assert normalize_id("workspace-abc", field="workspace_id") == "workspace-abc"


@pytest.mark.parametrize("value", ["", "Org", "../org", "org/one", "org one"])
def test_normalize_id_rejects_unsafe_ids(value):
    with pytest.raises(ValueError, match="invalid org_id"):
        normalize_id(value, field="org_id")


@pytest.mark.parametrize("value", [123, None, object()])
def test_normalize_id_rejects_non_string_values(value):
    with pytest.raises(ValueError, match="invalid org_id"):
        normalize_id(value, field="org_id")


@pytest.mark.parametrize("value", ["_org", "-org"])
def test_normalize_id_rejects_boundary_leading_separators(value):
    with pytest.raises(ValueError, match="invalid org_id"):
        normalize_id(value, field="org_id")


def test_normalize_id_rejects_ids_over_64_chars():
    with pytest.raises(ValueError, match="invalid org_id"):
        normalize_id("a" * 65, field="org_id")


def test_tenant_context_exposes_workspace_key_and_role_checks():
    ctx = TenantContext(
        org_id="org_123",
        workspace_id="workspace-abc",
        user_id="user_9",
        role=TenantRole.ADMIN,
    )

    assert ctx.workspace_key == "org_123:workspace-abc"
    assert ctx.can_admin_workspace is True
    assert ctx.can_write_workspace is True


def test_tenant_context_coerces_role_from_raw_string():
    ctx = TenantContext(
        org_id="org_123",
        workspace_id="workspace-abc",
        user_id="user_9",
        role="admin",
    )

    assert ctx.role is TenantRole.ADMIN
    assert ctx.can_admin_workspace is True


def test_viewer_cannot_write_workspace():
    ctx = TenantContext(
        org_id="org_123",
        workspace_id="workspace-abc",
        user_id="user_9",
        role=TenantRole.VIEWER,
    )

    assert ctx.can_admin_workspace is False
    assert ctx.can_write_workspace is False
