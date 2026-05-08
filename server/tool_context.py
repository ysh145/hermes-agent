from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, TypeVar

T = TypeVar("T")

_DEEPPARSER_CONTEXT: ContextVar[object | None] = ContextVar(
    "DEEPPARSER_CONTEXT",
    default=None,
)


def get_deepparser_context() -> object:
    ctx = _DEEPPARSER_CONTEXT.get()
    if ctx is None:
        raise RuntimeError("DeepParser tool context is not configured")
    return ctx


@contextmanager
def deepparser_context(ctx: object) -> Iterator[None]:
    token = _DEEPPARSER_CONTEXT.set(ctx)
    try:
        yield
    finally:
        _DEEPPARSER_CONTEXT.reset(token)
