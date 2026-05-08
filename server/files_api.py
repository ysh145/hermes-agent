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
        try:
            record = repository.get_file(tenant.org_id, tenant.workspace_id, file_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="file not found") from exc
        path = runtime.paths.resolve_for_read(record["relative_path"])
        return FileResponse(path, media_type=record["content_type"], filename=path.name)

    return router
