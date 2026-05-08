from server.executors.container import ContainerExecutor
from server.tenant_context import TenantContext, TenantRole


def test_container_executor_bootstrap_creates_workspace_runtime(tmp_path):
    executor = ContainerExecutor(tmp_path, image="hermes-agent:test")
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)

    runtime = executor.bootstrap(tenant)

    assert runtime.tenant == tenant
    assert runtime.hermes_home.is_dir()
    assert runtime.workspace_root.is_dir()
    assert runtime.env["HERMES_EXECUTOR"] == "container"
    assert runtime.env["HERMES_CONTAINER_IMAGE"] == "hermes-agent:test"
    assert runtime.env["TERMINAL_CWD"] == str(runtime.workspace_root)


def test_container_executor_docker_args_are_workspace_scoped(tmp_path):
    executor = ContainerExecutor(
        tmp_path,
        image="hermes-agent:test",
        network="none",
        memory_mb=1024,
        cpus=1.5,
    )
    tenant = TenantContext("org_1", "workspace_1", "user_1", TenantRole.ADMIN)
    runtime = executor.bootstrap(tenant)

    args = executor.docker_run_args(runtime, ["python", "-m", "server.agent_worker"])

    assert args[:3] == ["docker", "run", "--rm"]
    assert "--network=none" in args
    assert "--memory=1024m" in args
    assert "--cpus=1.5" in args
    assert any(str(runtime.workspace_root) in arg for arg in args)
    assert any(str(runtime.hermes_home) in arg for arg in args)
    assert "/workspace" in args
    assert any("/hermes_home" in arg for arg in args)
    assert args[-3:] == ["python", "-m", "server.agent_worker"]
