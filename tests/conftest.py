from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import httpx
import pytest
from fakes import Call, Client, Fake, Reply

from zerogen import AsyncZeroGen, TokenStore, ZeroGen


class MakeClient(Protocol):
    def __call__(
        self,
        *replies: Reply,
        max_retries: int = 2,
        default_headers: dict[str, str] | None = None,
        user_agent: str | None = None,
        http_options: dict[str, Any] | None = None,
        token_store: TokenStore | None = None,
        organization: str | None = None,
    ) -> tuple[Client, list[Call]]: ...


@pytest.fixture(params=["sync", "async"])
def make_client(request: pytest.FixtureRequest) -> MakeClient:
    """Makes a ZeroGen or an AsyncZeroGen, once each, that sends to a scripted transport."""

    def make(
        *replies: Reply,
        max_retries: int = 2,
        default_headers: dict[str, str] | None = None,
        user_agent: str | None = None,
        http_options: dict[str, Any] | None = None,
        token_store: TokenStore | None = None,
        organization: str | None = None,
    ) -> tuple[Client, list[Call]]:
        api_key = "zg_test_key" if token_store is None else None
        fake = Fake(replies)
        transport = httpx.MockTransport(fake.handle)
        if request.param == "sync":
            client: Client = ZeroGen(
                api_key=api_key,
                token_store=token_store,
                organization=organization,
                max_retries=max_retries,
                default_headers=default_headers,
                user_agent=user_agent,
                http_client=httpx.Client(transport=transport, **(http_options or {})),
            )
        else:
            client = AsyncZeroGen(
                api_key=api_key,
                token_store=token_store,
                organization=organization,
                max_retries=max_retries,
                default_headers=default_headers,
                user_agent=user_agent,
                http_client=httpx.AsyncClient(transport=transport, **(http_options or {})),
            )
        return client, fake.calls

    return make


@pytest.fixture
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    def backoff(attempt: int) -> float:
        return 0.0

    monkeypatch.setattr("zerogen._client._backoff", backoff)


@pytest.fixture(autouse=True)
def config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Keeps each test's stored sign-ins in its own folder, never the keychain or the user's."""
    folder = tmp_path / "config"
    monkeypatch.setattr("zerogen._login._config_dir", lambda: folder)
    monkeypatch.setattr("zerogen._login._keyring_usable", lambda: False)
    return folder
