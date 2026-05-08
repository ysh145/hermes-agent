from __future__ import annotations

import argparse
import os
from pathlib import Path

import uvicorn

from server.agent_runner import HermesAgentRunner
from server.app import create_app
from server.db import repository_from_url
from server.executors.container import ContainerExecutor
from server.executors.local_profile import LocalProfileExecutor
from server.runtime_pool import AgentRuntimePool


class EchoRunner:
    def run(self, tenant, message: str, session_id: str | None):
        text = f"{tenant.workspace_id}: {message}"
        yield {"event": "message.delta", "data": {"text": text}}
        yield {"event": "message.complete", "data": {"text": text}}


def _seed_default_data(repo, *, user_id: str, org_id: str, workspace_ids: list[str]) -> None:
    repo.upsert_user(user_id, f"{user_id}@local.hermes")
    repo.upsert_organization(org_id, org_id)
    repo.upsert_membership(org_id, user_id, "admin")
    for workspace_id in workspace_ids:
        repo.upsert_workspace(workspace_id, org_id, workspace_id)


def build_app(
    *,
    database_path: Path,
    database_url: str | None = None,
    tenant_base_dir: Path,
    token: str,
    user_id: str,
    org_id: str,
    workspace_ids: list[str],
    use_echo_runner: bool = False,
    model: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    api_mode: str | None = None,
    enabled_toolsets: list[str] | None = None,
    disabled_toolsets: list[str] | None = None,
    executor: str = "local",
    container_image: str = "hermes-agent:latest",
    container_network: str = "none",
    container_memory_mb: int = 2048,
    container_cpus: float = 1.0,
):
    resolved_database_url = resolve_database_url(explicit_url=database_url, database_path=database_path)
    if not _is_postgres_url(resolved_database_url):
        Path(resolved_database_url).parent.mkdir(parents=True, exist_ok=True)
    tenant_base_dir.mkdir(parents=True, exist_ok=True)
    repo_cm = repository_from_url(resolved_database_url)
    repo = repo_cm.__enter__()
    repo.apply_schema()
    _seed_default_data(repo, user_id=user_id, org_id=org_id, workspace_ids=workspace_ids)
    workspace_executor = (
        ContainerExecutor(
            tenant_base_dir,
            image=container_image,
            network=container_network,
            memory_mb=container_memory_mb,
            cpus=container_cpus,
        )
        if executor == "container"
        else LocalProfileExecutor(tenant_base_dir)
    )
    pool = AgentRuntimePool(workspace_executor)
    runner = (
        EchoRunner()
        if use_echo_runner
        else HermesAgentRunner(
            runtime_pool=pool,
            repository=repo,
            model=model,
            provider=provider,
            base_url=base_url,
            api_mode=api_mode,
            enabled_toolsets=enabled_toolsets,
            disabled_toolsets=disabled_toolsets,
        )
    )
    app = create_app(
        repository=repo,
        token_map={token: user_id},
        runtime_pool=pool,
        agent_runner=runner,
    )
    app.state.repository_context = repo_cm
    return app


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Hermes multi-tenant SaaS MVP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--database", type=Path, default=Path(".hermes-saas/state.sqlite3"))
    parser.add_argument("--database-url")
    parser.add_argument("--tenant-base-dir", type=Path, default=Path(".hermes-saas/tenants"))
    parser.add_argument("--token", default="token-user-1")
    parser.add_argument("--user-id", default="user_1")
    parser.add_argument("--org-id", default="org_1")
    parser.add_argument("--workspace", action="append", dest="workspaces")
    parser.add_argument("--model")
    parser.add_argument("--provider")
    parser.add_argument("--base-url")
    parser.add_argument("--api-mode")
    parser.add_argument("--enable-toolset", action="append", dest="enabled_toolsets")
    parser.add_argument("--disable-toolset", action="append", dest="disabled_toolsets")
    parser.add_argument("--executor", choices=("local", "container"), default="local")
    parser.add_argument("--container-image", default="hermes-agent:latest")
    parser.add_argument("--container-network", default="none")
    parser.add_argument("--container-memory-mb", type=int, default=2048)
    parser.add_argument("--container-cpus", type=float, default=1.0)
    parser.add_argument("--echo", action="store_true", help="Use an echo runner instead of AIAgent.")
    return parser.parse_args(argv)


def resolve_database_url(*, explicit_url: str | None, database_path: Path) -> str:
    if explicit_url:
        return explicit_url
    env_url = os.environ.get("HERMES_SAAS_DATABASE_URL", "").strip()
    if env_url:
        return env_url
    return str(database_path)


def _is_postgres_url(value: str) -> bool:
    return value.startswith("postgres://") or value.startswith("postgresql://")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    app = build_app(
        database_path=args.database,
        database_url=args.database_url,
        tenant_base_dir=args.tenant_base_dir,
        token=args.token,
        user_id=args.user_id,
        org_id=args.org_id,
        workspace_ids=args.workspaces or ["workspace_1", "workspace_2"],
        use_echo_runner=args.echo,
        model=args.model,
        provider=args.provider,
        base_url=args.base_url,
        api_mode=args.api_mode,
        enabled_toolsets=args.enabled_toolsets,
        disabled_toolsets=args.disabled_toolsets,
        executor=args.executor,
        container_image=args.container_image,
        container_network=args.container_network,
        container_memory_mb=args.container_memory_mb,
        container_cpus=args.container_cpus,
    )
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
