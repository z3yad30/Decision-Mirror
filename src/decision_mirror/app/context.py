"""One service context per request.

The services used to be configured into module-level globals, so two requests in
flight at once shared one store and one set of collaborators, and a lock had to
serialise every request to keep them apart. A request now carries its own
context: its own database connection, its own collaborators, its own clock. The
globals remain as the process default for scripts, the CLI and tests that
configure the services once and run on one thread.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator


@dataclass
class ServiceContext:
    """Everything one request's service calls need, and nothing shared."""

    store: Any = None
    approval_pipeline: Any = None
    elicitation: Any = None
    advisor: Any = None
    ranker: Any = None
    describer: Any = None
    find_relevant: Any = None
    clock: Callable[[], Any] | None = None
    settings: Any = None
    model_version: str | None = None
    # Per-request scratch: the approval claim, so one decision is claimed once.
    extras: dict[str, Any] = field(default_factory=dict)


_current: ContextVar[ServiceContext | None] = ContextVar(
    "decision_mirror_service_context", default=None
)


def current() -> ServiceContext | None:
    """The context this call runs in, or None outside a request."""
    return _current.get()


@contextmanager
def active(context: ServiceContext) -> Iterator[ServiceContext]:
    """Run this block with ``context`` as the current one."""
    token = _current.set(context)
    try:
        yield context
    finally:
        _current.reset(token)


def value(name: str, default: Any = None) -> Any:
    """One field of the current context, or ``default`` when there is none."""
    context = _current.get()
    if context is None:
        return default
    found = getattr(context, name, None)
    return default if found is None else found
