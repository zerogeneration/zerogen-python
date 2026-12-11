from __future__ import annotations

import io
import json
import sys
import types
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import anyio
import anyio.to_thread
import httpx
import pytest
from conftest import MakeClient
from fakes import ME, Call, Fake, api_error, json_response, raises, run, run_body

import zerogen._login as login_module
from zerogen import (
    AsyncZeroGen,
    FileTokenStore,
    KeyringTokenStore,
    LoginError,
    ZeroGen,
    ZeroGenError,
    default_token_store,
    login,
    logout,
    start_login,
)
from zerogen._cli import main

API = "https://api.zerogen.com/v1"
ISSUER = "https://auth.zerogen.test"
TOKEN = f"{ISSUER}/oauth2/token"
REVOKE = f"{ISSUER}/oauth2/revoke"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
RESOURCE = {"resource": API, "authorization_servers": [ISSUER]}
SERVER = {
    "issuer": ISSUER,
    "device_authorization_endpoint": f"{ISSUER}/oauth2/device_authorization",
    "token_endpoint": TOKEN,
    "revocation_endpoint": REVOKE,
}
DEVICE = {
    "device_code": "device-code",
    "user_code": "ABCD-EFGH",
    "verification_uri": f"{ISSUER}/device",
    "verification_uri_complete": f"{ISSUER}/device?user_code=ABCD-EFGH",
    "expires_in": 300,
    "interval": 5,
}
SCOPES = (
    "openid offline_access models:read runs:read runs:create runs:cancel uploads:create "
    "account:read library:read library:organize external:import external:export"
)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(login_module, "_now", clock.time)
    monkeypatch.setattr(login_module, "_sleep", clock.sleep)
    return clock


def oauth_error(code: str, status: int = 400) -> httpx.Response:
    return json_response({"error": code, "error_description": f"{code} description"}, status)


def tokens(access: str, refresh: str | None = "r2", expires_in: int = 300) -> httpx.Response:
    body: dict[str, Any] = {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": expires_in,
    }
    if refresh is not None:
        body["refresh_token"] = refresh
    return json_response(body)


def form(call: Call) -> dict[str, str]:
    return dict(parse_qsl(call.body.decode()))


def http(fake: Fake, **options: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(fake.handle), **options)


def stored(store: FileTokenStore) -> dict[str, Any]:
    value = store.load()
    assert value is not None
    return json.loads(value)


def signed_in(
    path: Path, clock: Clock, *, access: str = "a1", expires_in: float = 300
) -> FileTokenStore:
    store = FileTokenStore(path)
    store.save(
        json.dumps(
            {
                "version": 1,
                "resource": API,
                "clientId": "client_1",
                "tokenEndpoint": TOKEN,
                "revocationEndpoint": REVOKE,
                "refreshToken": "r1",
                "accessToken": access,
                "expiresAt": clock.now + expires_in,
            }
        )
    )
    return store


def test_signs_in_with_a_device_code_and_stores_a_token_for_the_api(
    clock: Clock, tmp_path: Path
) -> None:
    fake = Fake(
        [
            json_response(RESOURCE),
            json_response(SERVER),
            json_response(DEVICE),
            oauth_error("authorization_pending"),
            oauth_error("slow_down"),
            tokens("device-token", "r1"),
            tokens("api-token", "r2"),
        ]
    )
    store = FileTokenStore(tmp_path / "login.json")
    device = start_login(
        client_id="client_1",
        token_store=store,
        http_client=http(fake, headers={"X-Caller": "secret"}, cookies={"session": "c"}),
    )
    assert device.user_code == "ABCD-EFGH"
    assert device.verification_uri_complete == DEVICE["verification_uri_complete"]
    device.wait()

    assert [call.url for call in fake.calls[:3]] == [
        "https://api.zerogen.com/.well-known/oauth-protected-resource/v1",
        f"{ISSUER}/.well-known/oauth-authorization-server",
        f"{ISSUER}/oauth2/device_authorization",
    ]
    assert form(fake.calls[2]) == {"client_id": "client_1", "scope": SCOPES}
    assert form(fake.calls[3]) == {
        "grant_type": DEVICE_GRANT,
        "device_code": "device-code",
        "client_id": "client_1",
    }
    assert clock.sleeps == [5, 5, 10]
    # The device flow's token names no API; a refresh naming the API's address replaces it.
    assert form(fake.calls[6]) == {
        "grant_type": "refresh_token",
        "refresh_token": "r1",
        "client_id": "client_1",
        "resource": API,
    }
    assert stored(store) | {"expiresAt": None} == {
        "version": 1,
        "resource": API,
        "clientId": "client_1",
        "tokenEndpoint": TOKEN,
        "revocationEndpoint": REVOKE,
        "refreshToken": "r2",
        "accessToken": "api-token",
        "expiresAt": None,
    }
    assert stored(store)["expiresAt"] == clock.now + 300
    for call in fake.calls:
        assert "x-caller" not in call.headers
        assert "cookie" not in call.headers
        assert "authorization" not in call.headers


@pytest.mark.parametrize(
    ("error", "code"), [("access_denied", "access_denied"), ("expired_token", "expired_token")]
)
def test_reports_a_refused_or_expired_code(
    clock: Clock, tmp_path: Path, error: str, code: str
) -> None:
    fake = Fake(
        [json_response(RESOURCE), json_response(SERVER), json_response(DEVICE), oauth_error(error)]
    )
    store = FileTokenStore(tmp_path / "login.json")
    device = start_login(client_id="client_1", token_store=store, http_client=http(fake))
    assert raises(LoginError, device.wait).code == code
    assert store.load() is None


def test_stops_waiting_when_the_code_expires(clock: Clock, tmp_path: Path) -> None:
    fake = Fake(
        [
            json_response(RESOURCE),
            json_response(SERVER),
            json_response({**DEVICE, "expires_in": 8}),
            oauth_error("authorization_pending"),
            oauth_error("authorization_pending"),
        ]
    )
    device = start_login(
        client_id="client_1",
        token_store=FileTokenStore(tmp_path / "login.json"),
        http_client=http(fake),
    )
    assert raises(LoginError, device.wait).code == "expired_token"
    assert clock.sleeps == [5, 5]


@pytest.mark.parametrize(
    "reply",
    [
        json_response({**RESOURCE, "resource": "https://api.elsewhere.test/v1"}),
        json_response({"resource": API, "authorization_servers": []}),
        api_error(404, "not_found"),
    ],
)
def test_refuses_an_api_that_offers_no_sign_in_for_its_address(reply: httpx.Response) -> None:
    fake = Fake([reply])
    error = raises(LoginError, lambda: start_login(client_id="client_1", http_client=http(fake)))
    assert error.code == "login_unavailable"
    assert len(fake.calls) == 1


def test_refuses_a_sign_in_server_with_an_insecure_endpoint() -> None:
    fake = Fake(
        [
            json_response(RESOURCE),
            json_response({**SERVER, "token_endpoint": "http://auth.zerogen.test/token"}),
        ]
    )
    error = raises(LoginError, lambda: start_login(client_id="client_1", http_client=http(fake)))
    assert error.code == "login_unavailable"


def test_uses_zerogens_own_app_for_the_address_and_mode(
    monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    monkeypatch.setattr(login_module, "_APPS", {API: {"live": "zg_live", "test": "zg_test"}})
    fake = Fake([json_response(RESOURCE), json_response(SERVER), json_response(DEVICE)])
    start_login(test=True, http_client=http(fake))
    assert form(fake.calls[2])["client_id"] == "zg_test"


@pytest.mark.parametrize(
    ("test", "client_id"),
    [(False, "client_01M9HXZHJ3R5A8GFD3842S48YY"), (True, "client_01M9HXZHR24R4301EHXACSX46F")],
    ids=["live", "test"],
)
def test_signs_in_to_production_with_zerogens_own_sdk_app(
    clock: Clock, test: bool, client_id: str
) -> None:
    fake = Fake([json_response(RESOURCE), json_response(SERVER), json_response(DEVICE)])
    start_login(test=test, http_client=http(fake))
    assert form(fake.calls[2])["client_id"] == client_id


def test_needs_a_client_id_where_zerogen_has_no_app(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login_module, "_APPS", {})
    fake = Fake([json_response(RESOURCE), json_response(SERVER)])
    error = raises(LoginError, lambda: start_login(http_client=http(fake)))
    assert error.code == "login_unavailable"
    assert len(fake.calls) == 2
    with pytest.raises(ValueError, match="not both"):
        start_login(test=True, client_id="client_1")


def test_login_prints_the_code_and_the_organization(clock: Clock, tmp_path: Path) -> None:
    me: dict[str, Any] = {
        **ME,
        "apiKey": None,
        "app": {"clientId": "client_1", "name": "ZeroGen SDK", "mode": "test", "scopes": []},
    }
    fake = Fake(
        [
            json_response(RESOURCE),
            json_response(SERVER),
            json_response(DEVICE),
            tokens("device-token", "r1"),
            tokens("api-token", "r2"),
            json_response(me),
        ]
    )
    output = io.StringIO()
    result = login(
        client_id="client_1",
        token_store=FileTokenStore(tmp_path / "login.json"),
        open_browser=False,
        http_client=http(fake),
        output=output,
    )
    assert result.app is not None
    assert result.app.client_id == "client_1"
    assert fake.calls[-1].headers["authorization"] == "Bearer api-token"
    assert output.getvalue() == (
        f"To sign in to ZeroGen, open {DEVICE['verification_uri_complete']}\n"
        "and confirm the code ABCD-EFGH.\n"
        "Signed in to Org in test mode.\n"
    )


def test_sends_a_stored_sign_ins_access_token_and_organization(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock)
    zerogen, calls = make_client(json_response(ME), token_store=store, organization="o2")
    run(zerogen.me())
    assert calls[0].headers["authorization"] == "Bearer a1"
    assert calls[0].headers["zerogen-organization"] == "o2"


def test_refreshes_an_expiring_token_before_the_request(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock, expires_in=30)
    zerogen, calls = make_client(tokens("a2", "r2"), json_response(ME), token_store=store)
    run(zerogen.me())
    assert calls[0].url == TOKEN
    assert form(calls[0]) == {
        "grant_type": "refresh_token",
        "refresh_token": "r1",
        "client_id": "client_1",
        "resource": API,
    }
    assert calls[1].headers["authorization"] == "Bearer a2"
    assert stored(store)["refreshToken"] == "r2"
    assert stored(store)["accessToken"] == "a2"


def test_keeps_the_refresh_token_when_a_refresh_returns_none(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock, expires_in=0)
    zerogen, _ = make_client(tokens("a2", None), json_response(ME), token_store=store)
    run(zerogen.me())
    assert stored(store)["refreshToken"] == "r1"


def test_refreshes_and_retries_once_when_the_api_refuses_the_token(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock)
    zerogen, calls = make_client(
        api_error(401, "invalid_token"),
        tokens("a2", "r2"),
        json_response(run_body()),
        token_store=store,
    )
    run(zerogen.runs.cancel("g1"))
    assert [call.headers["authorization"] for call in (calls[0], calls[2])] == [
        "Bearer a1",
        "Bearer a2",
    ]
    assert calls[0].headers["idempotency-key"] == calls[2].headers["idempotency-key"]


def test_gives_up_when_the_api_refuses_a_refreshed_token(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock)
    zerogen, calls = make_client(
        api_error(401, "invalid_token"),
        tokens("a2", "r2"),
        api_error(401, "invalid_token"),
        token_store=store,
    )
    assert raises(ZeroGenError, zerogen.me).code == "invalid_token"
    assert len(calls) == 3


def test_a_refused_refresh_ends_the_sign_in(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock, expires_in=0)
    zerogen, _ = make_client(oauth_error("invalid_grant"), token_store=store)
    assert raises(LoginError, zerogen.me).code == "login_ended"
    assert store.load() is None


def test_uses_a_token_another_process_refreshed_instead_of_refreshing_again(
    make_client: MakeClient, clock: Clock, tmp_path: Path
) -> None:
    path = tmp_path / "login.json"
    store = signed_in(path, clock, access="a1")

    def refused(request: httpx.Request) -> httpx.Response:
        signed_in(path, clock, access="a2")
        return api_error(401, "invalid_token")

    zerogen, calls = make_client(refused, json_response(ME), token_store=store)
    run(zerogen.me())
    assert [call.headers["authorization"] for call in calls] == ["Bearer a1", "Bearer a2"]


def test_takes_a_key_before_a_stored_sign_in(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    store = default_token_store(API)
    assert isinstance(store, FileTokenStore)
    signed_in(store.path, clock)
    monkeypatch.setenv("ZEROGEN_API_KEY", "zg_env_key")
    fake = Fake([json_response(ME), json_response(ME)])
    ZeroGen(http_client=http(fake)).me()
    monkeypatch.delenv("ZEROGEN_API_KEY")
    ZeroGen(http_client=http(fake)).me()
    assert [call.headers["authorization"] for call in fake.calls] == [
        "Bearer zg_env_key",
        "Bearer a1",
    ]


def test_an_explicit_token_store_wins_over_the_environments_key(
    monkeypatch: pytest.MonkeyPatch, clock: Clock, tmp_path: Path
) -> None:
    monkeypatch.setenv("ZEROGEN_API_KEY", "zg_env_key")
    fake = Fake([json_response(ME)])
    store = signed_in(tmp_path / "login.json", clock)
    run(
        AsyncZeroGen(
            token_store=store,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
        ).me()
    )
    assert fake.calls[0].headers["authorization"] == "Bearer a1"
    with pytest.raises(ValueError, match="not both"):
        ZeroGen(api_key="zg_key", token_store=store)


def test_refuses_to_start_without_a_key_or_a_sign_in(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("ZEROGEN_API_KEY", raising=False)
    with pytest.raises(ValueError, match="zerogen login"):
        ZeroGen()
    with pytest.raises(ValueError, match="zerogen login"):
        ZeroGen(token_store=FileTokenStore(tmp_path / "none.json"))


def test_logout_revokes_the_refresh_token_and_deletes_the_sign_in(
    clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock)
    fake = Fake([httpx.Response(200)])
    assert logout(token_store=store, http_client=http(fake)) is True
    assert fake.calls[0].url == REVOKE
    assert form(fake.calls[0]) == {
        "token": "r1",
        "token_type_hint": "refresh_token",
        "client_id": "client_1",
    }
    assert store.load() is None
    assert logout(token_store=store, http_client=http(fake)) is False


def test_logout_deletes_the_sign_in_when_revocation_fails(clock: Clock, tmp_path: Path) -> None:
    store = signed_in(tmp_path / "login.json", clock)
    fake = Fake([oauth_error("invalid_client", 401)])
    error = raises(LoginError, lambda: logout(token_store=store, http_client=http(fake)))
    assert error.code == "logout_incomplete"
    assert store.load() is None


def test_keeps_each_apis_sign_in_in_its_own_file(config_dir: Path) -> None:
    store = default_token_store("https://api.zerogen.com/v1/")
    assert isinstance(store, FileTokenStore)
    assert store.path == config_dir / "logins" / "api.zerogen.com_v1.json"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")
def test_stores_the_sign_in_where_only_its_user_can_read_it(tmp_path: Path) -> None:
    store = FileTokenStore(tmp_path / "logins" / "login.json")
    store.save("{}")
    assert store.path.stat().st_mode & 0o777 == 0o600
    assert store.path.parent.stat().st_mode & 0o777 == 0o700


def test_keeps_no_access_token_in_the_keychain(
    monkeypatch: pytest.MonkeyPatch, clock: Clock, tmp_path: Path
) -> None:
    saved: dict[tuple[str, str], str] = {}

    class PasswordDeleteError(Exception):
        pass

    def delete_password(service: str, account: str) -> None:
        if (service, account) not in saved:
            raise PasswordDeleteError
        del saved[(service, account)]

    def get_password(service: str, account: str) -> str | None:
        return saved.get((service, account))

    def set_password(service: str, account: str, value: str) -> None:
        saved[(service, account)] = value

    keyring = types.SimpleNamespace(
        get_password=get_password,
        set_password=set_password,
        delete_password=delete_password,
        errors=types.SimpleNamespace(PasswordDeleteError=PasswordDeleteError),
    )
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    store = KeyringTokenStore(API)
    source = signed_in(tmp_path / "login.json", clock)
    store.save(source.load() or "")
    kept = json.loads(saved[("zerogen", API)])
    assert kept["refreshToken"] == "r1"
    assert "accessToken" not in kept
    store.delete()
    store.delete()
    assert store.load() is None


def test_the_command_signs_out(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["logout"]) == 0
    assert capsys.readouterr().out == "Not signed in.\n"


def test_sends_a_sign_in_only_to_the_api_address_it_was_made_for(
    make_client: MakeClient, monkeypatch: pytest.MonkeyPatch, clock: Clock, tmp_path: Path
) -> None:
    monkeypatch.setenv("ZEROGEN_BASE_URL", "https://other.example/v1")
    store = signed_in(tmp_path / "login.json", clock, expires_in=0)
    before = store.load()
    zerogen, calls = make_client(token_store=store)
    error = raises(LoginError, zerogen.me)
    assert error.code == "login_ended"
    assert error.message == (
        f"The stored sign-in is for {API}, not https://other.example/v1. "
        "Sign in to https://other.example/v1."
    )
    # Nothing went out, not even a refresh, and the sign-in stays for its own address.
    assert calls == []
    assert store.load() == before


def test_waits_as_long_as_the_sign_in_servers_retry_after(clock: Clock) -> None:
    def limited(seconds: int) -> httpx.Response:
        return json_response({"error": "rate_limited"}, 429, headers={"Retry-After": str(seconds)})

    fake = Fake(
        [limited(10), json_response(RESOURCE), json_response(SERVER), json_response(DEVICE)]
    )
    start_login(client_id="client_1", http_client=http(fake))
    assert clock.sleeps == [10]

    clock.sleeps.clear()
    fake = Fake([json_response(RESOURCE), json_response(SERVER), limited(61)])
    error = raises(LoginError, lambda: start_login(client_id="client_1", http_client=http(fake)))
    assert error.code == "login_failed"
    assert clock.sleeps == []
    assert len(fake.calls) == 3


def test_waiting_for_a_refresh_holds_one_worker_thread_per_client(
    clock: Clock, tmp_path: Path
) -> None:
    store = signed_in(tmp_path / "login.json", clock, expires_in=0)
    fake = Fake([tokens("a2", "r2"), *(json_response(ME) for _ in range(5))])

    async def main() -> None:
        # Fewer worker threads than requests waiting for the refresh.
        anyio.to_thread.current_default_thread_limiter().total_tokens = 2
        zerogen = AsyncZeroGen(
            token_store=store,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
        )
        with anyio.fail_after(10):
            async with anyio.create_task_group() as group:
                for _ in range(5):
                    group.start_soon(zerogen.me)

    anyio.run(main)
    assert [call.url for call in fake.calls].count(TOKEN) == 1
