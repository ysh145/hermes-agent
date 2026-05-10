from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from shlex import split
from typing import Any
from xml.etree import ElementTree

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
    return _run_dp_cli(ctx, command, timeout_seconds=timeout_seconds)


def upload_workspace_files(
    ctx: DeepParserToolContext,
    *,
    base_url: str,
    app_key: str,
    remote_folder_path: str = "/hermes",
    private: bool = True,
    ensure_remote_folder: bool = True,
    trigger_parse: bool = True,
    wait_ready: bool = False,
    timeout_seconds: int = 900,
) -> str:
    files = ctx.repository.list_files(ctx.tenant.org_id, ctx.tenant.workspace_id)
    if not files:
        return json.dumps(
            {
                "success": False,
                "error": "No files are available in the current workspace.",
                "workspace_id": ctx.tenant.workspace_id,
            },
            ensure_ascii=False,
        )

    upload_id = uuid.uuid4().hex
    staging_root = ctx.paths.resolve_for_write(f".deepparser_uploads/{upload_id}/.keep").parent
    report_path = ctx.paths.resolve_for_write(f"deepparser/upload_reports/{upload_id}.json")
    staged_files = []
    used_names: set[str] = set()
    for record in files:
        source = ctx.paths.resolve_for_read(record["relative_path"])
        if not source.is_file():
            continue
        target_name = _safe_upload_name(source.name, str(record["id"]), used_names)
        target = staging_root / target_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        staged_files.append(
            {
                "file_id": record["id"],
                "relative_path": record["relative_path"],
                "upload_name": target_name,
                "size_bytes": record.get("size_bytes"),
            }
        )

    if not staged_files:
        return json.dumps(
            {
                "success": False,
                "error": "No readable files are available in the current workspace.",
                "workspace_id": ctx.tenant.workspace_id,
            },
            ensure_ascii=False,
        )

    folder_id = None
    folder_setup = None
    if ensure_remote_folder:
        folder_id, folder_setup = _ensure_remote_folder(
            ctx,
            base_url=base_url,
            app_key=app_key,
            remote_folder_path=remote_folder_path,
            private=private,
            timeout_seconds=timeout_seconds,
        )
        if not folder_id:
            return json.dumps(
                {
                    "success": False,
                    "error": "Could not resolve or create the DeepParser target folder.",
                    "workspace_id": ctx.tenant.workspace_id,
                    "remote_folder_path": remote_folder_path,
                    "remote_folder_id": None,
                    "folder_setup": folder_setup,
                    "private": private,
                    "files": staged_files,
                    "deepparser": {
                        "ok": False,
                        "error": "Target folder has no verified folder_id; upload was not attempted.",
                    },
                },
                ensure_ascii=False,
            )

    command = [
        *_dp_cli_base_command(),
        "tool",
        "folder_upload_tree",
        "--base-url",
        base_url,
        "--app-key",
        app_key,
        "--source",
        str(staging_root),
    ]
    if folder_id:
        command.extend(["--folder-id", folder_id])
    else:
        command.extend(["--folder-path", remote_folder_path])
    if private:
        command.append("--private")
    command.extend(["--report", str(report_path)])
    if trigger_parse:
        command.append("--trigger-parse")
    else:
        command.append("--no-trigger-parse")
    if wait_ready:
        command.append("--wait-ready")
    command.append("--pretty")

    stdout = _run_dp_cli(
        ctx,
        command,
        extra_env={"DPCLI_BASE_URL": base_url, "DPCLI_APP_KEY": app_key},
        timeout_seconds=timeout_seconds,
    )
    parsed = _json_or_text(stdout)
    success, deepparser_result = _summarize_upload_result(parsed, report_path)
    return json.dumps(
        {
            "success": success,
            "workspace_id": ctx.tenant.workspace_id,
            "remote_folder_path": remote_folder_path,
            "remote_folder_id": folder_id,
            "folder_setup": folder_setup,
            "private": private,
            "files": staged_files,
            "report_path": str(report_path),
            "deepparser": deepparser_result,
        },
        ensure_ascii=False,
    )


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
    if env.get("DEEPPARSER_BASE_URL") and not env.get("DPCLI_BASE_URL"):
        env["DPCLI_BASE_URL"] = env["DEEPPARSER_BASE_URL"]
    if env.get("DEEPPARSER_API_KEY") and not env.get("DPCLI_APP_KEY"):
        env["DPCLI_APP_KEY"] = env["DEEPPARSER_API_KEY"]
    vendor_root = Path(__file__).resolve().parents[2] / "vendor" / "dp_cli"
    if vendor_root.exists() and not os.environ.get("HERMES_DP_CLI_COMMAND", "").strip():
        existing = env.get("PYTHONPATH", "")
        paths = [str(vendor_root)]
        if existing:
            paths.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _run_dp_cli(
    ctx: DeepParserToolContext,
    command: list[str],
    *,
    extra_env: dict[str, str] | None = None,
    timeout_seconds: int = 120,
) -> str:
    env = {**ctx.env, **(extra_env or {})}
    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            env=_dp_cli_env(env),
            timeout=max(1, min(int(timeout_seconds or 120), 900)),
            cwd=str(ctx.paths.root),
        )
        return result.stdout
    except subprocess.CalledProcessError as exc:
        return json.dumps(
            {
                "success": False,
                "error": "DeepParser CLI command failed.",
                "returncode": exc.returncode,
                "stdout": exc.output or "",
                "stderr": exc.stderr or "",
            },
            ensure_ascii=False,
        )


def _json_or_text(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {"text": value}


def _summarize_successful_upload(value: Any) -> dict[str, Any]:
    success, summary = _summarize_upload_result(value, None)
    if success:
        return summary
    return {"ok": False, "error": summary.get("error"), "raw": summary.get("raw")}


def _summarize_upload_result(value: Any, expected_report_path: Path | None) -> tuple[bool, dict[str, Any]]:
    if not isinstance(value, dict):
        return False, {
            "ok": False,
            "error": "DeepParser CLI did not return JSON upload status.",
            "raw": value,
        }
    if value.get("success") is False or value.get("ok") is False:
        return False, {"ok": False, "error": value.get("error") or "DeepParser upload failed.", "raw": value}

    result = value.get("result")
    if not isinstance(result, dict):
        result = value.get("response")
    if not isinstance(result, dict):
        result = {}

    uploaded_count = _optional_int(result.get("uploaded_count"))
    skipped_count = _optional_int(result.get("skipped_count"))
    failed_count = _optional_int(result.get("failed_count")) or 0
    report_path = result.get("report_path") or (str(expected_report_path) if expected_report_path else None)
    report_exists = bool(report_path and Path(str(report_path)).exists())

    if failed_count > 0:
        return False, {
            "ok": False,
            "error": f"DeepParser upload reported {failed_count} failed file(s).",
            "uploaded_count": uploaded_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
            "report_path": report_path,
            "report_exists": report_exists,
            "raw": value,
        }
    if uploaded_count is None and skipped_count is None:
        return False, {
            "ok": False,
            "error": "DeepParser CLI did not report uploaded/skipped counts; upload cannot be verified.",
            "uploaded_count": uploaded_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
            "report_path": report_path,
            "report_exists": report_exists,
            "raw": value,
        }
    if (uploaded_count or 0) + (skipped_count or 0) <= 0:
        return False, {
            "ok": False,
            "error": "DeepParser upload completed without uploading or skipping any files.",
            "uploaded_count": uploaded_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
            "report_path": report_path,
            "report_exists": report_exists,
            "raw": value,
        }
    return True, {
        "ok": True,
        "uploaded_count": uploaded_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "report_path": report_path,
        "report_exists": report_exists,
    }


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_upload_name(filename: str, file_id: str, used_names: set[str]) -> str:
    name = Path(filename).name.strip() or f"{file_id}.bin"
    if name not in used_names:
        used_names.add(name)
        return name
    stem = Path(name).stem or file_id
    suffix = Path(name).suffix
    deduped = f"{stem}-{file_id}{suffix}"
    used_names.add(deduped)
    return deduped


def _ensure_remote_folder(
    ctx: DeepParserToolContext,
    *,
    base_url: str,
    app_key: str,
    remote_folder_path: str,
    private: bool,
    timeout_seconds: int,
) -> tuple[str | None, Any]:
    common = [
        "--base-url",
        base_url,
        "--app-key",
        app_key,
    ]
    resolve_command = [
        *_dp_cli_base_command(),
        "folder",
        "resolve",
        *common,
        "--path",
        remote_folder_path,
    ]
    if private:
        resolve_command.append("--private")
    resolve_command.append("--pretty")
    resolved = _json_or_text(
        _run_dp_cli(
            ctx,
            resolve_command,
            extra_env={"DPCLI_BASE_URL": base_url, "DPCLI_APP_KEY": app_key},
            timeout_seconds=timeout_seconds,
        )
    )
    folder_id = _find_id(resolved)
    if folder_id:
        return folder_id, {"action": "resolved", "folder_id": folder_id}

    folder_name = Path(str(remote_folder_path).strip("/")).name
    if not folder_name or "/" in str(remote_folder_path).strip("/"):
        return None, {"action": "not_created", "resolve_status": "not_found_or_ambiguous"}

    name_resolve_command = [
        *_dp_cli_base_command(),
        "folder",
        "resolve",
        *common,
        "--name",
        folder_name,
    ]
    if private:
        name_resolve_command.append("--private")
    name_resolve_command.append("--pretty")
    resolved_by_name = _json_or_text(
        _run_dp_cli(
            ctx,
            name_resolve_command,
            extra_env={"DPCLI_BASE_URL": base_url, "DPCLI_APP_KEY": app_key},
            timeout_seconds=timeout_seconds,
        )
    )
    folder_id = _find_id(resolved_by_name)
    if folder_id:
        return folder_id, {"action": "resolved_by_name", "folder_id": folder_id}

    create_command = [
        *_dp_cli_base_command(),
        "folder",
        "create",
        *common,
        "--name",
        folder_name,
    ]
    if private:
        create_command.append("--private")
    create_command.append("--pretty")
    created = _json_or_text(
        _run_dp_cli(
            ctx,
            create_command,
            extra_env={"DPCLI_BASE_URL": base_url, "DPCLI_APP_KEY": app_key},
            timeout_seconds=timeout_seconds,
        )
    )
    created_folder_id = _find_id(created)
    if not created_folder_id:
        return None, {
            "action": "create_failed",
            "resolve_status": "not_found",
            "error": _extract_error(created) or "DeepParser folder create did not return a folder id.",
        }
    return created_folder_id, {
        "action": "created",
        "resolve_status": "not_found",
        "folder_id": created_folder_id,
    }


def _extract_error(value: Any) -> str | None:
    if isinstance(value, dict):
        error = value.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()
        for item in value.values():
            found = _extract_error(item)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = _extract_error(item)
            if found:
                return found
    return None


def _find_id(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("created_folder_id", "folder_id", "id"):
            found = str(value.get(key) or "").strip()
            if found:
                return found
        for item in value.values():
            found = _find_id(item)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = _find_id(item)
            if found:
                return found
    return None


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
    text, extracted = _read_workspace_text(path)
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
            "extracted": extracted,
        },
        ensure_ascii=False,
    )


def _read_workspace_text(path: Path) -> tuple[str, bool]:
    if path.suffix.lower() == ".docx":
        return _extract_docx_text(path), True
    return path.read_text(encoding="utf-8", errors="replace"), False


def _extract_docx_text(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            xml_bytes = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile):
        return path.read_text(encoding="utf-8", errors="replace")
    root = ElementTree.fromstring(xml_bytes)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{namespace}p"):
        parts = [node.text or "" for node in paragraph.iter(f"{namespace}t")]
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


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
