from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse

from server.auth import TokenAuthenticator, authorization_header
from server.chat_api import chat_router
from server.files_api import files_router
from server.repositories import PlatformRepository

STATIC_DIR = Path(__file__).with_name("static")


class EmptyAgentRunner:
    def run(self, tenant, message: str, session_id: str | None):
        yield {"event": "error", "data": {"message": "agent runner is not configured"}}


def create_app(
    *,
    repository: PlatformRepository,
    token_map: dict[str, str] | None = None,
    agent_runner=None,
    runtime_pool=None,
) -> FastAPI:
    app = FastAPI(title="Hermes SaaS")
    authenticator = TokenAuthenticator(token_map or {})
    effective_agent_runner = agent_runner or EmptyAgentRunner()
    app.include_router(
        chat_router(
            repository=repository,
            authenticator=authenticator,
            agent_runner=effective_agent_runner,
        )
    )
    if runtime_pool is not None:
        app.include_router(
            files_router(
                repository=repository,
                authenticator=authenticator,
                runtime_pool=runtime_pool,
            )
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/status")
    def status(
        authorization: str | None = Depends(authorization_header),
    ) -> dict:
        user_id = authenticator.user_for_authorization(authorization)
        return {
            "status": "ok",
            "user_id": user_id,
            "runner": _runner_status(effective_agent_runner),
            "runtime_count": runtime_pool.runtime_count() if runtime_pool is not None else 0,
            "workspaces": repository.list_workspaces_for_user(user_id),
        }

    @app.get("/api/workspaces/{workspace_id}/sessions")
    def list_sessions(
        workspace_id: str,
        authorization: str | None = Depends(authorization_header),
    ) -> dict[str, list[dict[str, str]]]:
        user_id = authenticator.user_for_authorization(authorization)
        tenant = repository.resolve_membership(user_id, workspace_id)
        sessions = repository.list_sessions(tenant.org_id, tenant.workspace_id, tenant.user_id)
        return {"sessions": sessions}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


def _runner_status(agent_runner) -> dict:
    disabled_toolsets = getattr(agent_runner, "disabled_toolsets", None)
    effective_disabled = (
        agent_runner._effective_disabled_toolsets()
        if hasattr(agent_runner, "_effective_disabled_toolsets")
        else disabled_toolsets
    )
    return {
        "type": type(agent_runner).__name__,
        "model": _runner_attr(agent_runner, "model"),
        "provider": _runner_attr(agent_runner, "provider"),
        "base_url": _runner_attr(agent_runner, "base_url"),
        "api_mode": _runner_attr(agent_runner, "api_mode"),
        "enabled_toolsets": (
            agent_runner._effective_enabled_toolsets()
            if hasattr(agent_runner, "_effective_enabled_toolsets")
            else getattr(agent_runner, "enabled_toolsets", None)
        ),
        "disabled_toolsets": effective_disabled,
    }


def _runner_attr(agent_runner, name: str):
    value = getattr(agent_runner, name, None)
    if value is not None:
        return value
    if hasattr(agent_runner, "_effective_agent_config"):
        return agent_runner._effective_agent_config().get(name)
    return value
