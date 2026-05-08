from __future__ import annotations

from plugins.deepparser.tools import parse_document


def register(ctx):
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
            kwargs["deepparser_context"],
            file_id=args["file_id"],
            mode=args.get("mode", "layout"),
            output_format=args["output_format"],
        ),
    )
