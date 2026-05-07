from pathlib import Path

import pytest

from server.workspace_paths import WorkspacePathResolver


def test_resolver_allows_relative_paths_under_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    assert resolver.resolve_for_read("uploads/a.txt") == root / "uploads" / "a.txt"
    assert resolver.resolve_for_write("generated/out.txt") == root / "generated" / "out.txt"


@pytest.mark.parametrize("value", ["../secret.txt", "/etc/passwd", "uploads/../../x"])
def test_resolver_rejects_path_escape(tmp_path, value):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    with pytest.raises(ValueError, match="outside workspace"):
        resolver.resolve_for_read(value)


def test_resolver_rejects_symlink_escape(tmp_path):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (root / "link").symlink_to(outside, target_is_directory=True)
    resolver = WorkspacePathResolver(root)

    with pytest.raises(ValueError, match="outside workspace"):
        resolver.resolve_for_read("link/secret.txt")


def test_resolver_creates_parent_for_write(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    resolver = WorkspacePathResolver(root)

    path = resolver.resolve_for_write("generated/report.md")

    assert path.parent == root / "generated"
    assert path.parent.exists()


def test_resolver_write_does_not_create_parent_through_symlink_escape(tmp_path):
    root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    resolver = WorkspacePathResolver(root)

    with pytest.raises(ValueError, match="outside workspace"):
        resolver.resolve_for_write("link/newdir/file.txt")

    assert not (outside / "newdir").exists()
