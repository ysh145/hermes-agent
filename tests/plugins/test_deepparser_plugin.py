import json
from pathlib import Path

from plugins.deepparser import register
from plugins.deepparser.tools import (
    DeepParserToolContext,
    list_workspace_files,
    parse_document,
    read_workspace_file,
)
from server.tenant_context import TenantContext, TenantRole
from server.tool_context import deepparser_context
from server.workspace_paths import WorkspacePathResolver


class FakeRepository:
    def list_files(self, org_id, workspace_id):
        assert org_id == "org_1"
        assert workspace_id == "workspace_1"
        return [
            {
                "id": "file_1",
                "relative_path": "uploads/input.txt",
                "content_type": "text/plain",
                "size_bytes": 5,
            }
        ]

    def get_file(self, org_id, workspace_id, file_id):
        assert org_id == "org_1"
        assert workspace_id == "workspace_1"
        assert file_id == "file_1"
        return {
            "id": "file_1",
            "relative_path": "uploads/input.txt",
            "content_type": "text/plain",
            "size_bytes": 5,
        }

    def create_file(self, **kwargs):
        self.created_file = kwargs


def test_parse_document_uses_file_id_and_workspace_path(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")
    calls = []

    def fake_run(command, check, capture_output, text, env):
        calls.append(command)
        output = Path(command[-1])
        output.write_text('{"text":"hello"}', encoding="utf-8")
        return type("Result", (), {"stdout": "ok", "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    repo = FakeRepository()
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=repo,
        env={"DP_API_KEY": "secret"},
    )

    result = json.loads(parse_document(ctx, file_id="file_1", mode="layout", output_format="json"))

    assert result["success"] is True
    assert calls[0][0] == "dp_cli"
    assert calls[0][1:4] == ["parse", "--mode", "layout"]
    assert repo.created_file["workspace_id"] == "workspace_1"
    assert repo.created_file["relative_path"].startswith("deepparser/")


def test_list_workspace_files_is_scoped_to_current_tenant(tmp_path):
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(list_workspace_files(ctx))

    assert result == {
        "success": True,
        "workspace_id": "workspace_1",
        "files": [
            {
                "id": "file_1",
                "relative_path": "uploads/input.txt",
                "content_type": "text/plain",
                "size_bytes": 5,
            }
        ],
    }


def test_read_workspace_file_reads_only_repository_file_id(tmp_path):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello workspace", encoding="utf-8")
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(read_workspace_file(ctx, file_id="file_1", max_chars=5))

    assert result == {
        "success": True,
        "file_id": "file_1",
        "relative_path": "uploads/input.txt",
        "content_type": "text/plain",
        "size_bytes": 5,
        "text": "hello",
        "truncated": True,
    }


def test_registered_handler_uses_request_scoped_deepparser_context(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")

    def fake_run(command, check, capture_output, text, env):
        output = Path(command[-1])
        output.write_text('{"text":"hello"}', encoding="utf-8")
        return type("Result", (), {"stdout": "ok", "stderr": ""})()

    class FakePluginContext:
        def register_tool(self, **kwargs):
            self.handler = kwargs["handler"]

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    plugin_ctx = FakePluginContext()
    register(plugin_ctx)
    repo = FakeRepository()
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=repo,
        env={"DP_API_KEY": "secret"},
    )

    with deepparser_context(ctx):
        result = json.loads(
            plugin_ctx.handler(
                {"file_id": "file_1", "mode": "layout", "output_format": "json"},
            )
        )

    assert result["success"] is True
    assert repo.created_file["workspace_id"] == "workspace_1"


def test_registered_workspace_list_files_handler_uses_request_context(tmp_path):
    class FakePluginContext:
        def __init__(self):
            self.handlers = {}

        def register_tool(self, **kwargs):
            self.handlers[kwargs["name"]] = kwargs["handler"]

    plugin_ctx = FakePluginContext()
    register(plugin_ctx)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    with deepparser_context(ctx):
        result = json.loads(plugin_ctx.handlers["workspace_list_files"]({}))

    assert result["success"] is True
    assert result["files"][0]["id"] == "file_1"


def test_registered_workspace_read_file_handler_uses_request_context(tmp_path):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello workspace", encoding="utf-8")

    class FakePluginContext:
        def __init__(self):
            self.handlers = {}

        def register_tool(self, **kwargs):
            self.handlers[kwargs["name"]] = kwargs["handler"]

    plugin_ctx = FakePluginContext()
    register(plugin_ctx)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    with deepparser_context(ctx):
        result = json.loads(plugin_ctx.handlers["workspace_read_file"]({"file_id": "file_1"}))

    assert result["success"] is True
    assert result["text"] == "hello workspace"
