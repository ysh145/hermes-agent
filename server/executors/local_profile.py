from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from server.executors.base import WorkspaceRuntime
from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver

_HERMES_DIRS = ("memories", "skills", "logs", "cache", "home")
_WORKSPACE_DIRS = ("uploads", "generated", "deepparser", "temp")
_DEFAULT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"


@dataclass(frozen=True, slots=True)
class LocalProfileExecutor:
    base_dir: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_dir", Path(self.base_dir).expanduser().resolve())

    def bootstrap(self, tenant: TenantContext) -> WorkspaceRuntime:
        root = self.base_dir / tenant.org_id / "workspaces" / tenant.workspace_id
        hermes_home = root / "hermes_home"
        workspace_root = root / "workspace"

        for name in _HERMES_DIRS:
            (hermes_home / name).mkdir(parents=True, exist_ok=True)
        for name in _WORKSPACE_DIRS:
            (workspace_root / name).mkdir(parents=True, exist_ok=True)
        hermes_home.chmod(0o700)
        (hermes_home / "home").chmod(0o700)
        workspace_root.chmod(0o700)
        for name in _WORKSPACE_DIRS:
            (workspace_root / name).chmod(0o700)

        config_path = hermes_home / "config.yaml"
        if not config_path.exists():
            config_path.write_text("agent:\n  disabled_toolsets:\n    - terminal\n", encoding="utf-8")
        config_path.chmod(0o600)

        env = {"PATH": os.environ.get("PATH", _DEFAULT_PATH)}
        for key in ("LANG", "LC_ALL"):
            if key in os.environ:
                env[key] = os.environ[key]
        env.update(
            {
                "HERMES_HOME": str(hermes_home),
                "TERMINAL_CWD": str(workspace_root),
                "HOME": str(hermes_home / "home"),
            }
        )

        return WorkspaceRuntime(
            tenant=tenant,
            hermes_home=hermes_home,
            workspace_root=workspace_root,
            env=env,
            paths=WorkspacePathResolver(workspace_root),
        )
