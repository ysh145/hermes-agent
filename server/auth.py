from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException


@dataclass(frozen=True, slots=True)
class TokenAuthenticator:
    token_map: dict[str, str]

    def user_for_authorization(self, authorization: str | None) -> str:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="missing bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        user_id = self.token_map.get(token)
        if user_id is None:
            raise HTTPException(status_code=401, detail="invalid bearer token")
        return user_id


def authorization_header(authorization: str | None = Header(default=None)) -> str | None:
    return authorization
