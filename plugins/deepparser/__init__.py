from __future__ import annotations

from plugins.deepparser.tools import (
    call_dp_tool,
    list_workspace_files,
    parse_document,
    read_workspace_file,
    upload_workspace_files,
)
from server.tool_context import get_deepparser_context


def _resolve_context(kwargs):
    return kwargs.get("deepparser_context") or get_deepparser_context()


def register(ctx):
    ctx.register_tool(
        name="deepparser_upload_workspace_files",
        toolset="deepparser",
        schema={
            "name": "deepparser_upload_workspace_files",
            "description": (
                "Upload all files from the current SaaS workspace to a DeepParser private or shared folder. "
                "Use this when the user asks to upload workspace files to a DeepParser server. "
                "Pass the user's DeepParser base_url and app_key/API key directly; do not ask them to run shell commands."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "base_url": {
                        "type": "string",
                        "description": "DeepParser server base URL, for example https://beta.deepparser.ai.",
                    },
                    "app_key": {
                        "type": "string",
                        "description": "DeepParser API key/app key for DPCLI_APP_KEY authentication.",
                    },
                    "remote_folder_path": {
                        "type": "string",
                        "default": "/hermes",
                        "description": "Target folder path in DeepParser, for example /hermes under private datasets.",
                    },
                    "private": {
                        "type": "boolean",
                        "default": True,
                        "description": "Whether to resolve the target folder in the private dataset space.",
                    },
                    "ensure_remote_folder": {
                        "type": "boolean",
                        "default": True,
                        "description": "Resolve the folder first; if a simple one-level path is missing, create it before upload.",
                    },
                    "trigger_parse": {
                        "type": "boolean",
                        "default": True,
                        "description": "Whether to trigger parsing after upload.",
                    },
                    "wait_ready": {
                        "type": "boolean",
                        "default": False,
                        "description": "Whether to wait until parsing/vector tasks are ready.",
                    },
                    "timeout_seconds": {"type": "integer", "default": 900},
                },
                "required": ["base_url", "app_key", "remote_folder_path"],
            },
        },
        handler=lambda args, **kwargs: upload_workspace_files(
            _resolve_context(kwargs),
            base_url=args["base_url"],
            app_key=args["app_key"],
            remote_folder_path=args.get("remote_folder_path", "/hermes"),
            private=args.get("private", True),
            ensure_remote_folder=args.get("ensure_remote_folder", True),
            trigger_parse=args.get("trigger_parse", True),
            wait_ready=args.get("wait_ready", False),
            timeout_seconds=args.get("timeout_seconds", 900),
        ),
    )
    ctx.register_tool(
        name="deepparser_tool",
        toolset="deepparser",
        schema={
            "name": "deepparser_tool",
            "description": (
                "Call an allowed dp_cli agent-native `dp tool` command with structured options. "
                "Use this for DeepParser file, folder, RAG, memory, metadata, and chat workflows."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_name": {
                        "type": "string",
                        "enum": [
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
                        ],
                    },
                    "options": {"type": "object", "default": {}},
                    "timeout_seconds": {"type": "integer", "default": 120},
                },
                "required": ["tool_name"],
            },
        },
        handler=lambda args, **kwargs: call_dp_tool(
            _resolve_context(kwargs),
            tool_name=args["tool_name"],
            options=args.get("options", {}),
            timeout_seconds=args.get("timeout_seconds", 120),
        ),
    )
    ctx.register_tool(
        name="workspace_list_files",
        toolset="deepparser",
        schema={
            "name": "workspace_list_files",
            "description": "List files uploaded to the current SaaS workspace. Never reads host files.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
        handler=lambda args, **kwargs: list_workspace_files(_resolve_context(kwargs)),
    )
    ctx.register_tool(
        name="workspace_read_file",
        toolset="deepparser",
        schema={
            "name": "workspace_read_file",
            "description": "Read a text file uploaded to the current SaaS workspace by file_id. Never reads host files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {"type": "string"},
                    "max_chars": {"type": "integer", "default": 20000},
                },
                "required": ["file_id"],
            },
        },
        handler=lambda args, **kwargs: read_workspace_file(
            _resolve_context(kwargs),
            file_id=args["file_id"],
            max_chars=args.get("max_chars", 20000),
        ),
    )
    ctx.register_tool(
        name="deepparser_parse_document",
        toolset="deepparser",
        schema={
            "name": "deepparser_parse_document",
            "description": "Parse a workspace file with DeepParser by file_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_id": {"type": "string"},
                    "mode": {"type": "string", "default": "layout"},
                    "output_format": {"type": "string", "enum": ["json", "markdown"]},
                },
                "required": ["file_id", "output_format"],
            },
        },
        handler=lambda args, **kwargs: parse_document(
            _resolve_context(kwargs),
            file_id=args["file_id"],
            mode=args.get("mode", "layout"),
            output_format=args["output_format"],
        ),
    )
