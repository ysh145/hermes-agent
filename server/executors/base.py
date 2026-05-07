from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver


@dataclass(frozen=True, slots=True)
class WorkspaceRuntime:
    tenant: TenantContext
    hermes_home: Path
    workspace_root: Path
    env: dict[str, str]
    paths: WorkspacePathResolver


class Executor(Protocol):
    def bootstrap(self, tenant: TenantContext) -> WorkspaceRuntime:
        raise NotImplementedError
