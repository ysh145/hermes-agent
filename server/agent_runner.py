from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterator

from server.runtime_pool import AgentRuntimePool
from server.tenant_context import TenantContext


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
    agent_factory: Callable[..., object] = _default_agent_factory
    model: str = ""
    enabled_toolsets: list[str] | None = None
    disabled_toolsets: list[str] | None = None

    def run(self, tenant: TenantContext, message: str, session_id: str | None):
        pooled = self.runtime_pool.get(tenant)
        with pooled.semaphore:
            runtime = pooled.runtime
            with _patched_environ(runtime.env):
                agent = self.agent_factory(
                    model=self.model,
                    enabled_toolsets=self.enabled_toolsets,
                    disabled_toolsets=self.disabled_toolsets,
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
