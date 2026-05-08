from server.executors.local_profile import LocalProfileExecutor
from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext, TenantRole


def test_runtime_pool_reuses_runtime_for_same_workspace(tmp_path):
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path), idle_seconds=60)
    ctx = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    first = pool.get(ctx)
    second = pool.get(ctx)

    assert first is second
    assert first.runtime.tenant.workspace_key == "org_1:workspace_1"


def test_runtime_pool_never_reuses_across_workspaces(tmp_path):
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path), idle_seconds=60)

    first = pool.get(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))
    second = pool.get(TenantContext("org_1", "workspace_2", "user_1", TenantRole.ADMIN))

    assert first is not second
    assert first.runtime.workspace_root != second.runtime.workspace_root


def test_runtime_pool_reclaims_idle_runtime(tmp_path, monkeypatch):
    now = {"value": 100.0}
    monkeypatch.setattr("server.runtime_pool.monotonic", lambda: now["value"])
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path), idle_seconds=10)
    ctx = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    first = pool.get(ctx)
    now["value"] = 111.0
    reclaimed = pool.reclaim_idle()
    runtime_count = pool.runtime_count()
    second = pool.get(ctx)

    assert reclaimed == 1
    assert runtime_count == 0
    assert first is not second
