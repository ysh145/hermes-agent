from server.db import repository_from_url
from server.repositories import PlatformRepository
from server.repositories_postgres import PostgresRepository


def test_repository_from_url_uses_sqlite_for_paths(tmp_path):
    cm = repository_from_url(str(tmp_path / "state.sqlite3"))

    with cm as repo:
        assert isinstance(repo, PlatformRepository)


def test_repository_from_url_uses_postgres_for_postgresql_urls(monkeypatch):
    class FakeConnection:
        def close(self):
            pass

    def fake_connect(url):
        assert url == "postgresql://user:pass@localhost/hermes"
        return FakeConnection()

    monkeypatch.setattr("server.db._connect_postgres", fake_connect)

    cm = repository_from_url("postgresql://user:pass@localhost/hermes")

    with cm as repo:
        assert isinstance(repo, PostgresRepository)
