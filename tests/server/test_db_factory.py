from server.db import repository_from_url
from server.repositories import PlatformRepository


def test_repository_from_url_uses_sqlite_for_paths(tmp_path):
    cm = repository_from_url(str(tmp_path / "state.sqlite3"))

    with cm as repo:
        assert isinstance(repo, PlatformRepository)


def test_repository_from_url_rejects_postgres_until_driver_adapter_exists():
    cm = repository_from_url("postgresql://user:pass@localhost/hermes")

    try:
        cm.__enter__()
    except RuntimeError as exc:
        assert "Postgres repository adapter is not implemented" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")
