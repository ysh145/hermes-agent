from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class TenantRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


def normalize_id(value: str, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"invalid {field}: {value!r}")
    normalized = value.strip()
    if not _SAFE_ID_RE.fullmatch(normalized):
        raise ValueError(f"invalid {field}: {value!r}")
    return normalized


@dataclass(frozen=True, slots=True)
class TenantContext:
    org_id: str
    workspace_id: str
    user_id: str
    role: TenantRole

    def __post_init__(self) -> None:
        object.__setattr__(self, "org_id", normalize_id(self.org_id, field="org_id"))
        object.__setattr__(
            self,
            "workspace_id",
            normalize_id(self.workspace_id, field="workspace_id"),
        )
        object.__setattr__(self, "user_id", normalize_id(self.user_id, field="user_id"))
        object.__setattr__(self, "role", TenantRole(self.role))

    @property
    def workspace_key(self) -> str:
        return f"{self.org_id}:{self.workspace_id}"

    @property
    def can_admin_workspace(self) -> bool:
        return self.role in {TenantRole.OWNER, TenantRole.ADMIN}

    @property
    def can_write_workspace(self) -> bool:
        return self.role in {TenantRole.OWNER, TenantRole.ADMIN, TenantRole.MEMBER}
