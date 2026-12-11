"""Sign in with ZeroGen: a person signs in through a browser with a device code, and a client
sends their access token in place of an API key (ADR-0040)."""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import re
import sys
import time
import webbrowser
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, TextIO, cast

import anyio
import anyio.to_thread
import httpx

from ._errors import ZeroGenConnectionError
from ._retry import RETRY_AFTER_MAX_SECONDS, retry_after

if TYPE_CHECKING:
    from .types import Me

_SCOPES = (
    "models:read",
    "runs:read",
    "runs:create",
    "runs:cancel",
    "uploads:create",
    "account:read",
    "library:read",
    "library:organize",
    "external:import",
    "external:export",
)
"""What `login` asks for by default: every API scope but `library:delete`, which ZeroGen's own
apps aren't registered for."""

_APPS: dict[str, dict[str, str]] = {
    "https://api.zerogen.com/v1": {
        "live": "client_01M9HXZHJ3R5A8GFD3842S48YY",
        "test": "client_01M9HXZHR24R4301EHXACSX46F",
    },
}
"""ZeroGen's own apps' client IDs for each API address, live and test, which `login` uses
without a `client_id`."""

_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
_REFRESH_EARLY_SECONDS = 60.0
_TIMEOUT_SECONDS = 30.0
_ATTEMPTS = 3

_now = time.time
_sleep = time.sleep


class LoginError(Exception):
    """Signing in failed or was refused, or a stored sign-in ended.

    `code` is stable: `login_unavailable` (the API address offers no sign-in for this app),
    `access_denied`, `expired_token` (the code expired before anyone confirmed it),
    `login_failed` (the sign-in server refused for another reason), `login_ended` (the stored
    sign-in was signed out, can't be read, or is for another API address; sign in again) and
    `logout_incomplete`.
    """

    code: str
    message: str

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"


class TokenStore(Protocol):
    """Where a sign-in's tokens are kept, as JSON text. A client refreshes inside `lock`, which
    keeps other processes from refreshing the same sign-in at once, since each refresh replaces
    the refresh token."""

    def load(self) -> str | None: ...

    def save(self, value: str) -> None: ...

    def delete(self) -> None: ...

    def lock(self) -> contextlib.AbstractContextManager[None]: ...


class FileTokenStore:
    """Keeps a sign-in in a file that only its user can read, and locks it with a file beside
    it. On Windows the file takes its folder's permissions instead, so keep it in a folder
    that only its user can read, such as one in `%APPDATA%`."""

    path: Path

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def load(self) -> str | None:
        try:
            return self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    def save(self, value: str) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = self.path.with_name(self.path.name + ".partial")
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(value)
        os.replace(partial, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)

    def lock(self) -> contextlib.AbstractContextManager[None]:
        return _file_lock(self.path.with_name(self.path.name + ".lock"))


class KeyringTokenStore:
    """Keeps a sign-in in the operating system's keychain through the `keyring` package, which
    `pip install "zerogen[keyring]"` installs. It keeps no access token, which can pass Windows
    Credential Manager's size limit, so each process refreshes once when it starts."""

    service = "zerogen"

    def __init__(self, base_url: str | None = None) -> None:
        from ._client import resolve_base_url

        self._account = resolve_base_url(base_url)
        self._keyring: Any = importlib.import_module("keyring")
        self._lock = _logins_dir() / f"{_slug(self._account)}.lock"

    def load(self) -> str | None:
        value = self._keyring.get_password(self.service, self._account)
        return value if isinstance(value, str) else None

    def save(self, value: str) -> None:
        stored = {
            name: field
            for name, field in json.loads(value).items()
            if name not in ("accessToken", "expiresAt")
        }
        self._keyring.set_password(self.service, self._account, json.dumps(stored))

    def delete(self) -> None:
        with contextlib.suppress(self._keyring.errors.PasswordDeleteError):
            self._keyring.delete_password(self.service, self._account)

    def lock(self) -> contextlib.AbstractContextManager[None]:
        return _file_lock(self._lock)


def default_token_store(base_url: str | None = None) -> TokenStore:
    """The store `login`, `logout` and clients use for `base_url` when they're given none: the
    keychain when the `keyring` package is installed and finds one, otherwise a file only the
    user can read in their configuration folder."""
    from ._client import resolve_base_url

    resource = resolve_base_url(base_url)
    if _keyring_usable():
        return KeyringTokenStore(resource)
    return FileTokenStore(_logins_dir() / f"{_slug(resource)}.json")


class DeviceLogin:
    """A sign-in waiting for its person. Show them `user_code` and `verification_uri`, or open
    `verification_uri_complete`, where the code is filled in, then call `wait`."""

    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_at: float
    """When the code expires, in seconds since the epoch."""

    def __init__(
        self,
        body: Mapping[str, Any],
        *,
        server: _Server,
        client_id: str,
        store: TokenStore,
        http_client: httpx.Client | None,
    ) -> None:
        self.user_code = _text(body, "user_code")
        self.verification_uri = _text(body, "verification_uri")
        complete = body.get("verification_uri_complete")
        self.verification_uri_complete = (
            complete if isinstance(complete, str) else self.verification_uri
        )
        expires_in = body.get("expires_in")
        self.expires_at = _now() + (
            float(expires_in) if isinstance(expires_in, (int, float)) else 600.0
        )
        interval = body.get("interval")
        self._interval = float(interval) if isinstance(interval, (int, float)) else 5.0
        self._device_code = _text(body, "device_code")
        self._server = server
        self._client_id = client_id
        self._store = store
        self._http_client = http_client

    def wait(self) -> None:
        """Waits until the person confirms the code, then stores the sign-in. Raises
        `LoginError` when they refuse or the code expires."""
        with _http(self._http_client) as http:
            while True:
                _sleep(self._interval)
                response = _post(
                    http,
                    self._server.token_endpoint,
                    {
                        "grant_type": _DEVICE_GRANT,
                        "device_code": self._device_code,
                        "client_id": self._client_id,
                    },
                )
                error = _oauth_error(response)
                if error == "slow_down":
                    self._interval += 5.0
                if error in ("authorization_pending", "slow_down") and _now() < self.expires_at:
                    continue
                if error == "access_denied":
                    raise LoginError("The sign-in was refused.", code="access_denied")
                if error in ("authorization_pending", "slow_down", "expired_token"):
                    raise LoginError(
                        "The code expired before anyone confirmed it. Sign in again.",
                        code="expired_token",
                    )
                if error is not None:
                    raise _refused(response, "finish signing in")
                refresh_token = _json(response).get("refresh_token")
                if not isinstance(refresh_token, str):
                    raise LoginError(
                        "The sign-in server returned no refresh token.", code="login_failed"
                    )
                # The device flow's token names the environment's client ID, which the API
                # refuses; a refresh that names the API's address gets one for the API.
                tokens = _Tokens(
                    resource=self._server.resource,
                    client_id=self._client_id,
                    token_endpoint=self._server.token_endpoint,
                    revocation_endpoint=self._server.revocation_endpoint,
                    refresh_token=refresh_token,
                )
                tokens = tokens.refreshed(_post(http, tokens.token_endpoint, tokens.refresh_form()))
                with self._store.lock():
                    self._store.save(tokens.dump())
                return


def start_login(
    *,
    base_url: str | None = None,
    test: bool = False,
    client_id: str | None = None,
    scopes: Sequence[str] | None = None,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> DeviceLogin:
    """Starts signing in with a device code, for an app that shows the code itself; `login`
    shows it in a terminal.

    Args:
        base_url: The API's address. Defaults to the `ZEROGEN_BASE_URL` environment variable,
            then `https://api.zerogen.com/v1`.
        test: Sign in with ZeroGen's test app, whose requests run as a test key's do.
        client_id: Your own app's client ID, in place of ZeroGen's. Its registration sets
            its mode, so don't pass `test` with it.
        scopes: The API scopes to ask for. Defaults to every scope but `library:delete`.
        token_store: Where to keep the sign-in. Defaults to `default_token_store(base_url)`.
        http_client: An `httpx.Client` to send requests with. Signing in doesn't close it.
    """
    from ._client import resolve_base_url

    if test and client_id is not None:
        raise ValueError("Pass test or client_id, not both.")
    resource = resolve_base_url(base_url)
    with _http(http_client) as http:
        server = _discover(http, resource)
        app = client_id or _APPS.get(server.resource, {}).get("test" if test else "live")
        if not app:
            raise LoginError(
                f"ZeroGen has no app that signs in to {server.resource}"
                + (" in test mode" if test else "")
                + "; pass your app's client_id.",
                code="login_unavailable",
            )
        response = _post(
            http,
            server.device_endpoint,
            {
                "client_id": app,
                "scope": " ".join(("openid", "offline_access", *(scopes or _SCOPES))),
            },
        )
        if _oauth_error(response) is not None:
            raise _refused(response, "start signing in")
        body = _json(response)
    return DeviceLogin(
        body,
        server=server,
        client_id=app,
        store=token_store if token_store is not None else default_token_store(resource),
        http_client=http_client,
    )


def login(
    *,
    base_url: str | None = None,
    test: bool = False,
    client_id: str | None = None,
    scopes: Sequence[str] | None = None,
    token_store: TokenStore | None = None,
    open_browser: bool = True,
    http_client: httpx.Client | None = None,
    output: TextIO | None = None,
) -> Me:
    """Signs in through a browser with a device code, and returns `/v1/me` for the sign-in.

    It prints the code and a link to `output` (standard error by default) and opens the link
    when this machine can show a browser. Confirm the code in any browser, on any machine.
    Clients then use the sign-in when they're given no API key and `ZEROGEN_API_KEY` isn't set.
    Takes `start_login`'s arguments, and `open_browser`.
    """
    from ._client import ZeroGen, resolve_base_url

    output = output if output is not None else sys.stderr
    resource = resolve_base_url(base_url)
    store = token_store if token_store is not None else default_token_store(resource)
    device = start_login(
        base_url=resource,
        test=test,
        client_id=client_id,
        scopes=scopes,
        token_store=store,
        http_client=http_client,
    )
    print(
        f"To sign in to ZeroGen, open {device.verification_uri_complete}\n"
        f"and confirm the code {device.user_code}.",
        file=output,
    )
    if open_browser and _can_open_browser():
        with contextlib.suppress(Exception):
            webbrowser.open(device.verification_uri_complete)
    device.wait()
    with ZeroGen(base_url=resource, token_store=store, http_client=http_client) as client:
        me = client.me()
    mode = " in test mode" if me.app is not None and me.app.mode == "test" else ""
    print(f"Signed in to {me.organization.name}{mode}.", file=output)
    if os.environ.get("ZEROGEN_API_KEY"):
        print("ZEROGEN_API_KEY is set, and clients use it before this sign-in.", file=output)
    return me


def logout(
    *,
    base_url: str | None = None,
    token_store: TokenStore | None = None,
    http_client: httpx.Client | None = None,
) -> bool:
    """Signs out on this machine: deletes the stored sign-in and revokes its refresh token.
    Returns False when there was none. It doesn't end the sign-in on the person's other
    machines; ZeroGen's Settings does.

    Raises `LoginError` with `logout_incomplete` when the sign-in server doesn't confirm the
    revocation, after deleting the sign-in."""
    store = token_store if token_store is not None else default_token_store(base_url)
    with store.lock():
        stored = store.load()
        if stored is None:
            return False
        store.delete()
    try:
        tokens = _Tokens.parse(stored)
    except LoginError:
        return True
    if tokens.revocation_endpoint is None:
        return True
    try:
        with _http(http_client) as http:
            response = _post(
                http,
                tokens.revocation_endpoint,
                {
                    "token": tokens.refresh_token,
                    "token_type_hint": "refresh_token",
                    "client_id": tokens.client_id,
                },
            )
    except ZeroGenConnectionError as error:
        raise _logout_incomplete() from error
    if not response.is_success:
        raise _logout_incomplete()
    return True


class Login:
    """A stored sign-in that a client sends as its credential. It refreshes the access token
    before it expires, and when the API refuses it, one process at a time."""

    def __init__(self, store: TokenStore, resource: str) -> None:
        """`resource` is the client's API address, the only one its sign-in may be for."""
        self.store = store
        self._resource = resource
        self._tokens: _Tokens | None = None
        # One task at a time waits for the store's lock in a worker thread, so waiters can't
        # take every thread that the task holding the lock needs to finish.
        self._waiting = anyio.Lock()

    def token(self, http: httpx.Client, stale: str | None = None) -> str:
        """A current access token other than `stale`, refreshing it when needed."""
        current = self._current(stale)
        if current is not None:
            return current
        with self.store.lock():
            tokens = self._reload()
            current = self._current(stale)
            if current is not None:
                return current
            return self._save(tokens, _post(http, tokens.token_endpoint, tokens.refresh_form()))

    async def token_async(self, http: httpx.AsyncClient, stale: str | None = None) -> str:
        """`token`, for an asynchronous client."""
        current = self._current(stale)
        if current is not None:
            return current
        async with self._waiting:
            current = self._current(stale)
            if current is not None:
                return current
            lock = self.store.lock()
            await anyio.to_thread.run_sync(lock.__enter__)
            try:
                tokens = await anyio.to_thread.run_sync(self._reload)
                current = self._current(stale)
                if current is not None:
                    return current
                response = await _post_async(http, tokens.token_endpoint, tokens.refresh_form())
                return await anyio.to_thread.run_sync(self._save, tokens, response)
            finally:
                with anyio.CancelScope(shield=True):
                    await anyio.to_thread.run_sync(lock.__exit__, None, None, None)

    def _current(self, stale: str | None) -> str | None:
        token = self._tokens.fresh() if self._tokens is not None else None
        return token if token != stale else None

    def _reload(self) -> _Tokens:
        stored = self.store.load()
        if stored is None:
            self._tokens = None
            raise _ended()
        tokens = _Tokens.parse(stored)
        # A sign-in names the address it was made for, and its tokens go only there.
        if tokens.resource != self._resource:
            self._tokens = None
            raise LoginError(
                f"The stored sign-in is for {tokens.resource}, not {self._resource}. "
                f"Sign in to {self._resource}.",
                code="login_ended",
            )
        self._tokens = tokens
        return tokens

    def _save(self, tokens: _Tokens, response: httpx.Response) -> str:
        try:
            refreshed = tokens.refreshed(response)
        except LoginError as error:
            if error.code == "login_ended":
                self.store.delete()
                self._tokens = None
            raise
        self.store.save(refreshed.dump())
        self._tokens = refreshed
        return cast("str", refreshed.access_token)


@dataclass(frozen=True)
class _Server:
    resource: str
    device_endpoint: str
    token_endpoint: str
    revocation_endpoint: str | None


@dataclass(frozen=True)
class _Tokens:
    resource: str
    client_id: str
    token_endpoint: str
    revocation_endpoint: str | None
    refresh_token: str
    access_token: str | None = None
    expires_at: float | None = None

    def fresh(self) -> str | None:
        if self.access_token is None or self.expires_at is None:
            return None
        return self.access_token if self.expires_at - _REFRESH_EARLY_SECONDS > _now() else None

    def refresh_form(self) -> dict[str, str]:
        # Every refresh names the API's address: without it the token names the client ID.
        return {
            "grant_type": "refresh_token",
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
            "resource": self.resource,
        }

    def refreshed(self, response: httpx.Response) -> _Tokens:
        error = _oauth_error(response)
        if error == "invalid_grant":
            raise _ended()
        if error is not None:
            raise _refused(response, "refresh the sign-in")
        body = _json(response)
        refresh_token = body.get("refresh_token")
        expires_in = body.get("expires_in")
        return _Tokens(
            resource=self.resource,
            client_id=self.client_id,
            token_endpoint=self.token_endpoint,
            revocation_endpoint=self.revocation_endpoint,
            refresh_token=refresh_token if isinstance(refresh_token, str) else self.refresh_token,
            access_token=_text(body, "access_token"),
            expires_at=_now()
            + (float(expires_in) if isinstance(expires_in, (int, float)) else 300.0),
        )

    def dump(self) -> str:
        return json.dumps(
            {
                "version": 1,
                "resource": self.resource,
                "clientId": self.client_id,
                "tokenEndpoint": self.token_endpoint,
                "revocationEndpoint": self.revocation_endpoint,
                "refreshToken": self.refresh_token,
                "accessToken": self.access_token,
                "expiresAt": self.expires_at,
            }
        )

    @classmethod
    def parse(cls, stored: str) -> _Tokens:
        try:
            value = json.loads(stored)
            data = cast("dict[str, Any]", value) if isinstance(value, dict) else {}
            if data.get("version") != 1:
                raise ValueError
            revocation = data.get("revocationEndpoint")
            access = data.get("accessToken")
            expires = data.get("expiresAt")
            return cls(
                resource=_text(data, "resource"),
                client_id=_text(data, "clientId"),
                token_endpoint=_text(data, "tokenEndpoint"),
                revocation_endpoint=revocation if isinstance(revocation, str) else None,
                refresh_token=_text(data, "refreshToken"),
                access_token=access if isinstance(access, str) else None,
                expires_at=float(expires) if isinstance(expires, (int, float)) else None,
            )
        except (ValueError, LoginError):
            raise LoginError(
                "The stored sign-in can't be read. Sign in again.", code="login_ended"
            ) from None


def _discover(http: httpx.Client, resource: str) -> _Server:
    """Finds the API's sign-in server from its RFC 9728 metadata, which must name exactly
    `resource`, so a token for one address is never sent to another."""
    url = httpx.URL(resource)
    metadata = _get(
        http, url.copy_with(path="/.well-known/oauth-protected-resource" + url.path, query=None)
    )
    servers = metadata.get("authorization_servers") if metadata else None
    if (
        metadata is None
        or metadata.get("resource") != resource
        or not isinstance(servers, list)
        or not servers
        or not isinstance(servers[0], str)
    ):
        raise LoginError(
            f"{resource} doesn't offer Sign in with ZeroGen. Use an API key.",
            code="login_unavailable",
        )
    issuer = servers[0]
    server = _get(http, httpx.URL(issuer.rstrip("/") + "/.well-known/oauth-authorization-server"))
    if server is None or server.get("issuer") != issuer:
        raise LoginError(f"{issuer} isn't a sign-in server.", code="login_unavailable")
    revocation = server.get("revocation_endpoint")
    return _Server(
        resource=resource,
        device_endpoint=_endpoint(server, "device_authorization_endpoint"),
        token_endpoint=_endpoint(server, "token_endpoint"),
        revocation_endpoint=_endpoint(server, "revocation_endpoint") if revocation else None,
    )


def _endpoint(metadata: Mapping[str, Any], name: str) -> str:
    value = metadata.get(name)
    if not isinstance(value, str) or not _secure(httpx.URL(value)):
        raise LoginError(f"The sign-in server has no usable {name}.", code="login_unavailable")
    return value


def _secure(url: httpx.URL) -> bool:
    return url.scheme == "https" or (
        url.scheme == "http" and (url.host == "localhost" or url.host.endswith(".localhost"))
    )


def _get(http: httpx.Client, url: httpx.URL) -> dict[str, Any] | None:
    response = _send(
        http,
        httpx.Request("GET", url, headers={"Accept": "application/json"}, extensions=_timeout()),
    )
    if not response.is_success:
        return None
    try:
        body = response.json()
    except ValueError:
        return None
    return cast("dict[str, Any]", body) if isinstance(body, dict) else None


def _post(http: httpx.Client, url: str, form: Mapping[str, str]) -> httpx.Response:
    return _send(http, _form_request(url, form))


async def _post_async(http: httpx.AsyncClient, url: str, form: Mapping[str, str]) -> httpx.Response:
    request = _form_request(url, form)
    for attempt in range(_ATTEMPTS):
        try:
            response = await http.send(request, auth=None, follow_redirects=False)
            await response.aread()
        except httpx.TransportError as error:
            if attempt == _ATTEMPTS - 1:
                raise _unreachable() from error
        else:
            if not _retryable(response) or attempt == _ATTEMPTS - 1:
                return response
            wait = _wait(response, attempt)
            if wait is None:
                return response
            await anyio.sleep(wait)
            continue
        await anyio.sleep(_backoff(attempt))
    raise AssertionError("unreachable")


def _send(http: httpx.Client, request: httpx.Request) -> httpx.Response:
    """Sends `request` with none of `http`'s own headers, cookies or auth, which belong to the
    caller's requests and not to the sign-in server, retrying connection errors, 429 and 5xx. A
    retry waits as long as `Retry-After` asks, and none follows a longer wait than a minute."""
    for attempt in range(_ATTEMPTS):
        try:
            response = http.send(request, auth=None, follow_redirects=False)
            response.read()
        except httpx.TransportError as error:
            if attempt == _ATTEMPTS - 1:
                raise _unreachable() from error
        else:
            if not _retryable(response) or attempt == _ATTEMPTS - 1:
                return response
            wait = _wait(response, attempt)
            if wait is None:
                return response
            _sleep(wait)
            continue
        _sleep(_backoff(attempt))
    raise AssertionError("unreachable")


def _form_request(url: str, form: Mapping[str, str]) -> httpx.Request:
    return httpx.Request(
        "POST", url, headers={"Accept": "application/json"}, data=dict(form), extensions=_timeout()
    )


def _timeout() -> dict[str, Any]:
    return {"timeout": httpx.Timeout(_TIMEOUT_SECONDS).as_dict()}


def _retryable(response: httpx.Response) -> bool:
    return response.status_code == 429 or response.status_code >= 500


def _backoff(attempt: int) -> float:
    return min(8.0, 0.5 * 2**attempt)


def _wait(response: httpx.Response, attempt: int) -> float | None:
    """How long to wait before retrying `response`: its `Retry-After`, or none past a minute."""
    seconds = retry_after(response.headers)
    if seconds is None:
        return _backoff(attempt)
    return seconds if seconds <= RETRY_AFTER_MAX_SECONDS else None


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise LoginError(
            f"The sign-in server answered HTTP {response.status_code} without JSON.",
            code="login_failed",
        )
    return cast("dict[str, Any]", body)


def _oauth_error(response: httpx.Response) -> str | None:
    """The OAuth `error` code of a refused request; None for a success."""
    if response.is_success:
        return None
    try:
        body = response.json()
    except ValueError:
        return "server_error"
    error = cast("dict[str, Any]", body).get("error") if isinstance(body, dict) else None
    return error if isinstance(error, str) else "server_error"


def _refused(response: httpx.Response, action: str) -> LoginError:
    error = _oauth_error(response)
    body: Any = response.json() if error != "server_error" else {}
    description = cast("dict[str, Any]", body).get("error_description")
    detail = f" ({description})" if isinstance(description, str) else ""
    return LoginError(
        f"The sign-in server refused to {action}: {error}{detail}.", code="login_failed"
    )


def _text(body: Mapping[str, Any], name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not value:
        raise LoginError(f"The sign-in server's answer has no {name}.", code="login_failed")
    return value


def _ended() -> LoginError:
    return LoginError(
        "The sign-in ended: it was signed out, or has gone unused too long. Sign in again.",
        code="login_ended",
    )


def _unreachable() -> ZeroGenConnectionError:
    return ZeroGenConnectionError("Couldn't reach ZeroGen's sign-in server.")


def _logout_incomplete() -> LoginError:
    return LoginError(
        "Signed out on this machine, but the sign-in server didn't confirm it revoked the "
        "refresh token. Sign the app out in ZeroGen's Settings to end it everywhere.",
        code="logout_incomplete",
    )


@contextlib.contextmanager
def _http(http_client: httpx.Client | None) -> Generator[httpx.Client]:
    if http_client is not None:
        yield http_client
        return
    with httpx.Client() as http:
        yield http


@contextlib.contextmanager
def _file_lock(path: Path) -> Generator[None]:
    """Holds an exclusive lock on `path` across processes until the block ends."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path, "a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:  # LK_LOCK gives up after about ten seconds.
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "zerogen"


def _logins_dir() -> Path:
    return _config_dir() / "logins"


def _slug(resource: str) -> str:
    return re.sub(r"[^A-Za-z0-9.-]+", "_", resource.partition("://")[2]).strip("_")


def _keyring_usable() -> bool:
    try:
        keyring: Any = importlib.import_module("keyring")
        priority = keyring.get_keyring().priority
    except Exception:
        return False
    return isinstance(priority, (int, float)) and priority > 0


def _can_open_browser() -> bool:
    """Whether a browser opened here would appear before the person: not over SSH, and on
    Linux and the BSDs only with a display, where `webbrowser` would otherwise run a text
    browser in the terminal."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform in ("win32", "darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
