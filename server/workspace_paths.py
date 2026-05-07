from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WorkspacePathResolver:
    root: Path

    def __post_init__(self) -> None:
        root = Path(self.root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        object.__setattr__(self, "root", root)

    def resolve_for_read(self, relative_path: str) -> Path:
        return self._resolve(relative_path, create_parent=False)

    def resolve_for_write(self, relative_path: str) -> Path:
        path = self._resolve(relative_path, create_parent=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def _resolve(self, relative_path: str, *, create_parent: bool) -> Path:
        raw = Path(str(relative_path or ""))
        if raw.is_absolute():
            raise ValueError(f"path is outside workspace: {relative_path!r}")
        if any(part == ".." for part in raw.parts):
            raise ValueError(f"path is outside workspace: {relative_path!r}")
        candidate = self.root / raw
        if create_parent:
            candidate.parent.mkdir(parents=True, exist_ok=True)
        resolved = candidate.resolve(strict=False)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(f"path is outside workspace: {relative_path!r}") from exc
        return resolved
