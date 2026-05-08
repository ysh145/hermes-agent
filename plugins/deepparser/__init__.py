from __future__ import annotations

from plugins.deepparser.tools import list_workspace_files, parse_document, read_workspace_file
from server.tool_context import get_deepparser_context


def _resolve_context(kwargs):
    return kwargs.get("deepparser_context") or get_deepparser_context()


def register(ctx):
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
