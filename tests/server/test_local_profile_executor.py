from pathlib import Path

from server.executors.local_profile import LocalProfileExecutor
from server.tenant_context import TenantContext, TenantRole


def test_executor_bootstrap_creates_isolated_workspace_layout(tmp_path):
    ctx = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)
    executor = LocalProfileExecutor(base_dir=tmp_path)

    runtime = executor.bootstrap(ctx)

    assert runtime.hermes_home == tmp_path / "org_1" / "workspaces" / "workspace_1" / "hermes_home"
    assert runtime.workspace_root == tmp_path / "org_1" / "workspaces" / "workspace_1" / "workspace"
    assert (runtime.hermes_home / "config.yaml").exists()
    assert (runtime.hermes_home / "state.db").parent.exists()
    assert (runtime.hermes_home / "home").is_dir()
    assert (runtime.workspace_root / "uploads").is_dir()
    assert runtime.env["HERMES_HOME"] == str(runtime.hermes_home)
    assert runtime.env["TERMINAL_CWD"] == str(runtime.workspace_root)
    assert runtime.env["HOME"] == str(runtime.hermes_home / "home")


def test_executor_keeps_workspaces_separate(tmp_path):
    executor = LocalProfileExecutor(base_dir=tmp_path)
    first = executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))
    second = executor.bootstrap(TenantContext("org_1", "workspace_2", "user_1", TenantRole.ADMIN))

    assert first.hermes_home != second.hermes_home
    assert first.workspace_root != second.workspace_root
    assert first.env["HERMES_HOME"] != second.env["HERMES_HOME"]
    assert first.env["TERMINAL_CWD"] != second.env["TERMINAL_CWD"]
    assert first.env["HOME"] != second.env["HOME"]
