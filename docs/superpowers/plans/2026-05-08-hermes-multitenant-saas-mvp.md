# Hermes Multi-Tenant SaaS MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Phase 0 and Phase 1 of the multi-tenant Hermes SaaS: isolated workspace execution, browser chat APIs, workspace files, DeepParser tool integration, audit, and usage tracking.

**Architecture:** Add a new `server/` control plane that authenticates users, resolves tenant context, stores platform metadata in Postgres, and routes chat/file requests to isolated Hermes workspace runtimes. Keep Hermes execution profile-based for the MVP through `LocalProfileExecutor`, with an explicit executor interface so `ContainerExecutor` can replace it later. Add narrow core seams for workspace path resolution and tool policy instead of exposing the existing local dashboard as the multi-user app.

**Tech Stack:** Python 3, FastAPI, Pydantic v2, psycopg 3, Postgres SQL schema files, pytest, FastAPI TestClient, existing Hermes `AIAgent`, existing plugin registry, existing `scripts/run_tests.sh`.

---

## Scope

This plan implements only Phase 0 and Phase 1 from [the confirmed design spec](../specs/2026-05-08-hermes-multitenant-saas-design.md).

Deferred work:

- Container-grade execution isolation.
- Object storage migration.
- Full admin console.
- OAuth connector platform.
- Document RAG over DeepParser artifacts.
- General shell access.
- User-uploaded plugins and arbitrary MCP server installation.

## File Structure

Create these focused units:

- `server/__init__.py`: package marker.
- `server/tenant_context.py`: immutable tenant, user, workspace, and role context objects.
- `server/workspace_paths.py`: workspace path resolution and symlink escape protection.
- `server/executors/base.py`: executor protocol and runtime result types.
- `server/executors/local_profile.py`: local profile workspace bootstrap and environment injection.
- `server/runtime_pool.py`: workspace-keyed runtime reuse, concurrency gates, idle cleanup, interrupt/restart hooks.
- `server/tool_policy.py`: allow/deny policy for tools by organization, workspace, and role.
- `server/db.py`: Postgres connection helpers and repository composition.
- `server/schema.sql`: platform schema for organizations, users, memberships, workspaces, sessions, files, tool runs, DeepParser jobs, audit events, and usage events.
- `server/repositories.py`: small repository methods used by APIs and tools.
- `server/auth.py`: bearer-token authentication for MVP service tests and local deployments.
- `server/audit.py`: audit and usage event writers.
- `server/chat_api.py`: workspace chat API and event stream orchestration.
- `server/files_api.py`: workspace file upload/list/download APIs.
- `server/app.py`: FastAPI app factory that wires auth, repositories, executor pool, and routers.
- `server/static/index.html`: minimal SaaS browser UI for workspace chat and files.
- `plugins/deepparser/plugin.yaml`: plugin manifest.
- `plugins/deepparser/__init__.py`: plugin registration.
- `plugins/deepparser/tools.py`: dedicated `dp_cli` wrapper tools that accept `file_id`, not paths.
- `agent/tool_policy.py`: optional compatibility shim for policy-aware tool dispatch from Hermes core.
- `agent/workspace_paths.py`: optional compatibility shim for path resolver import points used by SaaS tools.

Add these tests:

- `tests/server/test_tenant_context.py`
- `tests/server/test_workspace_paths.py`
- `tests/server/test_local_profile_executor.py`
- `tests/server/test_tool_policy.py`
- `tests/server/test_runtime_pool.py`
- `tests/server/test_repositories.py`
- `tests/server/test_auth.py`
- `tests/server/test_chat_api.py`
- `tests/server/test_files_api.py`
- `tests/server/test_audit.py`
- `tests/server/test_static_ui.py`
- `tests/plugins/test_deepparser_plugin.py`

Modify these existing files only when the task explicitly requires it:

- `pyproject.toml`: add `psycopg[binary]` to the `web` extra if Postgres tests need a real driver.
- `model_tools.py`: add a narrow optional `tool_policy` dispatch hook only after the standalone `server/tool_policy.py` tests pass.
- `run_agent.py`: add tenant/runtime context injection only if the chat orchestrator cannot safely wrap `AIAgent` externally.

## Task 1: Tenant Context

**Files:**

- Create: `server/__init__.py`
- Create: `server/tenant_context.py`
- Test: `tests/server/test_tenant_context.py`

- [ ] **Step 1: Write the failing test**

Create `tests/server/test_tenant_context.py`:

```python
import pytest

from server.tenant_context import TenantContext, TenantRole, normalize_id


def test_normalize_id_accepts_safe_lowercase_ids():
    assert normalize_id("org_123", field="org_id") == "org_123"
    assert normalize_id("workspace-abc", field="workspace_id") == "workspace-abc"


@pytest.mark.parametrize("value", ["", "Org", "../org", "org/one", "org one"])
def test_normalize_id_rejects_unsafe_ids(value):
    with pytest.raises(ValueError, match="invalid org_id"):
        normalize_id(value, field="org_id")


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


def test_viewer_cannot_write_workspace():
    ctx = TenantContext(
        org_id="org_123",
        workspace_id="workspace-abc",
        user_id="user_9",
        role=TenantRole.VIEWER,
    )

    assert ctx.can_admin_workspace is False
    assert ctx.can_write_workspace is False
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_tenant_context.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server'`.

- [ ] **Step 3: Add the implementation**

Create `server/__init__.py` as an empty package marker.

Create `server/tenant_context.py`:

```python
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class TenantRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


def normalize_id(value: str, *, field: str) -> str:
    normalized = str(value or "").strip()
    if not _SAFE_ID_RE.fullmatch(normalized):
        raise ValueError(f"invalid {field}: {value!r}")
    return normalized


@dataclass(frozen=True, slots=True)
class TenantContext:
    org_id: str
    workspace_id: str
    user_id: str
    role: TenantRole

    def __post_init__(self) -> None:
        object.__setattr__(self, "org_id", normalize_id(self.org_id, field="org_id"))
        object.__setattr__(
            self,
            "workspace_id",
            normalize_id(self.workspace_id, field="workspace_id"),
        )
        object.__setattr__(self, "user_id", normalize_id(self.user_id, field="user_id"))
        object.__setattr__(self, "role", TenantRole(self.role))

    @property
    def workspace_key(self) -> str:
        return f"{self.org_id}:{self.workspace_id}"

    @property
    def can_admin_workspace(self) -> bool:
        return self.role in {TenantRole.OWNER, TenantRole.ADMIN}

    @property
    def can_write_workspace(self) -> bool:
        return self.role in {TenantRole.OWNER, TenantRole.ADMIN, TenantRole.MEMBER}
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
scripts/run_tests.sh tests/server/test_tenant_context.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/__init__.py server/tenant_context.py tests/server/test_tenant_context.py
git commit -m "feat(server): add tenant context"
```

## Task 2: Workspace Path Resolver

**Files:**

- Create: `server/workspace_paths.py`
- Create: `agent/workspace_paths.py`
- Test: `tests/server/test_workspace_paths.py`

- [ ] **Step 1: Write the failing test**

Create `tests/server/test_workspace_paths.py`:

```python
from pathlib import Path

import pytest

from server.workspace_paths import WorkspacePathResolver


def test_resolver_allows_relative_paths_under_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    assert resolver.resolve_for_read("uploads/a.txt") == root / "uploads" / "a.txt"
    assert resolver.resolve_for_write("generated/out.txt") == root / "generated" / "out.txt"


@pytest.mark.parametrize("value", ["../secret.txt", "/etc/passwd", "uploads/../../x"])
def test_resolver_rejects_path_escape(tmp_path, value):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    with pytest.raises(ValueError, match="outside workspace"):
        resolver.resolve_for_read(value)


def test_resolver_rejects_symlink_escape(tmp_path):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (root / "link").symlink_to(outside, target_is_directory=True)
    resolver = WorkspacePathResolver(root)

    with pytest.raises(ValueError, match="outside workspace"):
        resolver.resolve_for_read("link/secret.txt")


def test_resolver_creates_parent_for_write(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    path = resolver.resolve_for_write("generated/report.md")

    assert path.parent == root / "generated"
    assert path.parent.exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_workspace_paths.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.workspace_paths'`.

- [ ] **Step 3: Add the implementation**

Create `server/workspace_paths.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WorkspacePathResolver:
    root: Path

    def __post_init__(self) -> None:
        root = Path(self.root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        object.__setattr__(self, "root", root)

    def resolve_for_read(self, relative_path: str) -> Path:
        return self._resolve(relative_path, create_parent=False)

    def resolve_for_write(self, relative_path: str) -> Path:
        path = self._resolve(relative_path, create_parent=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _resolve(self, relative_path: str, *, create_parent: bool) -> Path:
        raw = Path(str(relative_path or ""))
        if raw.is_absolute():
            raise ValueError(f"path is outside workspace: {relative_path!r}")
        if any(part == ".." for part in raw.parts):
            raise ValueError(f"path is outside workspace: {relative_path!r}")
        candidate = self.root / raw
        if create_parent:
            candidate.parent.mkdir(parents=True, exist_ok=True)
        resolved = candidate.resolve(strict=not create_parent)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(f"path is outside workspace: {relative_path!r}") from exc
        return resolved
```

Create `agent/workspace_paths.py`:

```python
from server.workspace_paths import WorkspacePathResolver

__all__ = ["WorkspacePathResolver"]
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
scripts/run_tests.sh tests/server/test_workspace_paths.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/workspace_paths.py agent/workspace_paths.py tests/server/test_workspace_paths.py
git commit -m "feat(server): add workspace path resolver"
```

## Task 3: Local Profile Executor

**Files:**

- Create: `server/executors/__init__.py`
- Create: `server/executors/base.py`
- Create: `server/executors/local_profile.py`
- Test: `tests/server/test_local_profile_executor.py`

- [ ] **Step 1: Write the failing test**

Create `tests/server/test_local_profile_executor.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_local_profile_executor.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.executors'`.

- [ ] **Step 3: Add executor types**

Create `server/executors/__init__.py` as an empty package marker.

Create `server/executors/base.py`:

```python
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
```

- [ ] **Step 4: Add local profile bootstrap**

Create `server/executors/local_profile.py`:

```python
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from server.executors.base import WorkspaceRuntime
from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver

_HERMES_DIRS = ("memories", "skills", "logs", "cache", "home")
_WORKSPACE_DIRS = ("uploads", "generated", "deepparser", "temp")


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

        config_path = hermes_home / "config.yaml"
        if not config_path.exists():
            config_path.write_text("agent:\n  disabled_toolsets:\n    - terminal\n", encoding="utf-8")

        env = dict(os.environ)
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
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```bash
scripts/run_tests.sh tests/server/test_local_profile_executor.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/executors tests/server/test_local_profile_executor.py
git commit -m "feat(server): add local profile executor"
```

## Task 4: Tool Policy Gate

**Files:**

- Create: `server/tool_policy.py`
- Create: `agent/tool_policy.py`
- Test: `tests/server/test_tool_policy.py`
- Modify: `model_tools.py`
- Test: `tests/test_model_tools.py`

- [ ] **Step 1: Write standalone policy tests**

Create `tests/server/test_tool_policy.py`:

```python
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
```

- [ ] **Step 2: Run standalone policy tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_tool_policy.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.tool_policy'`.

- [ ] **Step 3: Add policy implementation**

Create `server/tool_policy.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from server.tenant_context import TenantContext


class ToolPolicyDecision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    allowed_tools: set[str] = field(default_factory=set)
    write_tools: set[str] = field(default_factory=set)

    def check(self, tool_name: str, tenant: TenantContext) -> ToolPolicyDecision:
        self.require_allowed(tool_name, tenant)
        return ToolPolicyDecision.ALLOW

    def require_allowed(self, tool_name: str, tenant: TenantContext) -> None:
        if tool_name not in self.allowed_tools:
            raise PermissionError(f"tool is not enabled for workspace: {tool_name}")
        if tool_name in self.write_tools and not tenant.can_write_workspace:
            raise PermissionError(f"role cannot use write tool: {tool_name}")
```

Create `agent/tool_policy.py`:

```python
from server.tool_policy import ToolPolicy, ToolPolicyDecision

__all__ = ["ToolPolicy", "ToolPolicyDecision"]
```

- [ ] **Step 4: Run standalone policy tests to verify they pass**

Run:

```bash
scripts/run_tests.sh tests/server/test_tool_policy.py -q
```

Expected: PASS.

- [ ] **Step 5: Add dispatcher integration test**

Append to `tests/test_model_tools.py`:

```python
def test_handle_function_call_respects_tool_policy(monkeypatch):
    import json
    import model_tools
    from server.tenant_context import TenantContext, TenantRole
    from server.tool_policy import ToolPolicy

    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER)
    policy = ToolPolicy(allowed_tools={"allowed_tool"})

    result = model_tools.handle_function_call(
        "blocked_tool",
        {},
        tenant_context=tenant,
        tool_policy=policy,
    )

    assert json.loads(result)["error"] == "tool is not enabled for workspace: blocked_tool"
```

- [ ] **Step 6: Run dispatcher integration test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/test_model_tools.py::test_handle_function_call_respects_tool_policy -q
```

Expected: FAIL with `TypeError` because `handle_function_call()` does not yet accept `tenant_context` and `tool_policy`.

- [ ] **Step 7: Add optional policy parameters to dispatch**

Modify `model_tools.py`:

```python
def handle_function_call(
    function_name: str,
    function_args: Dict[str, Any],
    task_id: Optional[str] = None,
    tool_call_id: Optional[str] = None,
    session_id: Optional[str] = None,
    user_task: Optional[str] = None,
    enabled_tools: Optional[List[str]] = None,
    skip_pre_tool_call_hook: bool = False,
    tenant_context: Optional[Any] = None,
    tool_policy: Optional[Any] = None,
) -> str:
```

Add this block after `_AGENT_LOOP_TOOLS` handling and before plugin hooks:

```python
        if tenant_context is not None and tool_policy is not None:
            try:
                tool_policy.require_allowed(function_name, tenant_context)
            except PermissionError as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)
```

- [ ] **Step 8: Run policy tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_tool_policy.py tests/test_model_tools.py::test_handle_function_call_respects_tool_policy -q
```

Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add server/tool_policy.py agent/tool_policy.py tests/server/test_tool_policy.py tests/test_model_tools.py model_tools.py
git commit -m "feat(server): add tool policy dispatch gate"
```

## Task 5: Platform Schema and Repositories

**Files:**

- Create: `server/schema.sql`
- Create: `server/db.py`
- Create: `server/repositories.py`
- Test: `tests/server/test_repositories.py`
- Modify: `pyproject.toml`

- [ ] **Step 1: Write repository tests**

Create `tests/server/test_repositories.py`:

```python
import sqlite3

from server.repositories import PlatformRepository


def test_repository_creates_org_workspace_and_membership():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()

    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")

    ctx = repo.resolve_membership("user_1", "workspace_1")

    assert ctx.org_id == "org_1"
    assert ctx.workspace_id == "workspace_1"
    assert ctx.user_id == "user_1"
    assert ctx.role == "admin"


def test_repository_session_index_is_scoped_to_workspace():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    repo.create_workspace("workspace_2", "org_1", "Other")

    repo.create_session_index(
        session_id="session_1",
        org_id="org_1",
        workspace_id="workspace_1",
        owner_user_id="user_1",
        hermes_session_id="hermes_1",
        title="First",
        visibility="private",
    )

    assert len(repo.list_sessions("org_1", "workspace_1", "user_1")) == 1
    assert repo.list_sessions("org_1", "workspace_2", "user_1") == []
```

- [ ] **Step 2: Run repository tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_repositories.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.repositories'`.

- [ ] **Step 3: Add schema**

Create `server/schema.sql`:

```sql
CREATE TABLE IF NOT EXISTS organizations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS memberships (
    org_id TEXT NOT NULL REFERENCES organizations(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'viewer')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (org_id, user_id)
);

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sessions_index (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    owner_user_id TEXT NOT NULL REFERENCES users(id),
    hermes_session_id TEXT NOT NULL,
    title TEXT NOT NULL,
    visibility TEXT NOT NULL CHECK (visibility IN ('private', 'workspace')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    owner_user_id TEXT NOT NULL REFERENCES users(id),
    relative_path TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tool_runs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    user_id TEXT NOT NULL REFERENCES users(id),
    session_id TEXT,
    tool_name TEXT NOT NULL,
    status TEXT NOT NULL,
    args_json TEXT NOT NULL,
    result_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS deepparser_jobs (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    workspace_id TEXT NOT NULL REFERENCES workspaces(id),
    input_file_id TEXT NOT NULL REFERENCES files(id),
    output_file_id TEXT REFERENCES files(id),
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    output_format TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS credentials_metadata (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL REFERENCES organizations(id),
    workspace_id TEXT REFERENCES workspaces(id),
    provider TEXT NOT NULL,
    secret_ref TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    workspace_id TEXT,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS usage_events (
    id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    workspace_id TEXT,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

- [ ] **Step 4: Add repository implementation**

Create `server/repositories.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from server.tenant_context import TenantContext, TenantRole


@dataclass(slots=True)
class PlatformRepository:
    conn: Any

    def apply_schema(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        self.conn.executescript(schema)
        self.conn.commit()

    def create_user(self, user_id: str, email: str) -> None:
        self.conn.execute(
            "INSERT INTO users (id, email) VALUES (?, ?)",
            (user_id, email),
        )
        self.conn.commit()

    def create_organization(self, org_id: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO organizations (id, name) VALUES (?, ?)",
            (org_id, name),
        )
        self.conn.commit()

    def add_membership(self, org_id: str, user_id: str, role: str) -> None:
        self.conn.execute(
            "INSERT INTO memberships (org_id, user_id, role) VALUES (?, ?, ?)",
            (org_id, user_id, role),
        )
        self.conn.commit()

    def create_workspace(self, workspace_id: str, org_id: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO workspaces (id, org_id, name) VALUES (?, ?, ?)",
            (workspace_id, org_id, name),
        )
        self.conn.commit()

    def resolve_membership(self, user_id: str, workspace_id: str) -> TenantContext:
        row = self.conn.execute(
            """
            SELECT w.org_id, w.id AS workspace_id, m.user_id, m.role
            FROM workspaces w
            JOIN memberships m ON m.org_id = w.org_id
            WHERE w.id = ? AND m.user_id = ?
            """,
            (workspace_id, user_id),
        ).fetchone()
        if row is None:
            raise PermissionError("user is not a member of workspace organization")
        return TenantContext(row[0], row[1], row[2], TenantRole(row[3]))

    def create_session_index(
        self,
        *,
        session_id: str,
        org_id: str,
        workspace_id: str,
        owner_user_id: str,
        hermes_session_id: str,
        title: str,
        visibility: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO sessions_index
                (id, org_id, workspace_id, owner_user_id, hermes_session_id, title, visibility)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (session_id, org_id, workspace_id, owner_user_id, hermes_session_id, title, visibility),
        )
        self.conn.commit()

    def list_sessions(self, org_id: str, workspace_id: str, user_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, hermes_session_id, title, visibility
            FROM sessions_index
            WHERE org_id = ? AND workspace_id = ?
              AND (visibility = 'workspace' OR owner_user_id = ?)
            ORDER BY updated_at DESC
            """,
            (org_id, workspace_id, user_id),
        ).fetchall()
        return [
            {
                "id": row[0],
                "hermes_session_id": row[1],
                "title": row[2],
                "visibility": row[3],
            }
            for row in rows
        ]
```

Create `server/db.py`:

```python
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from server.repositories import PlatformRepository


@contextmanager
def sqlite_repository(path: Path) -> Iterator[PlatformRepository]:
    conn = sqlite3.connect(str(path))
    try:
        yield PlatformRepository(conn)
    finally:
        conn.close()


def database_url() -> str:
    return os.environ.get("HERMES_SAAS_DATABASE_URL", "")
```

- [ ] **Step 5: Add Postgres driver dependency**

Modify `pyproject.toml` web extra:

```toml
web = ["fastapi>=0.104.0,<1", "uvicorn[standard]>=0.24.0,<1", "psycopg[binary]>=3.2,<4"]
```

- [ ] **Step 6: Run repository tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_repositories.py -q
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add server/schema.sql server/db.py server/repositories.py tests/server/test_repositories.py pyproject.toml
git commit -m "feat(server): add platform schema repositories"
```

## Task 6: Authentication and App Factory

**Files:**

- Create: `server/auth.py`
- Create: `server/app.py`
- Test: `tests/server/test_auth.py`

- [ ] **Step 1: Write auth tests**

Create `tests/server/test_auth.py`:

```python
import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_health_is_public():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_workspace_endpoint_requires_bearer_token():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/api/workspaces/workspace_1/sessions")

    assert response.status_code == 401


def test_workspace_endpoint_resolves_membership_from_token():
    client = TestClient(create_app(repository=_repo(), token_map={"token-user-1": "user_1"}))

    response = client.get(
        "/api/workspaces/workspace_1/sessions",
        headers={"Authorization": "Bearer token-user-1"},
    )

    assert response.status_code == 200
    assert response.json() == {"sessions": []}
```

- [ ] **Step 2: Run auth tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_auth.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.app'`.

- [ ] **Step 3: Add auth helpers**

Create `server/auth.py`:

```python
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException


@dataclass(frozen=True, slots=True)
class TokenAuthenticator:
    token_map: dict[str, str]

    def user_for_authorization(self, authorization: str | None) -> str:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="missing bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        user_id = self.token_map.get(token)
        if user_id is None:
            raise HTTPException(status_code=401, detail="invalid bearer token")
        return user_id


def authorization_header(authorization: str | None = Header(default=None)) -> str | None:
    return authorization
```

- [ ] **Step 4: Add app factory with session listing**

Create `server/app.py`:

```python
from __future__ import annotations

from fastapi import Depends, FastAPI

from server.auth import TokenAuthenticator, authorization_header
from server.repositories import PlatformRepository


def create_app(
    *,
    repository: PlatformRepository,
    token_map: dict[str, str] | None = None,
) -> FastAPI:
    app = FastAPI(title="Hermes SaaS")
    authenticator = TokenAuthenticator(token_map or {})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/workspaces/{workspace_id}/sessions")
    def list_sessions(
        workspace_id: str,
        authorization: str | None = Depends(authorization_header),
    ) -> dict[str, list[dict[str, str]]]:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        sessions = repository.list_sessions(tenant.org_id, tenant.workspace_id, tenant.user_id)
        return {"sessions": sessions}

    return app
```

- [ ] **Step 5: Run auth tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_auth.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/auth.py server/app.py tests/server/test_auth.py
git commit -m "feat(server): add SaaS app authentication"
```

## Task 7: Runtime Pool

**Files:**

- Create: `server/runtime_pool.py`
- Test: `tests/server/test_runtime_pool.py`

- [ ] **Step 1: Write runtime pool tests**

Create `tests/server/test_runtime_pool.py`:

```python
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
    second = pool.get(ctx)

    assert reclaimed == 1
    assert first is not second
```

- [ ] **Step 2: Run runtime pool tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_runtime_pool.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.runtime_pool'`.

- [ ] **Step 3: Add runtime pool implementation**

Create `server/runtime_pool.py`:

```python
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
```

- [ ] **Step 4: Run runtime pool tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_runtime_pool.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/runtime_pool.py tests/server/test_runtime_pool.py
git commit -m "feat(server): add workspace runtime pool"
```

## Task 8: Chat API Event Stream

**Files:**

- Create: `server/chat_api.py`
- Modify: `server/app.py`
- Test: `tests/server/test_chat_api.py`

- [ ] **Step 1: Write chat API tests**

Create `tests/server/test_chat_api.py`:

```python
import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


class FakeAgentRunner:
    def run(self, tenant, message, session_id):
        assert tenant.workspace_id == "workspace_1"
        yield {"event": "message.delta", "data": {"text": "hello"}}
        yield {"event": "message.complete", "data": {"text": "hello"}}


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_chat_endpoint_streams_events():
    client = TestClient(
        create_app(
            repository=_repo(),
            token_map={"token-user-1": "user_1"},
            agent_runner=FakeAgentRunner(),
        )
    )

    response = client.post(
        "/api/workspaces/workspace_1/chat",
        headers={"Authorization": "Bearer token-user-1"},
        json={"message": "hi", "session_id": "session_1"},
    )

    assert response.status_code == 200
    assert "event: message.delta" in response.text
    assert "event: message.complete" in response.text
```

- [ ] **Step 2: Run chat API test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_chat_api.py -q
```

Expected: FAIL because `create_app()` does not accept `agent_runner` and chat route does not exist.

- [ ] **Step 3: Add chat router**

Create `server/chat_api.py`:

```python
from __future__ import annotations

import json
from typing import Iterable, Protocol

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from server.auth import TokenAuthenticator, authorization_header
from server.repositories import PlatformRepository


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: str | None = None


class AgentRunner(Protocol):
    def run(self, tenant, message: str, session_id: str | None) -> Iterable[dict]:
        raise NotImplementedError


def _sse(events: Iterable[dict]):
    for item in events:
        yield f"event: {item['event']}\n"
        yield "data: "
        yield json.dumps(item["data"], ensure_ascii=False)
        yield "\n\n"


def chat_router(
    *,
    repository: PlatformRepository,
    authenticator: TokenAuthenticator,
    agent_runner: AgentRunner,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/workspaces/{workspace_id}/chat")
    def chat(
        workspace_id: str,
        request: ChatRequest,
        authorization: str | None = Depends(authorization_header),
    ) -> StreamingResponse:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        stream = _sse(agent_runner.run(tenant, request.message, request.session_id))
        return StreamingResponse(stream, media_type="text/event-stream")

    return router
```

- [ ] **Step 4: Wire chat router into app factory**

Modify `server/app.py` so `create_app()` accepts and wires `agent_runner`:

```python
from server.chat_api import chat_router


class EmptyAgentRunner:
    def run(self, tenant, message: str, session_id: str | None):
        yield {"event": "error", "data": {"message": "agent runner is not configured"}}
```

Update the signature:

```python
def create_app(
    *,
    repository: PlatformRepository,
    token_map: dict[str, str] | None = None,
    agent_runner=None,
) -> FastAPI:
```

After `authenticator = TokenAuthenticator(token_map or {})`, add:

```python
    app.include_router(
        chat_router(
            repository=repository,
            authenticator=authenticator,
            agent_runner=agent_runner or EmptyAgentRunner(),
        )
    )
```

- [ ] **Step 5: Run chat API tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_chat_api.py tests/server/test_auth.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/chat_api.py server/app.py tests/server/test_chat_api.py
git commit -m "feat(server): add workspace chat stream API"
```

## Task 9: Files API

**Files:**

- Create: `server/files_api.py`
- Modify: `server/app.py`
- Modify: `server/repositories.py`
- Test: `tests/server/test_files_api.py`

- [ ] **Step 1: Write files API tests**

Create `tests/server/test_files_api.py`:

```python
import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.executors.local_profile import LocalProfileExecutor
from server.repositories import PlatformRepository
from server.runtime_pool import AgentRuntimePool


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "member")
    repo.create_workspace("workspace_1", "org_1", "Default")
    return repo


def test_file_upload_list_and_download_are_workspace_scoped(tmp_path):
    repo = _repo()
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    client = TestClient(
        create_app(
            repository=repo,
            token_map={"token-user-1": "user_1"},
            runtime_pool=pool,
        )
    )
    headers = {"Authorization": "Bearer token-user-1"}

    upload = client.post(
        "/api/workspaces/workspace_1/files",
        headers=headers,
        files={"file": ("a.txt", b"hello", "text/plain")},
    )
    assert upload.status_code == 200
    file_id = upload.json()["file"]["id"]

    listing = client.get("/api/workspaces/workspace_1/files", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["files"][0]["id"] == file_id

    download = client.get(f"/api/workspaces/workspace_1/files/{file_id}", headers=headers)
    assert download.status_code == 200
    assert download.content == b"hello"
```

- [ ] **Step 2: Run files API test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_files_api.py -q
```

Expected: FAIL because the file routes and repository methods are missing.

- [ ] **Step 3: Add file repository methods**

Add to `server/repositories.py`:

```python
    def create_file(
        self,
        *,
        file_id: str,
        org_id: str,
        workspace_id: str,
        owner_user_id: str,
        relative_path: str,
        content_type: str,
        size_bytes: int,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO files
                (id, org_id, workspace_id, owner_user_id, relative_path, content_type, size_bytes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (file_id, org_id, workspace_id, owner_user_id, relative_path, content_type, size_bytes),
        )
        self.conn.commit()

    def list_files(self, org_id: str, workspace_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT id, relative_path, content_type, size_bytes
            FROM files
            WHERE org_id = ? AND workspace_id = ?
            ORDER BY created_at DESC
            """,
            (org_id, workspace_id),
        ).fetchall()
        return [
            {
                "id": row[0],
                "relative_path": row[1],
                "content_type": row[2],
                "size_bytes": row[3],
            }
            for row in rows
        ]

    def get_file(self, org_id: str, workspace_id: str, file_id: str) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT id, relative_path, content_type, size_bytes
            FROM files
            WHERE id = ? AND org_id = ? AND workspace_id = ?
            """,
            (file_id, org_id, workspace_id),
        ).fetchone()
        if row is None:
            raise FileNotFoundError(file_id)
        return {
            "id": row[0],
            "relative_path": row[1],
            "content_type": row[2],
            "size_bytes": row[3],
        }
```

- [ ] **Step 4: Add file router**

Create `server/files_api.py`:

```python
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse

from server.auth import TokenAuthenticator, authorization_header
from server.repositories import PlatformRepository
from server.runtime_pool import AgentRuntimePool


def files_router(
    *,
    repository: PlatformRepository,
    authenticator: TokenAuthenticator,
    runtime_pool: AgentRuntimePool,
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/workspaces/{workspace_id}/files")
    async def upload_file(
        workspace_id: str,
        file: UploadFile,
        authorization: str | None = Depends(authorization_header),
    ) -> dict:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        if not tenant.can_write_workspace:
            raise HTTPException(status_code=403, detail="role cannot upload files")
        runtime = runtime_pool.get(tenant).runtime
        file_id = f"file_{uuid.uuid4().hex}"
        relative_path = f"uploads/{file_id}_{file.filename}"
        destination = runtime.paths.resolve_for_write(relative_path)
        data = await file.read()
        destination.write_bytes(data)
        repository.create_file(
            file_id=file_id,
            org_id=tenant.org_id,
            workspace_id=tenant.workspace_id,
            owner_user_id=tenant.user_id,
            relative_path=relative_path,
            content_type=file.content_type or "application/octet-stream",
            size_bytes=len(data),
        )
        return {"file": repository.get_file(tenant.org_id, tenant.workspace_id, file_id)}

    @router.get("/api/workspaces/{workspace_id}/files")
    def list_files(
        workspace_id: str,
        authorization: str | None = Depends(authorization_header),
    ) -> dict:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        return {"files": repository.list_files(tenant.org_id, tenant.workspace_id)}

    @router.get("/api/workspaces/{workspace_id}/files/{file_id}")
    def download_file(
        workspace_id: str,
        file_id: str,
        authorization: str | None = Depends(authorization_header),
    ) -> FileResponse:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        runtime = runtime_pool.get(tenant).runtime
        record = repository.get_file(tenant.org_id, tenant.workspace_id, file_id)
        path = runtime.paths.resolve_for_read(record["relative_path"])
        return FileResponse(path, media_type=record["content_type"], filename=path.name)

    return router
```

- [ ] **Step 5: Wire file router into app factory**

Modify `server/app.py` signature:

```python
def create_app(
    *,
    repository: PlatformRepository,
    token_map: dict[str, str] | None = None,
    agent_runner=None,
    runtime_pool=None,
) -> FastAPI:
```

Import and wire:

```python
from server.files_api import files_router

    if runtime_pool is not None:
        app.include_router(
            files_router(
                repository=repository,
                authenticator=authenticator,
                runtime_pool=runtime_pool,
            )
        )
```

- [ ] **Step 6: Run files API tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_files_api.py tests/server/test_auth.py -q
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add server/files_api.py server/app.py server/repositories.py tests/server/test_files_api.py
git commit -m "feat(server): add workspace files API"
```

## Task 10: DeepParser Plugin

**Files:**

- Create: `plugins/deepparser/plugin.yaml`
- Create: `plugins/deepparser/__init__.py`
- Create: `plugins/deepparser/tools.py`
- Test: `tests/plugins/test_deepparser_plugin.py`

- [ ] **Step 1: Write DeepParser plugin tests**

Create `tests/plugins/test_deepparser_plugin.py`:

```python
import json
from pathlib import Path

from plugins.deepparser.tools import DeepParserToolContext, parse_document
from server.tenant_context import TenantContext, TenantRole
from server.workspace_paths import WorkspacePathResolver


class FakeRepository:
    def get_file(self, org_id, workspace_id, file_id):
        assert org_id == "org_1"
        assert workspace_id == "workspace_1"
        assert file_id == "file_1"
        return {
            "id": "file_1",
            "relative_path": "uploads/input.txt",
            "content_type": "text/plain",
            "size_bytes": 5,
        }

    def create_file(self, **kwargs):
        self.created_file = kwargs


def test_parse_document_uses_file_id_and_workspace_path(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")
    calls = []

    def fake_run(command, check, capture_output, text, env):
        calls.append(command)
        output = Path(command[-1])
        output.write_text('{"text":"hello"}', encoding="utf-8")
        return type("Result", (), {"stdout": "ok", "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    repo = FakeRepository()
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=repo,
        env={"DP_API_KEY": "secret"},
    )

    result = json.loads(parse_document(ctx, file_id="file_1", mode="layout", output_format="json"))

    assert result["success"] is True
    assert calls[0][0] == "dp_cli"
    assert calls[0][1:4] == ["parse", "--mode", "layout"]
    assert repo.created_file["workspace_id"] == "workspace_1"
    assert repo.created_file["relative_path"].startswith("deepparser/")
```

- [ ] **Step 2: Run DeepParser tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/plugins/test_deepparser_plugin.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'plugins.deepparser'`.

- [ ] **Step 3: Add plugin manifest**

Create `plugins/deepparser/plugin.yaml`:

```yaml
name: deepparser
version: "0.1.0"
description: DeepParser tools for workspace-scoped document parsing
kind: tool
```

- [ ] **Step 4: Add DeepParser tool implementation**

Create `plugins/deepparser/tools.py`:

```python
from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass

from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver


@dataclass(frozen=True, slots=True)
class DeepParserToolContext:
    tenant: TenantContext
    paths: WorkspacePathResolver
    repository: object
    env: dict[str, str]


def parse_document(
    ctx: DeepParserToolContext,
    *,
    file_id: str,
    mode: str,
    output_format: str,
) -> str:
    record = ctx.repository.get_file(ctx.tenant.org_id, ctx.tenant.workspace_id, file_id)
    input_path = ctx.paths.resolve_for_read(record["relative_path"])
    output_file_id = f"file_{uuid.uuid4().hex}"
    output_relative = f"deepparser/{output_file_id}.{output_format}"
    output_path = ctx.paths.resolve_for_write(output_relative)
    command = [
        "dp_cli",
        "parse",
        "--mode",
        mode,
        "--format",
        output_format,
        "--input",
        str(input_path),
        "--output",
        str(output_path),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True, env=ctx.env)
    ctx.repository.create_file(
        file_id=output_file_id,
        org_id=ctx.tenant.org_id,
        workspace_id=ctx.tenant.workspace_id,
        owner_user_id=ctx.tenant.user_id,
        relative_path=output_relative,
        content_type="application/json" if output_format == "json" else "text/plain",
        size_bytes=output_path.stat().st_size,
    )
    return json.dumps(
        {
            "success": True,
            "input_file_id": file_id,
            "output_file_id": output_file_id,
            "relative_path": output_relative,
        },
        ensure_ascii=False,
    )
```

- [ ] **Step 5: Add plugin registration**

Create `plugins/deepparser/__init__.py`:

```python
from __future__ import annotations

from plugins.deepparser.tools import parse_document


def register(ctx):
    ctx.register_tool(
        name="deepparser_parse_document",
        toolset="deepparser",
        schema={
            "name": "deepparser_parse_document",
            "description": "Parse a workspace file with DeepParser by file_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {"type": "string"},
                    "mode": {"type": "string", "default": "layout"},
                    "output_format": {"type": "string", "enum": ["json", "markdown"]},
                },
                "required": ["file_id", "output_format"],
            },
        },
        handler=lambda args, **kwargs: parse_document(
            kwargs["deepparser_context"],
            file_id=args["file_id"],
            mode=args.get("mode", "layout"),
            output_format=args["output_format"],
        ),
    )
```

- [ ] **Step 6: Run DeepParser tests**

Run:

```bash
scripts/run_tests.sh tests/plugins/test_deepparser_plugin.py -q
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add plugins/deepparser tests/plugins/test_deepparser_plugin.py
git commit -m "feat(plugin): add workspace-scoped DeepParser tool"
```

## Task 11: Audit and Usage Events

**Files:**

- Create: `server/audit.py`
- Modify: `server/repositories.py`
- Test: `tests/server/test_audit.py`

- [ ] **Step 1: Write audit tests**

Create `tests/server/test_audit.py`:

```python
import sqlite3

from server.audit import AuditLogger
from server.repositories import PlatformRepository
from server.tenant_context import TenantContext, TenantRole


def test_audit_logger_records_tool_event():
    conn = sqlite3.connect(":memory:")
    repo = PlatformRepository(conn)
    repo.apply_schema()
    logger = AuditLogger(repo)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    logger.tool_started(tenant, session_id="session_1", tool_name="deepparser_parse_document")

    rows = conn.execute("SELECT org_id, workspace_id, user_id, event_type FROM audit_events").fetchall()
    assert rows == [("org_1", "workspace_1", "user_1", "tool.started")]
```

- [ ] **Step 2: Run audit tests to verify they fail**

Run:

```bash
scripts/run_tests.sh tests/server/test_audit.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'server.audit'`.

- [ ] **Step 3: Add audit repository methods**

Add to `server/repositories.py`:

```python
    def record_audit_event(
        self,
        *,
        event_id: str,
        org_id: str,
        workspace_id: str | None,
        user_id: str,
        event_type: str,
        payload_json: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO audit_events
                (id, org_id, workspace_id, user_id, event_type, payload_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (event_id, org_id, workspace_id, user_id, event_type, payload_json),
        )
        self.conn.commit()
```

- [ ] **Step 4: Add audit logger**

Create `server/audit.py`:

```python
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from server.repositories import PlatformRepository
from server.tenant_context import TenantContext


@dataclass(frozen=True, slots=True)
class AuditLogger:
    repository: PlatformRepository

    def tool_started(self, tenant: TenantContext, *, session_id: str | None, tool_name: str) -> None:
        self.repository.record_audit_event(
            event_id=f"audit_{uuid.uuid4().hex}",
            org_id=tenant.org_id,
            workspace_id=tenant.workspace_id,
            user_id=tenant.user_id,
            event_type="tool.started",
            payload_json=json.dumps(
                {"session_id": session_id, "tool_name": tool_name},
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
```

- [ ] **Step 5: Run audit tests**

Run:

```bash
scripts/run_tests.sh tests/server/test_audit.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/audit.py server/repositories.py tests/server/test_audit.py
git commit -m "feat(server): add audit events"
```

## Task 12: MVP Integration Verification

**Files:**

- Create: `tests/server/test_mvp_integration.py`
- Modify: `server/files_api.py`

- [ ] **Step 1: Write end-to-end MVP isolation test**

Create `tests/server/test_mvp_integration.py`:

```python
import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.executors.local_profile import LocalProfileExecutor
from server.repositories import PlatformRepository
from server.runtime_pool import AgentRuntimePool


class EchoRunner:
    def run(self, tenant, message, session_id):
        yield {"event": "message.delta", "data": {"text": f"{tenant.workspace_id}:{message}"}}
        yield {"event": "message.complete", "data": {"text": f"{tenant.workspace_id}:{message}"}}


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    repo.create_user("user_1", "sean@example.com")
    repo.create_organization("org_1", "Acme")
    repo.add_membership("org_1", "user_1", "admin")
    repo.create_workspace("workspace_1", "org_1", "Default")
    repo.create_workspace("workspace_2", "org_1", "Other")
    return repo


def test_two_workspaces_keep_chat_and_files_separate(tmp_path):
    repo = _repo()
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    client = TestClient(
        create_app(
            repository=repo,
            token_map={"token-user-1": "user_1"},
            runtime_pool=pool,
            agent_runner=EchoRunner(),
        )
    )
    headers = {"Authorization": "Bearer token-user-1"}

    first_chat = client.post(
        "/api/workspaces/workspace_1/chat",
        headers=headers,
        json={"message": "hi"},
    )
    second_chat = client.post(
        "/api/workspaces/workspace_2/chat",
        headers=headers,
        json={"message": "hi"},
    )
    assert "workspace_1:hi" in first_chat.text
    assert "workspace_2:hi" in second_chat.text

    first_upload = client.post(
        "/api/workspaces/workspace_1/files",
        headers=headers,
        files={"file": ("a.txt", b"one", "text/plain")},
    )
    second_upload = client.post(
        "/api/workspaces/workspace_2/files",
        headers=headers,
        files={"file": ("a.txt", b"two", "text/plain")},
    )
    first_file_id = first_upload.json()["file"]["id"]
    second_file_id = second_upload.json()["file"]["id"]

    assert client.get(f"/api/workspaces/workspace_1/files/{first_file_id}", headers=headers).content == b"one"
    assert client.get(f"/api/workspaces/workspace_2/files/{second_file_id}", headers=headers).content == b"two"
    assert client.get(f"/api/workspaces/workspace_1/files/{second_file_id}", headers=headers).status_code == 404
```

- [ ] **Step 2: Run integration test to verify it fails on missing 404 mapping**

Run:

```bash
scripts/run_tests.sh tests/server/test_mvp_integration.py -q
```

Expected: FAIL if file lookup raises `FileNotFoundError` as a 500 instead of returning 404.

- [ ] **Step 3: Map missing file to 404**

Modify the `download_file()` handler in `server/files_api.py`:

```python
        try:
            record = repository.get_file(tenant.org_id, tenant.workspace_id, file_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="file not found") from exc
```

- [ ] **Step 4: Run integration and focused server tests**

Run:

```bash
scripts/run_tests.sh \
  tests/server/test_tenant_context.py \
  tests/server/test_workspace_paths.py \
  tests/server/test_local_profile_executor.py \
  tests/server/test_tool_policy.py \
  tests/server/test_runtime_pool.py \
  tests/server/test_repositories.py \
  tests/server/test_auth.py \
  tests/server/test_chat_api.py \
  tests/server/test_files_api.py \
  tests/server/test_audit.py \
  tests/server/test_mvp_integration.py \
  tests/server/test_static_ui.py \
  tests/plugins/test_deepparser_plugin.py \
  -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server tests/server tests/plugins/test_deepparser_plugin.py plugins/deepparser
git commit -m "test(server): verify multi-tenant MVP isolation"
```

## Task 13: Minimal SaaS Browser UI

**Files:**

- Create: `server/static/index.html`
- Modify: `server/app.py`
- Test: `tests/server/test_static_ui.py`

- [ ] **Step 1: Write static UI test**

Create `tests/server/test_static_ui.py`:

```python
import sqlite3

from fastapi.testclient import TestClient

from server.app import create_app
from server.repositories import PlatformRepository


def _repo():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    repo = PlatformRepository(conn)
    repo.apply_schema()
    return repo


def test_saas_ui_is_served_without_local_dashboard_controls():
    client = TestClient(create_app(repository=_repo()))

    response = client.get("/")

    assert response.status_code == 200
    assert "Hermes Workspace" in response.text
    assert "/api/workspaces/" in response.text
    assert "/api/config" not in response.text
    assert "/api/env" not in response.text
```

- [ ] **Step 2: Run static UI test to verify it fails**

Run:

```bash
scripts/run_tests.sh tests/server/test_static_ui.py -q
```

Expected: FAIL because `/` is not served by `server.app`.

- [ ] **Step 3: Add the minimal browser UI**

Create `server/static/index.html`:

```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Hermes Workspace</title>
    <style>
      body {
        margin: 0;
        font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        background: #f7f7f4;
        color: #181814;
      }
      main {
        display: grid;
        grid-template-columns: minmax(0, 1fr) 320px;
        gap: 24px;
        max-width: 1180px;
        margin: 0 auto;
        padding: 24px;
      }
      header {
        grid-column: 1 / -1;
        display: flex;
        align-items: center;
        justify-content: space-between;
        border-bottom: 1px solid #d8d8d2;
        padding-bottom: 16px;
      }
      textarea {
        width: 100%;
        min-height: 120px;
        box-sizing: border-box;
        resize: vertical;
      }
      button,
      input,
      textarea {
        border: 1px solid #b9b9b0;
        border-radius: 6px;
        padding: 8px 10px;
        font: inherit;
      }
      button {
        background: #1f4d3a;
        color: white;
        cursor: pointer;
      }
      pre {
        min-height: 300px;
        white-space: pre-wrap;
        background: white;
        border: 1px solid #d8d8d2;
        border-radius: 6px;
        padding: 12px;
      }
      .stack {
        display: grid;
        gap: 12px;
      }
      @media (max-width: 820px) {
        main {
          grid-template-columns: 1fr;
        }
      }
    </style>
  </head>
  <body>
    <main>
      <header>
        <h1>Hermes Workspace</h1>
        <input id="workspace" value="workspace_1" aria-label="Workspace ID" />
      </header>
      <section class="stack">
        <textarea id="message" aria-label="Message">请总结这个 workspace 里的文件。</textarea>
        <button id="send" type="button">Send</button>
        <pre id="transcript"></pre>
      </section>
      <aside class="stack">
        <label>
          Bearer token
          <input id="token" aria-label="Bearer token" />
        </label>
        <input id="file" type="file" aria-label="Upload file" />
        <button id="upload" type="button">Upload</button>
        <pre id="files"></pre>
      </aside>
    </main>
    <script>
      const token = document.getElementById("token");
      const workspace = document.getElementById("workspace");
      const transcript = document.getElementById("transcript");
      const files = document.getElementById("files");

      function headers() {
        return { Authorization: `Bearer ${token.value}` };
      }

      document.getElementById("send").addEventListener("click", async () => {
        transcript.textContent = "";
        const response = await fetch(`/api/workspaces/${workspace.value}/chat`, {
          method: "POST",
          headers: Object.assign(headers(), { "Content-Type": "application/json" }),
          body: JSON.stringify({ message: document.getElementById("message").value }),
        });
        transcript.textContent = await response.text();
      });

      document.getElementById("upload").addEventListener("click", async () => {
        const input = document.getElementById("file");
        const form = new FormData();
        form.append("file", input.files[0]);
        await fetch(`/api/workspaces/${workspace.value}/files`, {
          method: "POST",
          headers: headers(),
          body: form,
        });
        const response = await fetch(`/api/workspaces/${workspace.value}/files`, { headers: headers() });
        files.textContent = JSON.stringify(await response.json(), null, 2);
      });
    </script>
  </body>
</html>
```

- [ ] **Step 4: Serve the static UI from the SaaS app**

Modify `server/app.py`:

```python
from pathlib import Path

from fastapi.responses import FileResponse

STATIC_DIR = Path(__file__).with_name("static")
```

Inside `create_app()` before `return app`, add:

```python
    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")
```

- [ ] **Step 5: Run static UI test**

Run:

```bash
scripts/run_tests.sh tests/server/test_static_ui.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/static/index.html server/app.py tests/server/test_static_ui.py
git commit -m "feat(server): add minimal SaaS browser UI"
```

## Final Verification

- [ ] **Step 1: Run focused Python tests**

Run:

```bash
scripts/run_tests.sh \
  tests/server \
  tests/plugins/test_deepparser_plugin.py \
  tests/test_model_tools.py::test_handle_function_call_respects_tool_policy \
  -q
```

Expected: PASS.

- [ ] **Step 2: Run dashboard frontend checks only if `web/` changes**

The SaaS MVP UI in this plan is served from `server/static/index.html` and does not require changing the existing local dashboard in `web/`. If a later task changes `web/`, run:

```bash
cd web
npm run type-check
npm run lint
```

Expected: both commands exit 0.

- [ ] **Step 3: Confirm unrelated files are not staged**

Run:

```bash
git status --short
```

Expected: only intentional files from the current task are listed. The pre-existing `uv.lock` modification should remain unstaged unless the implementer intentionally changes dependencies and updates the lockfile.

## Self-Review

Spec coverage:

- Tenant/workspace/user model is covered by Tasks 1, 5, and 6.
- Workspace filesystem isolation is covered by Tasks 2, 3, 9, and 12.
- Local profile execution is covered by Tasks 3 and 7.
- Tool policy is covered by Task 4.
- Platform schema and session index are covered by Task 5 and Task 6.
- Chat API and streaming are covered by Task 8.
- Files API is covered by Task 9.
- DeepParser as a plugin tool is covered by Task 10.
- Audit events are covered by Task 11.
- Phase 0 and Phase 1 validation criteria are covered by Task 12 and Final Verification.
- The browser UI requirement is covered by Task 13.

Known implementation judgment calls:

- `PlatformRepository` tests use SQLite so the repository logic stays fast and deterministic. Production wiring still targets Postgres through the same SQL schema and a later connection helper.
- The plan keeps the existing dashboard untouched. The MVP browser page is served by the new SaaS app and intentionally excludes local dashboard config and env controls.
- `run_agent.py` is not changed in this plan unless a later implementation discovers that external wrapping cannot pass runtime context safely.
