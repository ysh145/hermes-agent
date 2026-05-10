import os
import json
import threading
import time

from server.agent_runner import HermesAgentRunner
from server.executors.local_profile import LocalProfileExecutor
from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext, TenantRole
from server.tool_context import get_deepparser_context

EXPECTED_DEFAULT_DISABLED_TOOLSETS = ["terminal", "file", "code_execution", "delegation"]
EXPECTED_DEFAULT_ENABLED_TOOLSETS = ["deepparser"]


class FakeAgent:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.seen_env = {
            "HERMES_HOME": os.environ.get("HERMES_HOME"),
            "TERMINAL_CWD": os.environ.get("TERMINAL_CWD"),
            "HOME": os.environ.get("HOME"),
        }

    def run_conversation(self, user_message: str, conversation_history=None):
        return {
            "final_response": f"{self.seen_env['TERMINAL_CWD']}::{user_message}",
            "messages": [],
        }


def test_hermes_agent_runner_injects_workspace_env_and_restores_parent_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", "parent-home")
    monkeypatch.setenv("TERMINAL_CWD", "parent-cwd")
    monkeypatch.setenv("HOME", "parent-user-home")
    created = []

    def factory(**kwargs):
        agent = FakeAgent(**kwargs)
        created.append(agent)
        return agent

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=factory)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    events = list(runner.run(tenant, "hello", "session_1"))

    assert events[0]["event"] == "message.delta"
    assert events[0]["data"]["text"].endswith("workspace::hello")
    assert events[1] == events[0] | {"event": "message.complete"}
    assert created[0].kwargs["session_id"] == "session_1"
    assert created[0].kwargs["platform"] == "saas"
    assert created[0].kwargs["enabled_toolsets"] == EXPECTED_DEFAULT_ENABLED_TOOLSETS
    assert created[0].kwargs["disabled_toolsets"] == EXPECTED_DEFAULT_DISABLED_TOOLSETS
    assert os.environ["HERMES_HOME"] == "parent-home"
    assert os.environ["TERMINAL_CWD"] == "parent-cwd"
    assert os.environ["HOME"] == "parent-user-home"


def test_hermes_agent_runner_accepts_string_agent_response(tmp_path):
    class StringAgent:
        def __init__(self, **kwargs):
            pass

        def run_conversation(self, user_message: str, conversation_history=None):
            return "plain response"

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=lambda **kwargs: StringAgent(**kwargs))
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    events = list(runner.run(tenant, "hello", None))

    assert events == [
        {"event": "message.delta", "data": {"text": "plain response"}},
        {"event": "message.complete", "data": {"text": "plain response"}},
    ]


def test_hermes_agent_runner_streams_reasoning_and_tool_events_before_completion(tmp_path):
    started = threading.Event()
    may_finish = threading.Event()

    class StreamingAgent:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.run_stream_callback = None

        def run_conversation(self, user_message: str, conversation_history=None, stream_callback=None):
            self.run_stream_callback = stream_callback
            self.kwargs["thinking_callback"]("thinking...")
            self.kwargs["reasoning_callback"]("checking workspace")
            self.kwargs["tool_progress_callback"]("tool.started", "workspace_list_files", "list files", {})
            started.set()
            assert may_finish.wait(timeout=2)
            self.kwargs["tool_progress_callback"](
                "tool.completed",
                "workspace_list_files",
                None,
                None,
                duration=0.25,
                is_error=False,
            )
            self.kwargs["stream_delta_callback"]("done")
            return {"final_response": "done"}

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    created = []

    def factory(**kwargs):
        agent = StreamingAgent(**kwargs)
        created.append(agent)
        return agent

    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=factory)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    events = runner.run(tenant, "hello", None)
    first = next(events)
    assert started.is_set()
    may_finish.set()
    rest = list(events)

    assert first == {"event": "thinking.delta", "data": {"text": "thinking..."}}
    assert {"event": "reasoning.delta", "data": {"text": "checking workspace"}} in rest
    assert {
        "event": "tool.start",
        "data": {
            "tool_name": "workspace_list_files",
            "preview": "list files",
            "args": {},
        },
    } in rest
    assert {
        "event": "tool.complete",
        "data": {
            "tool_name": "workspace_list_files",
            "duration": 0.25,
            "is_error": False,
        },
    } in rest
    assert {"event": "message.delta", "data": {"text": "done"}} in rest
    assert {"event": "message.complete", "data": {"text": "done"}} in rest
    assert created[0].run_stream_callback is None


def test_hermes_agent_runner_sets_deepparser_context_when_repository_is_available(tmp_path):
    seen = {}

    class ContextAgent:
        def __init__(self, **kwargs):
            pass

        def run_conversation(self, user_message: str, conversation_history=None):
            ctx = get_deepparser_context()
            seen["tenant"] = ctx.tenant
            seen["repository"] = ctx.repository
            seen["workspace_root"] = ctx.paths.root
            return "ok"

    repository = object()
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(
        runtime_pool=pool,
        repository=repository,
        agent_factory=lambda **kwargs: ContextAgent(**kwargs),
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))

    assert seen["tenant"] == tenant
    assert seen["repository"] is repository
    assert str(seen["workspace_root"]).endswith("workspace")


def test_hermes_agent_runner_directly_handles_deepparser_upload_intent(tmp_path, monkeypatch):
    captured = {}

    def fake_upload(ctx, **kwargs):
        captured["tenant"] = ctx.tenant
        captured["kwargs"] = kwargs
        return json.dumps(
            {
                "success": True,
                "remote_folder_path": kwargs["remote_folder_path"],
                "remote_folder_id": "folder_1",
                "files": [{"relative_path": "uploads/input.docx", "upload_name": "input.docx"}],
                "deepparser": {"ok": True, "uploaded_count": 1},
            },
            ensure_ascii=False,
        )

    class ShouldNotRunAgent:
        def __init__(self, **kwargs):
            raise AssertionError("agent should not be created for direct DeepParser upload intent")

    monkeypatch.setattr("server.agent_runner.upload_workspace_files", fake_upload)
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(
        runtime_pool=pool,
        repository=object(),
        agent_factory=lambda **kwargs: ShouldNotRunAgent(**kwargs),
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    events = list(
        runner.run(
            tenant,
            "上传 workspace 文件到 dp 服务器 https://beta.deepparser.ai，API key: abc123，私人数据集 /hermes 文件夹",
            None,
        )
    )

    assert captured["tenant"] == tenant
    assert captured["kwargs"] == {
        "base_url": "https://beta.deepparser.ai",
        "app_key": "abc123",
        "remote_folder_path": "/hermes",
        "private": True,
        "trigger_parse": True,
        "wait_ready": False,
        "timeout_seconds": 900,
    }
    assert events[0]["event"] == "tool.start"
    assert events[0]["data"]["tool_name"] == "deepparser_upload_workspace_files"
    assert {"event": "tool.complete", "data": {"tool_name": "deepparser_upload_workspace_files", "duration": None, "is_error": False}} in events
    assert events[-1]["event"] == "message.complete"
    assert "已上传 1 个文件" in events[-1]["data"]["text"]


def test_hermes_agent_runner_merges_required_disabled_toolsets(tmp_path):
    created = []

    def factory(**kwargs):
        agent = FakeAgent(**kwargs)
        created.append(agent)
        return agent

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(
        runtime_pool=pool,
        agent_factory=factory,
        enabled_toolsets=["deepparser"],
        disabled_toolsets=["web"],
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))

    assert created[0].kwargs["enabled_toolsets"] == ["deepparser"]
    assert created[0].kwargs["disabled_toolsets"] == ["web", *EXPECTED_DEFAULT_DISABLED_TOOLSETS]


def test_hermes_agent_runner_loads_model_runtime_from_config(tmp_path, monkeypatch):
    created = []
    monkeypatch.setattr(
        "server.agent_runner._load_model_config",
        lambda: {
            "model": "kimi-k2.5",
            "provider": "kimi-coding",
            "base_url": "https://coding.dashscope.aliyuncs.com/v1",
            "api_mode": "openai_completions",
        },
    )
    monkeypatch.setattr("server.agent_runner._api_key_for_provider", lambda provider: "secret-key")
    monkeypatch.setattr("server.agent_runner._base_url_for_provider", lambda provider: None)

    def factory(**kwargs):
        agent = FakeAgent(**kwargs)
        created.append(agent)
        return agent

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=factory)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))

    assert created[0].kwargs["model"] == "kimi-k2.5"
    assert created[0].kwargs["provider"] == "kimi-coding"
    assert created[0].kwargs["base_url"] == "https://coding.dashscope.aliyuncs.com/v1"
    assert created[0].kwargs["api_key"] == "secret-key"
    assert created[0].kwargs["api_mode"] == "chat_completions"


def test_hermes_agent_runner_prefers_provider_auth_base_url(tmp_path, monkeypatch):
    created = []
    monkeypatch.setattr(
        "server.agent_runner._load_model_config",
        lambda: {
            "model": "kimi-k2.5",
            "provider": "kimi-coding",
            "base_url": "https://wrong.example/v1",
            "api_mode": None,
        },
    )
    monkeypatch.setattr(
        "server.agent_runner._base_url_for_provider",
        lambda provider: "https://api.kimi.com/coding",
    )
    monkeypatch.setattr("server.agent_runner._api_key_for_provider", lambda provider: "secret-key")

    def factory(**kwargs):
        agent = FakeAgent(**kwargs)
        created.append(agent)
        return agent

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=factory)
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))

    assert created[0].kwargs["base_url"] == "https://api.kimi.com/coding"
    assert created[0].kwargs["api_mode"] == "anthropic_messages"


def test_hermes_agent_runner_surfaces_error_result_text(tmp_path):
    class ErrorAgent:
        def __init__(self, **kwargs):
            pass

        def run_conversation(self, user_message: str, conversation_history=None):
            return {"error": "provider rejected request"}

    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(runtime_pool=pool, agent_factory=lambda **kwargs: ErrorAgent(**kwargs))
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    events = list(runner.run(tenant, "hello", None))

    assert events[0]["data"]["text"] == "provider rejected request"


def test_hermes_agent_runner_caches_model_config_before_runtime_env_changes(tmp_path, monkeypatch):
    calls = {"count": 0}

    def load_model_config():
        calls["count"] += 1
        return {
            "model": "configured-model",
            "provider": "configured-provider",
            "base_url": None,
            "api_mode": None,
        }

    monkeypatch.setattr("server.agent_runner._load_model_config", load_model_config)
    monkeypatch.setattr("server.agent_runner._api_key_for_provider", lambda provider: None)
    monkeypatch.setattr("server.agent_runner._base_url_for_provider", lambda provider: None)
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(
        runtime_pool=pool,
        agent_factory=lambda **kwargs: FakeAgent(**kwargs),
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))
    runner._effective_agent_config()

    assert calls["count"] == 1


def test_hermes_agent_runner_loads_model_config_before_workspace_env_patch(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setenv("HERMES_HOME", "parent-home")

    def load_model_config():
        seen["hermes_home"] = os.environ.get("HERMES_HOME")
        return {
            "model": "configured-model",
            "provider": None,
            "base_url": None,
            "api_mode": None,
        }

    monkeypatch.setattr("server.agent_runner._load_model_config", load_model_config)
    pool = AgentRuntimePool(LocalProfileExecutor(tmp_path))
    runner = HermesAgentRunner(
        runtime_pool=pool,
        agent_factory=lambda **kwargs: FakeAgent(**kwargs),
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    list(runner.run(tenant, "hello", None))

    assert seen["hermes_home"] == "parent-home"
