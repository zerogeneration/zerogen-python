from __future__ import annotations

import math

import httpx

RETRY_AFTER_MAX_SECONDS = 60.0
"""The longest `Retry-After` worth waiting for; a longer one ends the retries."""


def retry_after(headers: httpx.Headers) -> float | None:
    """A response's `Retry-After`, when it gives one in seconds."""
    try:
        seconds = float(headers.get("retry-after", "nan"))
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None
