from __future__ import annotations

import json
import subprocess
import uuid
from dataclasses import dataclass

from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver


@dataclass(frozen=True, slots=True)
class DeepParserToolContext:
    tenant: TenantContext
    paths: WorkspacePathResolver
    repository: object
    env: dict[str, str]


def list_workspace_files(ctx: DeepParserToolContext) -> str:
    files = ctx.repository.list_files(ctx.tenant.org_id, ctx.tenant.workspace_id)
    return json.dumps(
        {
            "success": True,
            "workspace_id": ctx.tenant.workspace_id,
            "files": files,
        },
        ensure_ascii=False,
    )


def read_workspace_file(ctx: DeepParserToolContext, *, file_id: str, max_chars: int = 20000) -> str:
    record = ctx.repository.get_file(ctx.tenant.org_id, ctx.tenant.workspace_id, file_id)
    path = ctx.paths.resolve_for_read(record["relative_path"])
    limit = max(1, min(int(max_chars or 20000), 100000))
    text = path.read_text(encoding="utf-8", errors="replace")
    truncated = len(text) > limit
    return json.dumps(
        {
            "success": True,
            "file_id": record["id"],
            "relative_path": record["relative_path"],
            "content_type": record["content_type"],
            "size_bytes": record["size_bytes"],
            "text": text[:limit],
            "truncated": truncated,
        },
        ensure_ascii=False,
    )


def parse_document(
    ctx: DeepParserToolContext,
    *,
    file_id: str,
    mode: str,
    output_format: str,
) -> str:
    record = ctx.repository.get_file(ctx.tenant.org_id, ctx.tenant.workspace_id, file_id)
    input_path = ctx.paths.resolve_for_read(record["relative_path"])
    output_file_id = f"file_{uuid.uuid4().hex}"
    output_relative = f"deepparser/{output_file_id}.{output_format}"
    output_path = ctx.paths.resolve_for_write(output_relative)
    command = [
        "dp_cli",
        "parse",
        "--mode",
        mode,
        "--format",
        output_format,
        "--input",
        str(input_path),
        "--output",
        str(output_path),
    ]
    subprocess.run(command, check=True, capture_output=True, text=True, env=ctx.env)
    ctx.repository.create_file(
        file_id=output_file_id,
        org_id=ctx.tenant.org_id,
        workspace_id=ctx.tenant.workspace_id,
        owner_user_id=ctx.tenant.user_id,
        relative_path=output_relative,
        content_type="application/json" if output_format == "json" else "text/plain",
        size_bytes=output_path.stat().st_size,
    )
    return json.dumps(
        {
            "success": True,
            "input_file_id": file_id,
            "output_file_id": output_file_id,
            "relative_path": output_relative,
        },
        ensure_ascii=False,
    )
