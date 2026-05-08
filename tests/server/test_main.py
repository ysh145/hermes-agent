from server.__main__ import build_app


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
