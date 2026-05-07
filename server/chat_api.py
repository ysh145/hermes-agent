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
