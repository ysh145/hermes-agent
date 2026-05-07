import os
import stat

import pytest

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


def test_executor_uses_minimal_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/custom/bin")
    monkeypatch.setenv("LANG", "C.UTF-8")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.setenv("SECRET_TOKEN", "do-not-leak")
    executor = LocalProfileExecutor(base_dir=tmp_path)

    runtime = executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))

    assert runtime.env["PATH"] == "/custom/bin"
    assert runtime.env["LANG"] == "C.UTF-8"
    assert runtime.env["LC_ALL"] == "C.UTF-8"
    assert "SECRET_TOKEN" not in runtime.env


def test_executor_sets_safe_default_path(tmp_path, monkeypatch):
    monkeypatch.delenv("PATH", raising=False)
    executor = LocalProfileExecutor(base_dir=tmp_path)

    runtime = executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))

    assert runtime.env["PATH"] == "/usr/bin:/bin:/usr/sbin:/sbin"


def test_executor_writes_terminal_disabling_config(tmp_path):
    executor = LocalProfileExecutor(base_dir=tmp_path)

    runtime = executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))

    assert (runtime.hermes_home / "config.yaml").read_text(encoding="utf-8") == (
        "agent:\n  disabled_toolsets:\n    - terminal\n"
    )


def test_executor_preserves_existing_config(tmp_path):
    config_path = tmp_path / "org_1" / "workspaces" / "workspace_1" / "hermes_home" / "config.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("agent:\n  disabled_toolsets: []\n", encoding="utf-8")
    executor = LocalProfileExecutor(base_dir=tmp_path)

    executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))

    assert config_path.read_text(encoding="utf-8") == "agent:\n  disabled_toolsets: []\n"


def test_executor_sets_owner_only_profile_permissions(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX file mode assertions are not reliable on this platform")
    executor = LocalProfileExecutor(base_dir=tmp_path)

    runtime = executor.bootstrap(TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN))

    assert stat.S_IMODE(runtime.hermes_home.stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.hermes_home / "home").stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.hermes_home / "config.yaml").stat().st_mode) == 0o600
    assert stat.S_IMODE(runtime.workspace_root.stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.workspace_root / "uploads").stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.workspace_root / "generated").stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.workspace_root / "deepparser").stat().st_mode) == 0o700
    assert stat.S_IMODE((runtime.workspace_root / "temp").stat().st_mode) == 0o700
