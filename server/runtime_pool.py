from __future__ import annotations

from dataclasses import dataclass
from threading import BoundedSemaphore, Lock
from time import monotonic

from server.executors.base import Executor, WorkspaceRuntime
from server.tenant_context import TenantContext


@dataclass(slots=True)
class PooledRuntime:
    runtime: WorkspaceRuntime
    last_used: float
    semaphore: BoundedSemaphore

    def touch(self) -> None:
        self.last_used = monotonic()


class AgentRuntimePool:
    def __init__(
        self,
        executor: Executor,
        *,
        idle_seconds: float = 900.0,
        per_workspace_concurrency: int = 1,
    ) -> None:
        self.executor = executor
        self.idle_seconds = idle_seconds
        self.per_workspace_concurrency = per_workspace_concurrency
        self._lock = Lock()
        self._runtimes: dict[str, PooledRuntime] = {}

    def get(self, tenant: TenantContext) -> PooledRuntime:
        key = tenant.workspace_key
        with self._lock:
            pooled = self._runtimes.get(key)
            if pooled is None:
                pooled = PooledRuntime(
                    runtime=self.executor.bootstrap(tenant),
                    last_used=monotonic(),
                    semaphore=BoundedSemaphore(self.per_workspace_concurrency),
                )
                self._runtimes[key] = pooled
            pooled.touch()
            return pooled

    def reclaim_idle(self) -> int:
        cutoff = monotonic() - self.idle_seconds
        with self._lock:
            keys = [key for key, pooled in self._runtimes.items() if pooled.last_used < cutoff]
            for key in keys:
                self._runtimes.pop(key, None)
            return len(keys)

    def runtime_count(self) -> int:
        with self._lock:
            return len(self._runtimes)
