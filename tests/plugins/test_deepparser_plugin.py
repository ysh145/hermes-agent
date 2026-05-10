import json
import zipfile
from pathlib import Path

from agent.display import _detect_tool_failure
from model_tools import get_tool_definitions
from plugins.deepparser import register
from plugins.deepparser.tools import (
    DeepParserToolContext,
    call_dp_tool,
    list_workspace_files,
    parse_document,
    read_workspace_file,
    upload_workspace_files,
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
        "extracted": False,
    }


def test_read_workspace_file_extracts_docx_text(tmp_path):
    class DocxRepository(FakeRepository):
        def get_file(self, org_id, workspace_id, file_id):
            record = super().get_file(org_id, workspace_id, file_id)
            return record | {
                "relative_path": "uploads/input.docx",
                "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            }

    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    with zipfile.ZipFile(workspace / "uploads" / "input.docx", "w") as archive:
        archive.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>项目推进计划</w:t></w:r></w:p>"
                "<w:p><w:r><w:t>下周完成知识库升级</w:t></w:r></w:p></w:body></w:document>"
            ),
        )
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=DocxRepository(),
        env={},
    )

    result = json.loads(read_workspace_file(ctx, file_id="file_1"))

    assert result["success"] is True
    assert result["text"] == "项目推进计划\n下周完成知识库升级"
    assert result["truncated"] is False
    assert result["extracted"] is True


def test_deepparser_toolset_excludes_broken_local_parse_tool():
    names = [
        tool["function"]["name"]
        for tool in get_tool_definitions(
            enabled_toolsets=["deepparser"],
            disabled_toolsets=["terminal", "file", "code_execution", "delegation"],
            quiet_mode=True,
        )
    ]

    assert "workspace_read_file" in names
    assert "deepparser_parse_document" not in names


def test_call_dp_tool_uses_vendored_cli_and_structured_args(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        calls.append(
            {
                "command": command,
                "check": check,
                "env": env,
                "timeout": timeout,
                "cwd": cwd,
            }
        )
        return type("Result", (), {"stdout": '{"ok": true, "result": {"authenticated": true}}', "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={"DPCLI_APP_KEY": "secret"},
    )

    result = json.loads(
        call_dp_tool(
            ctx,
            tool_name="auth_check",
            options={"skip_live_check": True, "body": ["a=b", "c=d"]},
            timeout_seconds=7,
        )
    )

    assert result["ok"] is True
    command = calls[0]["command"]
    assert command[:4] == [command[0], "-m", "dpcli.cli", "tool"]
    assert command[4:] == [
        "auth_check",
        "--skip-live-check",
        "--body",
        "a=b",
        "--body",
        "c=d",
        "--pretty",
    ]
    assert calls[0]["timeout"] == 7
    assert calls[0]["env"]["DPCLI_APP_KEY"] == "secret"
    assert "vendor/dp_cli" in calls[0]["env"]["PYTHONPATH"]


def test_call_dp_tool_respects_command_override(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        calls.append(command)
        return type("Result", (), {"stdout": '{"ok": true}', "stderr": ""})()

    monkeypatch.setenv("HERMES_DP_CLI_COMMAND", "dp")
    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    call_dp_tool(ctx, tool_name="auth_check", options={"dry_run": True})

    assert calls[0][:3] == ["dp", "tool", "auth_check"]


def test_call_dp_tool_rejects_unmodeled_shell_escape(tmp_path):
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(call_dp_tool(ctx, tool_name="call", options={}))

    assert result["success"] is False
    assert "not allowed" in result["error"]


def test_call_dp_tool_returns_structured_cli_errors(tmp_path, monkeypatch):
    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        raise __import__("subprocess").CalledProcessError(
            returncode=2,
            cmd=command,
            output="out",
            stderr="err",
        )

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(call_dp_tool(ctx, tool_name="auth_check"))

    assert result["success"] is False
    assert result["returncode"] == 2
    assert result["stdout"] == "out"
    assert result["stderr"] == "err"


def test_upload_workspace_files_uses_workspace_files_and_dpcli_runtime(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")
    calls = []

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        calls.append({"command": command, "env": env, "cwd": cwd})
        if command[3:5] == ["folder", "resolve"]:
            return type("Result", (), {"stdout": '{"success": false, "error": "not found"}', "stderr": ""})()
        if command[3:5] == ["folder", "create"]:
            return type(
                "Result",
                (),
                {"stdout": '{"ok": true, "response": {"created_folder_id": "folder_1"}}', "stderr": ""},
            )()
        source = Path(command[command.index("--source") + 1])
        report = Path(command[command.index("--report") + 1])
        assert (source / "input.txt").read_text(encoding="utf-8") == "hello"
        report.write_text('{"uploaded_count":1}', encoding="utf-8")
        return type("Result", (), {"stdout": '{"ok": true, "result": {"uploaded_count": 1}}', "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(
        upload_workspace_files(
            ctx,
            base_url="https://beta.deepparser.ai",
            app_key="secret",
            remote_folder_path="/hermes",
            private=True,
            wait_ready=True,
        )
    )

    assert result["success"] is True
    assert _detect_tool_failure("deepparser_upload_workspace_files", json.dumps(result, ensure_ascii=False))[0] is False
    assert result["remote_folder_id"] == "folder_1"
    assert result["files"][0]["file_id"] == "file_1"
    assert calls[0]["command"][3:5] == ["folder", "resolve"]
    assert calls[1]["command"][3:5] == ["folder", "resolve"]
    assert calls[2]["command"][3:5] == ["folder", "create"]
    command = calls[3]["command"]
    assert command[:4] == [command[0], "-m", "dpcli.cli", "tool"]
    assert command[4:] == [
        "folder_upload_tree",
        "--base-url",
        "https://beta.deepparser.ai",
        "--app-key",
        "secret",
        "--source",
        command[command.index("--source") + 1],
        "--folder-id",
        "folder_1",
        "--private",
        "--report",
        command[command.index("--report") + 1],
        "--trigger-parse",
        "--wait-ready",
        "--pretty",
    ]
    assert calls[3]["env"]["DPCLI_BASE_URL"] == "https://beta.deepparser.ai"
    assert calls[3]["env"]["DPCLI_APP_KEY"] == "secret"


def test_upload_workspace_files_rejects_unverifiable_dpcli_success(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        if command[3:5] == ["folder", "resolve"]:
            return type("Result", (), {"stdout": '{"ok": true, "response": {"id": "folder_1"}}', "stderr": ""})()
        return type("Result", (), {"stdout": '{"ok": true, "result": {"report_path": null}}', "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(
        upload_workspace_files(
            ctx,
            base_url="https://beta.deepparser.ai",
            app_key="secret",
            remote_folder_path="/hermes",
            private=True,
        )
    )

    assert result["success"] is False
    assert "cannot be verified" in result["deepparser"]["error"]
    assert _detect_tool_failure("deepparser_upload_workspace_files", json.dumps(result, ensure_ascii=False))[0] is True


def test_upload_workspace_files_stops_when_folder_create_has_no_id(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        if command[3:5] == ["folder", "resolve"]:
            return type("Result", (), {"stdout": '{"success": false, "error": "not found"}', "stderr": ""})()
        if command[3:5] == ["folder", "create"]:
            return type("Result", (), {"stdout": '{"ok": false, "error": "HTTP 404"}', "stderr": ""})()
        raise AssertionError("upload should not run without a verified folder_id")

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(
        upload_workspace_files(
            ctx,
            base_url="https://beta.deepparser.ai",
            app_key="secret",
            remote_folder_path="/hermes",
            private=True,
        )
    )

    assert result["success"] is False
    assert result["remote_folder_id"] is None
    assert result["folder_setup"]["action"] == "create_failed"
    assert "folder_id" in result["deepparser"]["error"]


def test_registered_upload_workspace_files_handler_uses_request_context(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        if "--report" in command:
            report = Path(command[command.index("--report") + 1])
            report.write_text('{"uploaded_count":1}', encoding="utf-8")
            return type("Result", (), {"stdout": '{"ok": true, "result": {"uploaded_count": 1}}', "stderr": ""})()
        return type("Result", (), {"stdout": '{"ok": true, "response": {"id": "folder_1"}}', "stderr": ""})()

    class FakePluginContext:
        def __init__(self):
            self.handlers = {}

        def register_tool(self, **kwargs):
            self.handlers[kwargs["name"]] = kwargs["handler"]

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    plugin_ctx = FakePluginContext()
    register(plugin_ctx)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    with deepparser_context(ctx):
        result = json.loads(
            plugin_ctx.handlers["deepparser_upload_workspace_files"](
                {
                    "base_url": "https://beta.deepparser.ai",
                    "app_key": "secret",
                    "remote_folder_path": "/hermes",
                }
            )
        )

    assert result["success"] is True


def test_upload_workspace_files_resolves_existing_folder_by_name_after_path_miss(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    (workspace / "uploads").mkdir(parents=True)
    (workspace / "uploads" / "input.txt").write_text("hello", encoding="utf-8")
    calls = []

    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        calls.append(command)
        if command[3:5] == ["folder", "resolve"] and "--path" in command:
            return type("Result", (), {"stdout": '{"success": false, "error": "not found"}', "stderr": ""})()
        if command[3:5] == ["folder", "resolve"] and "--name" in command:
            return type("Result", (), {"stdout": '{"ok": true, "response": {"id": "folder_by_name"}}', "stderr": ""})()
        return type("Result", (), {"stdout": '{"ok": true, "result": {"uploaded_count": 1}}', "stderr": ""})()

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(workspace),
        repository=FakeRepository(),
        env={},
    )

    result = json.loads(
        upload_workspace_files(
            ctx,
            base_url="https://beta.deepparser.ai",
            app_key="secret",
            remote_folder_path="/hermes",
            private=True,
        )
    )

    assert result["remote_folder_id"] == "folder_by_name"
    assert not any(command[3:5] == ["folder", "create"] for command in calls)
    upload_command = calls[-1]
    assert upload_command[upload_command.index("--folder-id") + 1] == "folder_by_name"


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


def test_registered_dp_tool_handler_uses_request_context(tmp_path, monkeypatch):
    def fake_run(command, check, capture_output, text, env, timeout, cwd):
        return type("Result", (), {"stdout": '{"ok": true, "result": {"authenticated": true}}', "stderr": ""})()

    class FakePluginContext:
        def __init__(self):
            self.handlers = {}

        def register_tool(self, **kwargs):
            self.handlers[kwargs["name"]] = kwargs["handler"]

    monkeypatch.setattr("plugins.deepparser.tools.subprocess.run", fake_run)
    plugin_ctx = FakePluginContext()
    register(plugin_ctx)
    ctx = DeepParserToolContext(
        tenant=TenantContext("org_1", "workspace_1", "user_1", TenantRole.MEMBER),
        paths=WorkspacePathResolver(tmp_path),
        repository=FakeRepository(),
        env={},
    )

    with deepparser_context(ctx):
        result = json.loads(
            plugin_ctx.handlers["deepparser_tool"](
                {"tool_name": "auth_check", "options": {"skip_live_check": True}},
            )
        )

    assert result["ok"] is True
