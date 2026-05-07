# Hermes Multi-Tenant SaaS Design

Date: 2026-05-08

## Goal

Convert Hermes Agent into a browser-accessible, true multi-tenant SaaS platform
where multiple organizations can use chat, DeepParser, and office tools without
data, credentials, files, memory, sessions, or tool outputs crossing tenant
boundaries.

The first implementation scope is Phase 0 and Phase 1:

- Phase 0: prove isolated server-side execution per workspace.
- Phase 1: ship an MVP web chat product for multiple organizations.

Container-grade isolation, advanced office workflows, and large-scale SaaS
operations are planned follow-on phases, not MVP requirements.

## Non-Goals

- Do not expose the existing local dashboard as the multi-user public web app.
- Do not let browser clients call Hermes local dashboard APIs directly.
- Do not redesign all Hermes state into a native shared multi-tenant schema in
  the first version.
- Do not allow arbitrary user-installed plugins, arbitrary shell execution, or
  unrestricted local path access in the MVP.
- Do not hardcode DeepParser-specific behavior into Hermes core.

## Current Project Fit

Hermes already has useful foundations:

- Profile-aware `HERMES_HOME` paths.
- `SessionDB` backed by SQLite.
- Gateway and OpenAI-compatible API server surfaces.
- Existing dashboard infrastructure.
- Plugin and toolset architecture.
- `terminal.cwd` and subprocess home isolation concepts.

These are enough to build an isolated server-side execution layer quickly, but
they are not sufficient by themselves for SaaS tenant isolation. The SaaS layer
must add authentication, organization boundaries, authorization, audit, usage,
tool policy, credential handling, and execution routing.

## Architecture

The platform has two layers.

### SaaS Control Plane

The control plane is a new browser-facing service. It owns:

- Authentication and organization membership.
- Users, organizations, roles, and workspaces.
- Chat API and response streaming.
- Session indexes and visibility.
- File upload, download, and metadata.
- Tool policy and workspace tool enablement.
- DeepParser job metadata.
- Credential metadata and secret injection.
- Audit events and usage accounting.

The control plane should use Postgres for platform state. It should treat every
request as tenant-scoped from authenticated server-side context, not from
frontend-provided organization identifiers.

### Hermes Execution Plane

The execution plane runs Hermes for one workspace at a time. In the MVP, each
workspace maps to an isolated local profile layout:

```text
/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/
  hermes_home/
    config.yaml
    .env
    state.db
    memories/
    skills/
    logs/
    cache/
    home/
  workspace/
    uploads/
    generated/
    deepparser/
    temp/
```

The control plane injects:

- `HERMES_HOME=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/hermes_home`
- `TERMINAL_CWD=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/workspace`
- `HOME=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/hermes_home/home`

This lets existing profile-aware Hermes code keep working while the SaaS layer
enforces tenant routing and policy.

The executor boundary should be explicit:

```text
Browser
  -> SaaS API
  -> Tenant Router
  -> Executor Interface
       -> LocalProfileExecutor
       -> ContainerExecutor
  -> Hermes AIAgent
  -> Tool dispatcher
```

`LocalProfileExecutor` is the MVP implementation. `ContainerExecutor` is a
future stronger-isolation implementation.

## Tenant Model

The hierarchy is:

```text
Organization
  -> Users
  -> Workspaces
       -> Hermes profile / HERMES_HOME
       -> Sessions
       -> Files
       -> Memory
       -> Tool outputs
       -> DeepParser jobs
       -> Tool credentials
```

### Organization Scope

Organization-level data includes:

- Organization settings and plan.
- Members and roles.
- Default model policy.
- Tool allowlists.
- DeepParser service configuration.
- Organization-level quota and usage limits.
- Audit retention policy.

### Workspace Scope

Workspace is the main data isolation boundary. Workspace-scoped data includes:

- Hermes `state.db`.
- Memory.
- Uploaded files.
- Generated files.
- DeepParser outputs.
- Tool run artifacts.
- Logs and caches.
- Workspace-specific tool configuration.

### User Scope

User scope controls access rather than filesystem isolation. Users can belong to
multiple organizations and workspaces. Sessions can be private or shared:

```text
visibility = private | workspace
```

Private sessions are visible only to their owner and workspace administrators.
Workspace sessions are visible to members with the required role.

## Platform Database

Use Postgres for platform state. Minimum MVP tables:

```text
organizations
users
memberships
workspaces
sessions_index
files
tool_runs
deepparser_jobs
credentials_metadata
audit_events
usage_events
```

`sessions_index` stores platform metadata and maps to Hermes session IDs:

```text
id
org_id
workspace_id
owner_user_id
hermes_session_id
title
visibility
created_at
updated_at
```

Full message history can remain in the workspace-local Hermes `state.db` for
the MVP. The control plane should only query it through tenant-checked service
methods.

## Request Flow

Chat request flow:

```text
Browser
  -> POST /api/workspaces/{workspace_id}/chat
  -> Auth middleware
  -> Tenant permission check
  -> Chat Orchestrator
  -> ExecutorPool.get(workspace_id)
  -> AIAgent.run_conversation()
  -> Tool dispatcher
  -> Stream events to browser
  -> Persist session index, audit, and usage
```

Streaming events should use SSE or WebSocket with a stable event schema:

```text
message.delta
tool.start
tool.progress
tool.complete
message.complete
error
```

The orchestrator is responsible for translating Hermes callbacks/tool progress
into this browser event stream.

## Agent Runtime Pool

The MVP should not start a new heavyweight runtime for every message. Add an
`AgentRuntimePool` keyed by workspace:

- Reuse warm runtimes for recently active workspaces.
- Reclaim runtimes after an idle timeout.
- Limit concurrent requests per workspace.
- Limit concurrent requests per organization.
- Support interrupt, timeout, and restart.
- Emit lifecycle events for audit and debugging.

This pool must never reuse a runtime across workspaces.

## DeepParser Integration

DeepParser should be integrated as a Hermes plugin tool, not as core logic.

The plugin should expose purpose-built tools such as:

```text
deepparser_parse_document(file_id, mode, output_format)
deepparser_get_job(job_id)
deepparser_extract_tables(file_id)
deepparser_compare_documents(file_ids)
```

The tool must not accept arbitrary file paths. It must:

1. Receive platform `file_id` values.
2. Ask the control plane or injected context for file metadata.
3. Verify `org_id` and `workspace_id`.
4. Resolve the file path through `WorkspacePathResolver`.
5. Call `dp_cli` inside the workspace environment.
6. Write outputs under the workspace root.
7. Register output files and job status in platform tables.

## Security Requirements

### Path Isolation

All tools that touch files must use a shared `WorkspacePathResolver`.

The resolver must:

- Reject absolute paths from user or model input.
- Normalize paths before use.
- Reject `..` traversal.
- Reject symlink escapes.
- Ensure resolved paths remain under the workspace root.

### Tool Policy

Add `ToolPolicy` as a pre-dispatch gate. It should evaluate:

- Organization allowlist.
- Workspace allowlist.
- User role.
- Tool risk level.
- Per-tool configuration.

MVP defaults:

- Allow chat.
- Allow workspace file upload/download.
- Allow DeepParser dedicated tools.
- Allow controlled document and spreadsheet tools.
- Disable general shell.
- Disable arbitrary local path access.
- Disable user-installed plugins.
- Disable arbitrary MCP server installation.
- Disable unrestricted browser automation and network tools.

### Credentials

Secrets should live in a secret manager, not as user-editable `.env` files. The
execution environment can still receive short-lived env vars for compatibility.

Logs and tool results must redact secrets.

### Memory and Search

Memory and `state.db` are workspace-scoped. Cross-workspace search is not
allowed in the MVP. Platform search must always filter by organization and
workspace permissions.

### Plugins and Skills

Plugins and skills are code execution surfaces. In the MVP:

- Only platform administrators can install plugins.
- Organizations can enable only approved tools.
- Workspace users cannot upload arbitrary plugins or skills.

## New Modules

Prefer adding new platform modules instead of rewriting core Hermes early:

```text
server/
  app.py
  auth.py
  tenant_context.py
  chat_api.py
  files_api.py
  audit.py
  db.py

server/executors/
  base.py
  local_profile.py
  container.py

plugins/deepparser/
  plugin.yaml
  __init__.py
  tools.py

agent/tool_policy.py
agent/workspace_paths.py
```

Core Hermes changes should be narrow:

- Allow `AIAgent` or runtime construction to receive tenant/runtime context.
- Add tool-policy checks before executing tools.
- Route file paths through workspace path resolution for SaaS tools.
- Expose callbacks for audit, usage, and session indexing.

## Phase 0: Technical Validation

Deliverables:

- `TenantContext`.
- `WorkspacePathResolver`.
- `LocalProfileExecutor`.
- Minimal Chat API calling `AIAgent.run_conversation()`.
- Workspace bootstrap that creates `hermes_home` and `workspace` directories.
- Minimal DeepParser plugin wrapping `dp_cli`.
- Isolation tests with two workspaces.

Validation criteria:

- Workspace A cannot read Workspace B files.
- Workspace A and B write separate `state.db` files.
- DeepParser output lands in the correct workspace.
- Tool policy can deny disabled tools.
- Runtime environment variables are workspace-specific.

## Phase 1: MVP Web Chat

Deliverables:

- FastAPI SaaS backend.
- Postgres platform schema.
- Authentication.
- Organization, membership, and workspace APIs.
- Chat API with SSE or WebSocket streaming.
- Session index API.
- File upload, list, and download APIs.
- DeepParser job tracking.
- Basic audit and usage events.
- Admin-configured tool allowlists.
- Browser UI for workspace chat and files.

MVP acceptance criteria:

- Multiple organizations can use the service concurrently.
- Users can only access workspaces they are authorized for.
- Chat sessions remain scoped to the correct workspace.
- File and DeepParser operations cannot cross workspaces.
- General shell and arbitrary plugins are disabled by default.
- Audit events identify user, organization, workspace, session, and tool run.

## Follow-On Phases

### Phase 2: Beta Multi-Tenant Operations

- Runtime pool hardening.
- Organization quota enforcement.
- Secret manager integration.
- Object storage for files.
- Admin console.
- Error tracing and operational dashboards.
- Postgres RLS or strict tenant repository filters.

### Phase 3: Strong Isolation

- `ContainerExecutor`.
- Per-workspace or per-session sandboxing.
- CPU, memory, disk, process, and network limits.
- Network egress proxy and allowlists.
- Optional shell only inside containers.

### Phase 4: Office Platform

- DeepParser job queue and retries.
- Document Q&A over parsed artifacts.
- Document comparison and report generation.
- Email, calendar, drive, Feishu, WeCom, Teams, and similar connectors.
- OAuth and per-connector permission models.

## Main Risks

- Existing code uses process-global environment variables heavily.
- Some tools may still assume broad filesystem access.
- SQLite is acceptable inside one workspace, but not as the platform control
  database.
- Logs can leak prompts, file snippets, or credentials unless redaction is
  enforced.
- Plugin and skill loading must be treated as privileged code execution.
- Local profile isolation is useful for MVP, but it is not a complete security
  boundary for untrusted external customers.

## Recommendation

Proceed with Phase 0 and Phase 1 using the control-plane plus local-profile
execution architecture. Keep the executor interface explicit so the project can
move to container-grade isolation without rewriting the browser-facing SaaS
layer.
