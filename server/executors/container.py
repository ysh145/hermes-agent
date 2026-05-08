from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shlex import quote
from typing import Sequence

from server.executors.base import WorkspaceRuntime
from server.executors.local_profile import LocalProfileExecutor
from server.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class ContainerExecutor:
    base_dir: Path
    image: str
    network: str = "none"
    memory_mb: int = 2048
    cpus: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_dir", Path(self.base_dir).expanduser().resolve())
        if not self.image:
            raise ValueError("container image is required")

    def bootstrap(self, tenant: TenantContext) -> WorkspaceRuntime:
        runtime = LocalProfileExecutor(self.base_dir).bootstrap(tenant)
        env = dict(runtime.env)
        env.update(
            {
                "HERMES_EXECUTOR": "container",
                "HERMES_CONTAINER_IMAGE": self.image,
                "HERMES_CONTAINER_NAME": f"hermes-{tenant.org_id}-{tenant.workspace_id}",
            }
        )
        return WorkspaceRuntime(
            tenant=runtime.tenant,
            hermes_home=runtime.hermes_home,
            workspace_root=runtime.workspace_root,
            env=env,
            paths=runtime.paths,
        )

    def docker_run_args(self, runtime: WorkspaceRuntime, command: Sequence[str]) -> list[str]:
        return [
            "docker",
            "run",
            "--rm",
            f"--name={runtime.env['HERMES_CONTAINER_NAME']}",
            f"--network={self.network}",
            f"--memory={self.memory_mb}m",
            f"--cpus={self.cpus}",
            "-e",
            "HERMES_HOME=/hermes_home",
            "-e",
            "TERMINAL_CWD=/workspace",
            "-e",
            "HOME=/hermes_home/home",
            "-v",
            f"{runtime.hermes_home}:/hermes_home",
            "-v",
            f"{runtime.workspace_root}:/workspace",
            "-w",
            "/workspace",
            self.image,
            *command,
        ]

    def docker_run_command(self, runtime: WorkspaceRuntime, command: Sequence[str]) -> str:
        return " ".join(quote(part) for part in self.docker_run_args(runtime, command))
