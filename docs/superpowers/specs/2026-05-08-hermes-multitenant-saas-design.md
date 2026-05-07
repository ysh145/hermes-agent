# Hermes 多租户 SaaS 设计

日期：2026-05-08

## 目标

将 Hermes Agent 改造成一个可通过浏览器访问的、真正多租户的 SaaS 平台。多个组织可以在同一平台上使用聊天、DeepParser 和办公工具，同时保证数据、凭据、文件、记忆、会话和工具输出不会跨租户泄露。

第一版实施范围聚焦在 Phase 0 和 Phase 1：

- Phase 0：验证每个 workspace 都能在服务端隔离执行。
- Phase 1：交付一个可供多个组织使用的 MVP Web 聊天产品。

容器级隔离、高级办公流程和大规模 SaaS 运维能力属于后续阶段，不是 MVP 要求。

## 非目标

- 不把现有本地 dashboard 直接暴露成多用户公网 Web 应用。
- 不允许浏览器客户端直接调用 Hermes 本地 dashboard API。
- 第一版不把全部 Hermes 状态重构成原生共享多租户 schema。
- MVP 不允许用户任意安装插件、任意执行 shell，或无限制访问本地路径。
- 不把 DeepParser 专属逻辑硬编码进 Hermes core。

## 当前项目适配度

Hermes 已经具备一些有用基础：

- profile-aware 的 `HERMES_HOME` 路径机制。
- 基于 SQLite 的 `SessionDB`。
- gateway 和 OpenAI-compatible API server 入口。
- 现有 dashboard 基础设施。
- 插件和 toolset 架构。
- `terminal.cwd` 和 subprocess home 隔离概念。

这些能力足以快速构建一个服务端隔离执行层，但它们本身不足以构成 SaaS 租户隔离。SaaS 层必须额外提供认证、组织边界、授权、审计、用量统计、工具策略、凭据处理和执行路由。

## 架构

平台分为两层。

### SaaS 控制面

控制面是一个新的浏览器访问服务，负责：

- 认证和组织成员关系。
- 用户、组织、角色和 workspace。
- Chat API 和响应流式返回。
- 会话索引和可见性。
- 文件上传、下载和元数据。
- 工具策略和 workspace 工具启用状态。
- DeepParser job 元数据。
- 凭据元数据和 secret 注入。
- 审计事件和用量统计。

控制面应使用 Postgres 保存平台状态。每个请求的租户上下文都必须来自服务端认证后的上下文，而不是来自前端传入的组织标识。

### Hermes 执行面

执行面为单个 workspace 运行 Hermes。MVP 中，每个 workspace 映射到一个隔离的本地 profile 布局：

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

控制面注入：

- `HERMES_HOME=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/hermes_home`
- `TERMINAL_CWD=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/workspace`
- `HOME=/data/hermes-tenants/<org_id>/workspaces/<workspace_id>/hermes_home/home`

这样可以让现有 profile-aware 的 Hermes 代码继续工作，同时由 SaaS 层强制执行租户路由和策略。

执行器边界应该是显式的：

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

`LocalProfileExecutor` 是 MVP 实现。`ContainerExecutor` 是未来更强隔离的实现。

## 租户模型

层级结构如下：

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

### Organization 作用域

组织级数据包括：

- 组织设置和套餐。
- 成员和角色。
- 默认模型策略。
- 工具 allowlist。
- DeepParser 服务配置。
- 组织级配额和用量限制。
- 审计保留策略。

### Workspace 作用域

Workspace 是主要的数据隔离边界。Workspace 级数据包括：

- Hermes `state.db`。
- Memory。
- 上传文件。
- 生成文件。
- DeepParser 输出。
- 工具运行 artifact。
- 日志和缓存。
- Workspace 专属工具配置。

### User 作用域

User 作用域负责访问控制，而不是文件系统隔离。用户可以属于多个组织和 workspace。会话可以是私有或共享：

```text
visibility = private | workspace
```

私有会话只对所有者和 workspace 管理员可见。Workspace 会话对具备所需角色的成员可见。

## 平台数据库

平台状态使用 Postgres。MVP 最小表集合：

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

`sessions_index` 保存平台元数据，并映射到 Hermes session ID：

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

MVP 中，完整消息历史可以继续保存在 workspace 本地的 Hermes `state.db` 中。控制面只能通过经过租户校验的 service 方法查询它。

## 请求流程

聊天请求流程：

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

流式事件应使用 SSE 或 WebSocket，并提供稳定事件 schema：

```text
message.delta
tool.start
tool.progress
tool.complete
message.complete
error
```

Orchestrator 负责把 Hermes callback 和工具进度转换成浏览器事件流。

## Agent Runtime Pool

MVP 不应该每条消息都启动一个新的 heavyweight runtime。应新增一个以 workspace 为 key 的 `AgentRuntimePool`：

- 为最近活跃的 workspace 复用 warm runtime。
- 空闲超时后回收 runtime。
- 限制每个 workspace 的并发请求。
- 限制每个 organization 的并发请求。
- 支持 interrupt、timeout 和 restart。
- 为审计和排障发出生命周期事件。

这个 pool 绝不能跨 workspace 复用 runtime。

## DeepParser 集成

DeepParser 应作为 Hermes 插件工具集成，而不是作为 core 逻辑集成。

插件应暴露专用工具，例如：

```text
deepparser_parse_document(file_id, mode, output_format)
deepparser_get_job(job_id)
deepparser_extract_tables(file_id)
deepparser_compare_documents(file_ids)
```

工具不得接受任意文件路径。它必须：

1. 接收平台 `file_id`。
2. 向控制面或注入上下文查询文件元数据。
3. 校验 `org_id` 和 `workspace_id`。
4. 通过 `WorkspacePathResolver` 解析文件路径。
5. 在 workspace 环境内调用 `dp_cli`。
6. 将输出写入 workspace root 下。
7. 在平台表中登记输出文件和 job 状态。

## 安全要求

### 路径隔离

所有触碰文件的工具都必须使用共享的 `WorkspacePathResolver`。

Resolver 必须：

- 拒绝来自用户或模型输入的绝对路径。
- 使用前规范化路径。
- 拒绝 `..` 路径穿越。
- 拒绝符号链接逃逸。
- 确保解析后的路径仍位于 workspace root 下。

### 工具策略

新增 `ToolPolicy` 作为工具 dispatch 前置网关。它应评估：

- Organization allowlist。
- Workspace allowlist。
- 用户角色。
- 工具风险等级。
- 单工具配置。

MVP 默认策略：

- 允许 chat。
- 允许 workspace 文件上传和下载。
- 允许 DeepParser 专用工具。
- 允许受控的文档和表格工具。
- 禁用通用 shell。
- 禁用任意本地路径访问。
- 禁用用户安装插件。
- 禁用任意 MCP server 安装。
- 禁用不受限制的浏览器自动化和网络工具。

### 凭据

Secret 应存放在 secret manager 中，而不是用户可编辑的 `.env` 文件里。为了兼容现有工具，执行环境仍可接收短生命周期环境变量。

日志和工具结果必须对 secret 脱敏。

### Memory 和搜索

Memory 和 `state.db` 都是 workspace-scoped。MVP 不允许跨 workspace 搜索。平台搜索必须始终按 organization 和 workspace 权限过滤。

### 插件和技能

插件和技能都是代码执行面。MVP 中：

- 只有平台管理员可以安装插件。
- 组织只能启用已批准的工具。
- Workspace 用户不能上传任意插件或技能。

## 新模块

优先新增平台模块，而不是过早重写 Hermes core：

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

Hermes core 改动应保持克制：

- 允许 `AIAgent` 或 runtime 构造接收 tenant/runtime context。
- 在执行工具前增加 tool-policy 检查。
- 为 SaaS 工具把文件路径路由到 workspace path resolution。
- 暴露 audit、usage 和 session indexing 回调。

## Phase 0：技术验证

交付物：

- `TenantContext`。
- `WorkspacePathResolver`。
- `LocalProfileExecutor`。
- 调用 `AIAgent.run_conversation()` 的最小 Chat API。
- Workspace bootstrap，创建 `hermes_home` 和 `workspace` 目录。
- 包装 `dp_cli` 的最小 DeepParser 插件。
- 两个 workspace 的隔离测试。

验证标准：

- Workspace A 不能读取 Workspace B 的文件。
- Workspace A 和 B 写入不同的 `state.db` 文件。
- DeepParser 输出落在正确 workspace 中。
- Tool policy 能拒绝被禁用的工具。
- Runtime 环境变量是 workspace-specific 的。

## Phase 1：MVP Web Chat

交付物：

- FastAPI SaaS backend。
- Postgres 平台 schema。
- 认证。
- Organization、membership 和 workspace API。
- 支持 SSE 或 WebSocket 流式返回的 Chat API。
- Session index API。
- 文件上传、列表和下载 API。
- DeepParser job tracking。
- 基础 audit 和 usage events。
- 管理员配置的 tool allowlist。
- 面向 workspace chat 和文件的浏览器 UI。

MVP 验收标准：

- 多个 organization 可以并发使用服务。
- 用户只能访问被授权的 workspace。
- Chat session 始终限制在正确 workspace 内。
- 文件和 DeepParser 操作不能跨 workspace。
- 通用 shell 和任意插件默认禁用。
- Audit event 能识别 user、organization、workspace、session 和 tool run。

## 后续阶段

### Phase 2：Beta 多租户运维

- Runtime pool 强化。
- Organization quota enforcement。
- Secret manager 集成。
- 文件对象存储。
- Admin console。
- 错误追踪和运维 dashboard。
- Postgres RLS 或严格的 tenant repository filter。

### Phase 3：强隔离

- `ContainerExecutor`。
- Per-workspace 或 per-session sandboxing。
- CPU、memory、disk、process 和 network 限制。
- 网络出口代理和 allowlist。
- 可选 shell 只能在容器内开放。

### Phase 4：办公平台化

- DeepParser job queue 和 retry。
- 基于解析 artifact 的文档问答。
- 文档比较和报告生成。
- Email、calendar、drive、Feishu、WeCom、Teams 等连接器。
- OAuth 和 per-connector 权限模型。

## 主要风险

- 现有代码大量使用 process-global 环境变量。
- 部分工具可能仍假设拥有宽泛文件系统访问权限。
- SQLite 可以作为单个 workspace 内部状态库，但不适合作为平台控制面数据库。
- 如果不强制脱敏，日志可能泄露 prompt、文件片段或凭据。
- 插件和技能加载必须被视为特权代码执行。
- 本地 profile 隔离对 MVP 有用，但对不可信外部客户而言不是完整安全边界。

## 建议

继续推进 Phase 0 和 Phase 1，采用“控制面 + 本地 profile 执行”的架构。保持 executor interface 显式存在，这样后续可以迁移到容器级隔离，而不需要重写浏览器侧 SaaS 层。
