import os

from server.agent_runner import HermesAgentRunner
from server.executors.local_profile import LocalProfileExecutor
from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext, TenantRole
from server.tool_context import get_deepparser_context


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
    assert created[0].kwargs["disabled_toolsets"] == ["terminal"]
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
    assert created[0].kwargs["disabled_toolsets"] == ["web", "terminal"]
