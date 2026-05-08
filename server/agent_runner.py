from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterator

from plugins.deepparser.tools import DeepParserToolContext
from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext
from server.tool_context import deepparser_context

DEFAULT_DISABLED_TOOLSETS = ("terminal",)


def _default_agent_factory(**kwargs):
    from run_agent import AIAgent

    return AIAgent(**kwargs)


@contextmanager
def _patched_environ(env: dict[str, str]) -> Iterator[None]:
    old_values: dict[str, str | None] = {key: os.environ.get(key) for key in env}
    try:
        os.environ.update(env)
        yield
    finally:
        for key, value in old_values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@dataclass(slots=True)
class HermesAgentRunner:
    runtime_pool: AgentRuntimePool
    repository: object | None = None
    agent_factory: Callable[..., object] = _default_agent_factory
    model: str = ""
    enabled_toolsets: list[str] | None = None
    disabled_toolsets: list[str] | None = None

    def run(self, tenant: TenantContext, message: str, session_id: str | None):
        pooled = self.runtime_pool.get(tenant)
        with pooled.semaphore:
            runtime = pooled.runtime
            dp_context = None
            if self.repository is not None:
                dp_context = DeepParserToolContext(
                    tenant=tenant,
                    paths=runtime.paths,
                    repository=self.repository,
                    env=runtime.env,
                )
            with _patched_environ(runtime.env):
                with _optional_deepparser_context(dp_context):
                    agent = self.agent_factory(
                        model=self.model,
                        enabled_toolsets=self.enabled_toolsets,
                        disabled_toolsets=self._effective_disabled_toolsets(),
                        platform="saas",
                        session_id=session_id,
                        skip_memory=True,
                    )
                    result = agent.run_conversation(
                        user_message=message,
                        conversation_history=None,
                    )
        text = self._extract_final_response(result)
        yield {"event": "message.delta", "data": {"text": text}}
        yield {"event": "message.complete", "data": {"text": text}}

    @staticmethod
    def _extract_final_response(result) -> str:
        if isinstance(result, dict):
            value = result.get("final_response")
            return "" if value is None else str(value)
        return "" if result is None else str(result)

    def _effective_disabled_toolsets(self) -> list[str]:
        disabled = list(self.disabled_toolsets or [])
        for toolset in DEFAULT_DISABLED_TOOLSETS:
            if toolset not in disabled:
                disabled.append(toolset)
        return disabled


@contextmanager
def _optional_deepparser_context(ctx: object | None) -> Iterator[None]:
    if ctx is None:
        yield
    else:
        with deepparser_context(ctx):
            yield
