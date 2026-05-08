from server.__main__ import build_app, parse_args, resolve_database_url


def test_build_app_seeds_default_workspace(tmp_path):
    app = build_app(
        database_path=tmp_path / "state.sqlite3",
        tenant_base_dir=tmp_path / "tenants",
        token="token-user-1",
        user_id="user_1",
        org_id="org_1",
        workspace_ids=["workspace_1", "workspace_2"],
        use_echo_runner=True,
    )

    routes = {route.path for route in app.routes}
    assert "/health" in routes
    assert "/api/workspaces/{workspace_id}/chat" in routes
    assert "/api/workspaces/{workspace_id}/files" in routes


def test_parse_args_accepts_agent_toolset_options():
    args = parse_args(
        [
            "--model",
            "gpt-test",
            "--enable-toolset",
            "deepparser",
            "--disable-toolset",
            "web",
            "--provider",
            "kimi-coding",
            "--base-url",
            "https://example.test/v1",
            "--api-mode",
            "chat_completions",
        ]
    )

    assert args.model == "gpt-test"
    assert args.provider == "kimi-coding"
    assert args.base_url == "https://example.test/v1"
    assert args.api_mode == "chat_completions"
    assert args.enabled_toolsets == ["deepparser"]
    assert args.disabled_toolsets == ["web"]


def test_parse_args_accepts_container_executor_options():
    args = parse_args(
        [
            "--executor",
            "container",
            "--container-image",
            "hermes-agent:test",
            "--container-network",
            "none",
            "--container-memory-mb",
            "1024",
            "--container-cpus",
            "1.5",
        ]
    )

    assert args.executor == "container"
    assert args.container_image == "hermes-agent:test"
    assert args.container_network == "none"
    assert args.container_memory_mb == 1024
    assert args.container_cpus == 1.5


def test_parse_args_accepts_database_url():
    args = parse_args(["--database-url", "postgresql://user:pass@localhost/hermes"])

    assert args.database_url == "postgresql://user:pass@localhost/hermes"


def test_resolve_database_url_prefers_explicit_url(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_SAAS_DATABASE_URL", "postgresql://env")

    assert resolve_database_url(
        explicit_url="postgresql://explicit",
        database_path=tmp_path / "state.sqlite3",
    ) == "postgresql://explicit"


def test_resolve_database_url_uses_env_before_sqlite_path(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_SAAS_DATABASE_URL", "postgresql://env")

    assert resolve_database_url(
        explicit_url=None,
        database_path=tmp_path / "state.sqlite3",
    ) == "postgresql://env"


def test_resolve_database_url_falls_back_to_sqlite_path(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SAAS_DATABASE_URL", raising=False)

    assert resolve_database_url(
        explicit_url=None,
        database_path=tmp_path / "state.sqlite3",
    ) == str(tmp_path / "state.sqlite3")


def test_build_app_status_works_with_file_sqlite_repository(tmp_path):
    app = build_app(
        database_path=tmp_path / "state.sqlite3",
        tenant_base_dir=tmp_path / "tenants",
        token="token-user-1",
        user_id="user_1",
        org_id="org_1",
        workspace_ids=["workspace_1"],
        use_echo_runner=True,
    )

    from fastapi.testclient import TestClient

    client = TestClient(app)
    response = client.get("/api/status", headers={"Authorization": "Bearer token-user-1"})

    assert response.status_code == 200
    assert response.json()["workspaces"][0]["id"] == "workspace_1"
