from __future__ import annotations

from plugins.deepparser.tools import call_dp_tool, list_workspace_files, parse_document, read_workspace_file
from server.tool_context import get_deepparser_context


def _resolve_context(kwargs):
    return kwargs.get("deepparser_context") or get_deepparser_context()


def register(ctx):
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
