from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

Result = TypeVar("Result")


@dataclass(frozen=True)
class ByStatus(Generic[Result]):
    """Parses a response whose body depends on its status: `parse` gets the status and the
    JSON body, and returns a result built from one of `models`."""

    parse: Callable[[int, Any], Result]
    models: tuple[type[Any], ...]
