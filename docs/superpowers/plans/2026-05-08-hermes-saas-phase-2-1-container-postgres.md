# Hermes SaaS Phase 2.1 Container and Postgres Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the SaaS MVP from local profile isolation toward server deployment by adding a container executor seam and a Postgres repository seam without breaking the working SQLite/local runner path.

**Architecture:** Keep `LocalProfileExecutor` as the default runtime and add `ContainerExecutor` as an opt-in executor with deterministic workspace layout, Docker command construction, and explicit resource/network limits. Add a Postgres repository adapter behind the existing repository interface, while preserving SQLite tests for fast local validation.

**Tech Stack:** Python 3, FastAPI, pytest, Docker CLI command construction, SQLite compatibility tests, optional psycopg 3 for Postgres.

---

## File Structure

- `server/executors/container.py`: new opt-in container executor and Docker command builder.
- `tests/server/test_container_executor.py`: verifies isolated directory bootstrap and Docker flags.
- `server/__main__.py`: adds `--executor local|container` and container options.
- `server/db.py`: adds a repository factory that chooses SQLite or Postgres from URL.
- `server/repositories_postgres.py`: Postgres implementation of the repository contract.
- `tests/server/test_db_factory.py`: verifies repository selection.
- `tests/server/test_postgres_repository_sql.py`: validates generated SQL shape without requiring a live Postgres server.

## Task 1: Container Executor Skeleton

**Files:**
- Create: `server/executors/container.py`
- Test: `tests/server/test_container_executor.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/server/test_container_executor.py`:

```python
from server.executors.container import ContainerExecutor
from server.tenant_context import TenantContext, TenantRole


def test_container_executor_bootstrap_creates_workspace_runtime(tmp_path):
    executor = ContainerExecutor(tmp_path, image="hermes-agent:test")
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    runtime = executor.bootstrap(tenant)

    assert runtime.tenant == tenant
    assert runtime.hermes_home.is_dir()
    assert runtime.workspace_root.is_dir()
    assert runtime.env["HERMES_EXECUTOR"] == "container"
    assert runtime.env["HERMES_CONTAINER_IMAGE"] == "hermes-agent:test"
    assert runtime.env["TERMINAL_CWD"] == str(runtime.workspace_root)


def test_container_executor_docker_args_are_workspace_scoped(tmp_path):
    executor = ContainerExecutor(
        tmp_path,
        image="hermes-agent:test",
        network="none",
        memory_mb=1024,
        cpus=1.5,
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)
    runtime = executor.bootstrap(tenant)

    args = executor.docker_run_args(runtime, ["python", "-m", "server.agent_worker"])

    assert args[:3] == ["docker", "run", "--rm"]
    assert "--network=none" in args
    assert "--memory=1024m" in args
    assert "--cpus=1.5" in args
    assert str(runtime.workspace_root) in args
    assert str(runtime.hermes_home) in args
    assert "/workspace" in args
    assert "/hermes_home" in args
    assert args[-3:] == ["python", "-m", "server.agent_worker"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_container_executor.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.executors.container'`.

- [ ] **Step 3: Implement the minimal executor**

Create `server/executors/container.py`:

```python
from __future__ import annotations

import os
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run:

```bash
scripts/run_tests.sh tests/server/test_container_executor.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/executors/container.py tests/server/test_container_executor.py
git commit -m "feat(server): add container executor skeleton"
```

## Task 2: Server Entrypoint Executor Selection

**Files:**
- Modify: `server/__main__.py`
- Test: `tests/server/test_main.py`

- [ ] **Step 1: Write failing tests**

Add to `tests/server/test_main.py`:

```python
def test_parse_args_accepts_container_executor_options():
    args = parse_args(
        [
            "--executor",
            "container",
            "--container-image",
            "hermes-agent:test",
            "--container-network",
            "none",
            "--container-memory-mb",
            "1024",
            "--container-cpus",
            "1.5",
        ]
    )

    assert args.executor == "container"
    assert args.container_image == "hermes-agent:test"
    assert args.container_network == "none"
    assert args.container_memory_mb == 1024
    assert args.container_cpus == 1.5
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_main.py::test_parse_args_accepts_container_executor_options -q
```

Expected: FAIL because the parser does not know `--executor`.

- [ ] **Step 3: Implement parser and executor wiring**

Update `server/__main__.py` so `build_app()` accepts executor settings and chooses:

```python
if executor == "container":
    from server.executors.container import ContainerExecutor

    pool = AgentRuntimePool(
        ContainerExecutor(
            tenant_base_dir,
            image=container_image,
            network=container_network,
            memory_mb=container_memory_mb,
            cpus=container_cpus,
        )
    )
else:
    pool = AgentRuntimePool(LocalProfileExecutor(tenant_base_dir))
```

Add parser args:

```python
parser.add_argument("--executor", choices=("local", "container"), default="local")
parser.add_argument("--container-image", default="hermes-agent:latest")
parser.add_argument("--container-network", default="none")
parser.add_argument("--container-memory-mb", type=int, default=2048)
parser.add_argument("--container-cpus", type=float, default=1.0)
```

- [ ] **Step 4: Run tests to verify they pass**

Run:

```bash
scripts/run_tests.sh tests/server/test_main.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/__main__.py tests/server/test_main.py
git commit -m "feat(server): select local or container executor"
```

## Task 3: Postgres Repository Factory

**Files:**
- Modify: `server/db.py`
- Create: `tests/server/test_db_factory.py`

- [ ] **Step 1: Write failing tests**

Create `tests/server/test_db_factory.py`:

```python
from server.db import repository_from_url
from server.repositories import PlatformRepository


def test_repository_from_url_uses_sqlite_for_paths(tmp_path):
    cm = repository_from_url(str(tmp_path / "state.sqlite3"))
    with cm as repo:
        assert isinstance(repo, PlatformRepository)


def test_repository_from_url_rejects_postgres_until_driver_adapter_exists():
    cm = repository_from_url("postgresql://user:pass@localhost/hermes")

    try:
        cm.__enter__()
    except RuntimeError as exc:
        assert "Postgres repository adapter is not implemented" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_db_factory.py -q
```

Expected: FAIL because `repository_from_url` does not exist.

- [ ] **Step 3: Implement factory**

Add to `server/db.py`:

```python
from urllib.parse import urlparse


def repository_from_url(url: str):
    parsed = urlparse(url)
    if parsed.scheme in ("postgres", "postgresql"):
        raise RuntimeError("Postgres repository adapter is not implemented")
    if parsed.scheme == "sqlite":
        return sqlite_repository(Path(parsed.path))
    return sqlite_repository(Path(url))
```

- [ ] **Step 4: Run tests to verify they pass**

Run:

```bash
scripts/run_tests.sh tests/server/test_db_factory.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/db.py tests/server/test_db_factory.py
git commit -m "feat(server): add repository URL factory"
```

## Gaps After This Plan

- This plan does not run agent calls inside Docker yet. It creates the explicit executor seam and Docker invocation contract first.
- This plan does not require a live Postgres server. Live Postgres integration should be a separate Phase 2.2 task once the adapter boundary is committed.
