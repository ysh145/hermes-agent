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
