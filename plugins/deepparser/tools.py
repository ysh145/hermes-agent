from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from shlex import split
from typing import Any

from server.tenant_context import TenantContext
from server.workspace_paths import WorkspacePathResolver


@dataclass(frozen=True, slots=True)
class DeepParserToolContext:
    tenant: TenantContext
    paths: WorkspacePathResolver
    repository: object
    env: dict[str, str]


ALLOWED_DP_TOOLS = {
    "auth_check",
    "chat_ask",
    "folder_ls",
    "file_resolve",
    "file_download",
    "file_fetch",
    "file_outline",
    "file_sections",
    "file_clauses",
    "file_cat",
    "file_grep",
    "file_table_read",
    "ask_knowledge_base",
    "memory_retrieve",
    "rag_scoped_retrieve",
    "folder_upload_tree",
    "folder_wait_ready",
    "recover_upload_batch",
    "bind_metadata",
    "sync_metadata",
}


def call_dp_tool(
    ctx: DeepParserToolContext,
    *,
    tool_name: str,
    options: dict[str, Any] | None = None,
    timeout_seconds: int = 120,
) -> str:
    if tool_name not in ALLOWED_DP_TOOLS:
        return json.dumps(
            {
                "success": False,
                "error": f"DeepParser tool is not allowed: {tool_name}",
                "allowed_tools": sorted(ALLOWED_DP_TOOLS),
            },
            ensure_ascii=False,
        )
    command = [*_dp_cli_base_command(), "tool", tool_name, *_options_to_args(options or {}), "--pretty"]
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        env=_dp_cli_env(ctx.env),
        timeout=max(1, min(int(timeout_seconds or 120), 900)),
        cwd=str(ctx.paths.root),
    )
    return result.stdout


def _dp_cli_base_command() -> list[str]:
    override = os.environ.get("HERMES_DP_CLI_COMMAND", "").strip()
    if override:
        return split(override)
    vendor_root = Path(__file__).resolve().parents[2] / "vendor" / "dp_cli"
    if vendor_root.exists():
        return [sys.executable, "-m", "dpcli.cli"]
    return ["dp"]


def _dp_cli_env(extra_env: dict[str, str]) -> dict[str, str]:
    env = {**os.environ, **extra_env}
    vendor_root = Path(__file__).resolve().parents[2] / "vendor" / "dp_cli"
    if vendor_root.exists() and not os.environ.get("HERMES_DP_CLI_COMMAND", "").strip():
        existing = env.get("PYTHONPATH", "")
        paths = [str(vendor_root)]
        if existing:
            paths.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _options_to_args(options: dict[str, Any]) -> list[str]:
    args: list[str] = []
    for key, value in options.items():
        flag = "--" + str(key).replace("_", "-")
        if value is None or value is False:
            continue
        if value is True:
            args.append(flag)
            continue
        values = value if isinstance(value, list) else [value]
        for item in values:
            args.extend([flag, str(item)])
    return args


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
