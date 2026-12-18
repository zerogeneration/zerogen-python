from __future__ import annotations

import json
import logging
import os
import random
import time
import uuid
from collections.abc import AsyncIterable, Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Literal, Protocol, TypeVar, cast

import anyio
import httpx
from typing_extensions import Self, Unpack

from ._errors import ZeroGenConnectionError, ZeroGenError, storage_error
from ._login import Login, TokenStore, default_token_store
from ._options import PostRequestOptions, RequestOptions
from ._pagination import AsyncPage, AsyncPaginator, Page
from ._retry import RETRY_AFTER_MAX_SECONDS, retry_after
from ._status import ByStatus
from ._version import __version__
from .resources.assets import Assets, AsyncAssets
from .resources.attachments import AsyncAttachments, Attachments
from .resources.bucket_connections import AsyncBucketConnections, BucketConnections
from .resources.clips import AsyncClips, Clips
from .resources.folders import AsyncFolders, Folders
from .resources.labels import AsyncLabels, Labels
from .resources.luts import AsyncLuts, Luts
from .resources.models import AsyncModels, Models
from .resources.naming_presets import AsyncNamingPresets, NamingPresets
from .resources.projects import AsyncProjects, Projects
from .resources.runs import AsyncRuns, Runs
from .resources.skills import AsyncSkills, Skills
from .resources.uploads import AsyncUploads, Uploads
from .types import Balance, Me

DEFAULT_BASE_URL = "https://api.zerogen.com/v1"

Result = TypeVar("Result")
Item = TypeVar("Item")
Query = Mapping[str, "str | int | bool | list[str] | None"]
Method = Literal["GET", "POST", "PATCH", "DELETE"]

_sending_to_storage: ContextVar[bool] = ContextVar("zerogen_sending_to_storage", default=False)


class ListBody(Protocol[Item]):
    @property
    def data(self) -> list[Item]: ...

    @property
    def next_cursor(self) -> str | None: ...


@dataclass(frozen=True)
class _Prepared:
    url: str
    params: tuple[tuple[str, str], ...]
    headers: httpx.Headers
    content: bytes | None
    timeout: float
    max_retries: int


class _BaseClient:
    base_url: str
    timeout: float
    """Seconds httpx waits on each step of one attempt. A request that waits on a run gets its
    wait added."""
    max_retries: int
    """How many times to retry a connection error or a retryable response."""

    def __init__(
        self,
        *,
        api_key: str | None,
        token_store: TokenStore | None,
        organization: str | None,
        base_url: str | None,
        timeout: float,
        max_retries: int,
        default_headers: Mapping[str, str] | None,
        user_agent: str | None,
    ) -> None:
        if api_key is not None and token_store is not None:
            raise ValueError("Pass api_key or token_store, not both.")
        self.base_url = resolve_base_url(base_url)
        self._api_key = api_key or (None if token_store is not None else _env("ZEROGEN_API_KEY"))
        self._login: Login | None = None
        if not self._api_key:
            store = token_store if token_store is not None else default_token_store(self.base_url)
            if store.load() is None:
                raise ValueError(
                    "Pass api_key, set the ZEROGEN_API_KEY environment variable, or sign in "
                    "with `zerogen login`."
                )
            self._login = Login(store, self.base_url)
        self._organization = organization
        self.timeout = timeout
        self.max_retries = max_retries
        self._default_headers = dict(default_headers or {})
        self._user_agent = _user_agent(user_agent)

    def _prepare(
        self,
        method: Method,
        path: str,
        query: Query | None,
        body: object | None,
        wait: int | None,
        options: RequestOptions,
    ) -> _Prepared:
        headers = httpx.Headers({"Accept": "application/json", "User-Agent": self._user_agent})
        headers.update(self._default_headers)
        if self._organization is not None:
            headers["ZeroGen-Organization"] = self._organization
        headers.update(options.get("headers") or {})
        content = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            content = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
        if method in ("POST", "PATCH", "DELETE"):
            key = cast("PostRequestOptions", options).get("idempotency_key")
            headers["Idempotency-Key"] = key if key is not None else str(uuid.uuid4())
        if wait is not None:
            headers["Prefer"] = f"wait={wait}"
        return _Prepared(
            url=self.base_url + path,
            params=tuple(
                (name, _query_value(item))
                for name, value in (query or {}).items()
                if value is not None
                for item in (value if isinstance(value, list) else [value])
            ),
            headers=headers,
            content=content,
            timeout=options.get("timeout", self.timeout) + (wait or 0),
            max_retries=options.get("max_retries", self.max_retries),
        )

    def _signed_in(self) -> Login:
        if self._login is None:
            raise AssertionError("A client with an API key has no sign-in.")
        return self._login

    def _refreshes(self, error: ZeroGenError, stale: str | None) -> bool:
        """Whether to refresh a refused access token and retry once: one that expired early
        or was revoked can be replaced by a refresh. A retry keeps the Idempotency-Key."""
        return self._login is not None and error.code == "invalid_token" and stale is None


class ZeroGen(_BaseClient):
    """A client for the ZeroGen API."""

    runs: Runs
    models: Models
    uploads: Uploads
    projects: Projects
    assets: Assets
    folders: Folders
    labels: Labels
    luts: Luts
    naming_presets: NamingPresets
    skills: Skills
    attachments: Attachments
    clips: Clips
    bucket_connections: BucketConnections

    def __init__(
        self,
        *,
        api_key: str | None = None,
        token_store: TokenStore | None = None,
        organization: str | None = None,
        base_url: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        default_headers: Mapping[str, str] | None = None,
        user_agent: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        """Creates a client.

        Args:
            api_key: Defaults to the `ZEROGEN_API_KEY` environment variable, then the sign-in
                `zerogen login` stored for `base_url`.
            token_store: A sign-in's store, such as a `FileTokenStore`, to send its access
                token in place of an API key.
            organization: The organization to act in, an ID from `me().organizations`, which
                a sign-in may reach several of. Defaults to the API key's, or the one picked
                when signing in.
            base_url: Defaults to the `ZEROGEN_BASE_URL` environment variable, then
                `https://api.zerogen.com/v1`.
            timeout: Seconds httpx waits on each step of one attempt of a request. A request
                that waits on a run gets its wait added.
            max_retries: How many times to retry a connection error or a retryable response.
            default_headers: Headers to send with every request.
            user_agent: Your app's name and version, such as `"zerogen-nodes/0.1"`, which the
                `User-Agent` header names before this library's.
            http_client: An `httpx.Client` to send requests with. The client doesn't close it.
        """
        super().__init__(
            api_key=api_key,
            token_store=token_store,
            organization=organization,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            default_headers=default_headers,
            user_agent=user_agent,
        )
        self._http = http_client if http_client is not None else httpx.Client()
        self._owns_http = http_client is None
        self.runs = Runs(self)
        self.models = Models(self)
        self.uploads = Uploads(self)
        self.projects = Projects(self)
        self.assets = Assets(self)
        self.folders = Folders(self)
        self.labels = Labels(self)
        self.luts = Luts(self)
        self.naming_presets = NamingPresets(self)
        self.skills = Skills(self)
        self.attachments = Attachments(self)
        self.clips = Clips(self)
        self.bucket_connections = BucketConnections(self)

    def me(self, **options: Unpack[RequestOptions]) -> Me:
        """The API key or signed-in app, the organization it acts in, and what it can do."""
        return self._request(Me.model_validate, "GET", "/me", options=options)

    def balance(
        self, *, project_id: str | None = None, **options: Unpack[RequestOptions]
    ) -> Balance:
        """The organization's balance and spending limits, and a project's with `project_id`."""
        return self._request(
            Balance.model_validate,
            "GET",
            "/balance",
            query={"projectId": project_id},
            options=options,
        )

    def close(self) -> None:
        """Closes the HTTP client, unless it was passed in as `http_client`."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _request(
        self,
        cast_to: Callable[[Any], Result] | ByStatus[Result],
        method: Method,
        path: str,
        *,
        query: Query | None = None,
        body: object | None = None,
        wait: int | None = None,
        options: RequestOptions,
    ) -> Result:
        result, _ = self._request_with_response(
            cast_to, method, path, query=query, body=body, wait=wait, options=options
        )
        return result

    def _request_with_response(
        self,
        cast_to: Callable[[Any], Result] | ByStatus[Result],
        method: Method,
        path: str,
        *,
        query: Query | None = None,
        body: object | None = None,
        wait: int | None = None,
        options: RequestOptions,
    ) -> tuple[Result, httpx.Response]:
        """Sends a request as `_request` does, and returns the response too, already read, for
        its status and headers."""
        prepared = self._prepare(method, path, query, body, wait, options)
        token = self._api_key or self._signed_in().token(self._http)
        stale: str | None = None
        while True:
            prepared.headers["Authorization"] = f"Bearer {token}"
            try:
                response = self._send(
                    lambda: self._http.build_request(
                        method,
                        prepared.url,
                        params=prepared.params,
                        headers=prepared.headers,
                        content=prepared.content,
                        timeout=prepared.timeout,
                    ),
                    timeout=prepared.timeout,
                    max_retries=prepared.max_retries,
                )
            except ZeroGenError as error:
                if not self._refreshes(error, stale):
                    raise
                stale = token
                token = self._signed_in().token(self._http, stale=stale)
                continue
            if isinstance(cast_to, ByStatus):
                by_status = cast("ByStatus[Result]", cast_to)
                return by_status.parse(response.status_code, response.json()), response
            return cast_to(response.json()), response

    def _list(
        self,
        cast_to: Callable[[Any], ListBody[Item]],
        path: str,
        query: Query,
        options: RequestOptions,
    ) -> Page[Item]:
        def load(cursor: str | None) -> Page[Item]:
            body = self._request(
                cast_to,
                "GET",
                path,
                query=query if cursor is None else {**query, "cursor": cursor},
                options=options,
            )
            return Page(body.data, body.next_cursor, load)

        return load(None)

    def _storage(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        content: Callable[[], bytes | Iterable[bytes] | None],
        timeout: float | None,
        max_retries: int,
        stream: bool = False,
    ) -> httpx.Response:
        """Sends a request to a signed storage URL with only `headers`: never the API key, a
        sign-in's token, the client's headers, or the `http_client`'s headers, cookies or auth.
        A `timeout` of None sends without one."""
        token = _sending_to_storage.set(True)
        try:
            return self._send(
                lambda: _storage_request(method, url, headers, content(), timeout),
                timeout=timeout,
                max_retries=max_retries,
                stream=stream,
                storage=True,
            )
        finally:
            _sending_to_storage.reset(token)

    def _send(
        self,
        build: Callable[[], httpx.Request],
        *,
        timeout: float | None,
        max_retries: int,
        stream: bool = False,
        storage: bool = False,
    ) -> httpx.Response:
        """Sends the request `build` makes for each attempt, retrying connection errors and
        retryable responses, and returns the first successful response. It never follows a
        redirect, which httpx would send with the `http_client`'s cookies. With `stream`, the
        caller reads the response's body and closes it. A `storage` request's errors never
        quote its response, which can echo the signature."""
        attempt = 0
        while True:
            try:
                response = self._http.send(
                    build(), stream=stream, auth=None, follow_redirects=False
                )
                if not response.is_success:
                    try:
                        response.read()
                    finally:
                        response.close()
            except httpx.TransportError as error:
                time.sleep(_connection_retry_delay(error, attempt, max_retries, timeout))
            else:
                if response.is_success:
                    return response
                time.sleep(_error_retry_delay(response, attempt, max_retries, storage))
            attempt += 1


class AsyncZeroGen(_BaseClient):
    """An asynchronous client for the ZeroGen API."""

    runs: AsyncRuns
    models: AsyncModels
    uploads: AsyncUploads
    projects: AsyncProjects
    assets: AsyncAssets
    folders: AsyncFolders
    labels: AsyncLabels
    luts: AsyncLuts
    naming_presets: AsyncNamingPresets
    skills: AsyncSkills
    attachments: AsyncAttachments
    clips: AsyncClips
    bucket_connections: AsyncBucketConnections

    def __init__(
        self,
        *,
        api_key: str | None = None,
        token_store: TokenStore | None = None,
        organization: str | None = None,
        base_url: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        default_headers: Mapping[str, str] | None = None,
        user_agent: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Creates a client.

        Args:
            api_key: Defaults to the `ZEROGEN_API_KEY` environment variable, then the sign-in
                `zerogen login` stored for `base_url`.
            token_store: A sign-in's store, such as a `FileTokenStore`, to send its access
                token in place of an API key.
            organization: The organization to act in, an ID from `me().organizations`, which
                a sign-in may reach several of. Defaults to the API key's, or the one picked
                when signing in.
            base_url: Defaults to the `ZEROGEN_BASE_URL` environment variable, then
                `https://api.zerogen.com/v1`.
            timeout: Seconds httpx waits on each step of one attempt of a request. A request
                that waits on a run gets its wait added.
            max_retries: How many times to retry a connection error or a retryable response.
            default_headers: Headers to send with every request.
            user_agent: Your app's name and version, such as `"zerogen-nodes/0.1"`, which the
                `User-Agent` header names before this library's.
            http_client: An `httpx.AsyncClient` to send requests with. The client doesn't
                close it.
        """
        super().__init__(
            api_key=api_key,
            token_store=token_store,
            organization=organization,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            default_headers=default_headers,
            user_agent=user_agent,
        )
        self._http = http_client if http_client is not None else httpx.AsyncClient()
        self._owns_http = http_client is None
        self.runs = AsyncRuns(self)
        self.models = AsyncModels(self)
        self.uploads = AsyncUploads(self)
        self.projects = AsyncProjects(self)
        self.assets = AsyncAssets(self)
        self.folders = AsyncFolders(self)
        self.labels = AsyncLabels(self)
        self.luts = AsyncLuts(self)
        self.naming_presets = AsyncNamingPresets(self)
        self.skills = AsyncSkills(self)
        self.attachments = AsyncAttachments(self)
        self.clips = AsyncClips(self)
        self.bucket_connections = AsyncBucketConnections(self)

    async def me(self, **options: Unpack[RequestOptions]) -> Me:
        """The API key or signed-in app, the organization it acts in, and what it can do."""
        return await self._request(Me.model_validate, "GET", "/me", options=options)

    async def balance(
        self, *, project_id: str | None = None, **options: Unpack[RequestOptions]
    ) -> Balance:
        """The organization's balance and spending limits, and a project's with `project_id`."""
        return await self._request(
            Balance.model_validate,
            "GET",
            "/balance",
            query={"projectId": project_id},
            options=options,
        )

    async def aclose(self) -> None:
        """Closes the HTTP client, unless it was passed in as `http_client`."""
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def _request(
        self,
        cast_to: Callable[[Any], Result] | ByStatus[Result],
        method: Method,
        path: str,
        *,
        query: Query | None = None,
        body: object | None = None,
        wait: int | None = None,
        options: RequestOptions,
    ) -> Result:
        result, _ = await self._request_with_response(
            cast_to, method, path, query=query, body=body, wait=wait, options=options
        )
        return result

    async def _request_with_response(
        self,
        cast_to: Callable[[Any], Result] | ByStatus[Result],
        method: Method,
        path: str,
        *,
        query: Query | None = None,
        body: object | None = None,
        wait: int | None = None,
        options: RequestOptions,
    ) -> tuple[Result, httpx.Response]:
        """Sends a request as `_request` does, and returns the response too, already read, for
        its status and headers."""
        prepared = self._prepare(method, path, query, body, wait, options)
        token = self._api_key or await self._signed_in().token_async(self._http)
        stale: str | None = None
        while True:
            prepared.headers["Authorization"] = f"Bearer {token}"
            try:
                response = await self._send(
                    lambda: self._http.build_request(
                        method,
                        prepared.url,
                        params=prepared.params,
                        headers=prepared.headers,
                        content=prepared.content,
                        timeout=prepared.timeout,
                    ),
                    timeout=prepared.timeout,
                    max_retries=prepared.max_retries,
                )
            except ZeroGenError as error:
                if not self._refreshes(error, stale):
                    raise
                stale = token
                token = await self._signed_in().token_async(self._http, stale=stale)
                continue
            if isinstance(cast_to, ByStatus):
                by_status = cast("ByStatus[Result]", cast_to)
                return by_status.parse(response.status_code, response.json()), response
            return cast_to(response.json()), response

    def _list(
        self,
        cast_to: Callable[[Any], ListBody[Item]],
        path: str,
        query: Query,
        options: RequestOptions,
    ) -> AsyncPaginator[Item]:
        async def load(cursor: str | None = None) -> AsyncPage[Item]:
            body = await self._request(
                cast_to,
                "GET",
                path,
                query=query if cursor is None else {**query, "cursor": cursor},
                options=options,
            )
            return AsyncPage(body.data, body.next_cursor, load)

        return AsyncPaginator(load)

    async def _storage(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        content: Callable[[], bytes | AsyncIterable[bytes] | None],
        timeout: float | None,
        max_retries: int,
        stream: bool = False,
    ) -> httpx.Response:
        """Sends a request to a signed storage URL with only `headers`: never the API key, a
        sign-in's token, the client's headers, or the `http_client`'s headers, cookies or auth.
        A `timeout` of None sends without one."""
        token = _sending_to_storage.set(True)
        try:
            return await self._send(
                lambda: _storage_request(method, url, headers, content(), timeout),
                timeout=timeout,
                max_retries=max_retries,
                stream=stream,
                storage=True,
            )
        finally:
            _sending_to_storage.reset(token)

    async def _send(
        self,
        build: Callable[[], httpx.Request],
        *,
        timeout: float | None,
        max_retries: int,
        stream: bool = False,
        storage: bool = False,
    ) -> httpx.Response:
        """Sends the request `build` makes for each attempt, retrying connection errors and
        retryable responses, and returns the first successful response. It never follows a
        redirect, which httpx would send with the `http_client`'s cookies. With `stream`, the
        caller reads the response's body and closes it. A `storage` request's errors never
        quote its response, which can echo the signature."""
        attempt = 0
        while True:
            try:
                response = await self._http.send(
                    build(), stream=stream, auth=None, follow_redirects=False
                )
                if not response.is_success:
                    try:
                        await response.aread()
                    finally:
                        await response.aclose()
            except httpx.TransportError as error:
                await anyio.sleep(_connection_retry_delay(error, attempt, max_retries, timeout))
            else:
                if response.is_success:
                    return response
                await anyio.sleep(_error_retry_delay(response, attempt, max_retries, storage))
            attempt += 1


def _env(name: str) -> str | None:
    return os.environ.get(name) or None


def resolve_base_url(base_url: str | None) -> str:
    """`base_url`, else the `ZEROGEN_BASE_URL` environment variable, else production's."""
    value = base_url if base_url is not None else _env("ZEROGEN_BASE_URL")
    return (value if value is not None else DEFAULT_BASE_URL).rstrip("/")


def _user_agent(product: str | None) -> str:
    """The `User-Agent` header: the caller's product, if any, then this library's."""
    own = f"zerogen-python/{__version__}"
    product = (product or "").strip()
    if not product:
        return own
    if any(char < " " or char == "\x7f" for char in product):
        raise ValueError("user_agent can't contain line breaks or other control characters.")
    return f"{product} {own}"


def _storage_request(
    method: str,
    url: str,
    headers: Mapping[str, str],
    content: bytes | Iterable[bytes] | AsyncIterable[bytes] | None,
    timeout: float | None,
) -> httpx.Request:
    return httpx.Request(
        method,
        url,
        headers=headers,
        content=content,
        extensions={"timeout": httpx.Timeout(timeout).as_dict()},
    )


class _HideSignedQueries(logging.Filter):
    """Drops the query, which carries the signature, from the URL in httpx's log of a request
    to storage."""

    def filter(self, record: logging.LogRecord) -> bool:
        if _sending_to_storage.get() and isinstance(record.args, tuple):
            record.args = tuple(
                str(arg).partition("?")[0] if isinstance(arg, httpx.URL) else arg
                for arg in record.args
            )
        return True


logging.getLogger("httpx").addFilter(_HideSignedQueries())


def _query_value(value: str | int | bool) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _backoff(attempt: int) -> float:
    return min(8.0, 0.5 * 2**attempt) * (0.75 + random.random() * 0.5)


def _retry_delay(headers: httpx.Headers, attempt: int) -> float | None:
    """How long to wait before retrying: `Retry-After` when the response sets it, or no retry
    past a minute."""
    seconds = retry_after(headers)
    if seconds is None:
        return _backoff(attempt)
    return seconds if seconds <= RETRY_AFTER_MAX_SECONDS else None


def _connection_retry_delay(
    error: httpx.TransportError, attempt: int, max_retries: int, timeout: float | None
) -> float:
    if attempt >= max_retries:
        if isinstance(error, httpx.TimeoutException) and timeout is not None:
            raise ZeroGenConnectionError(
                f"The request timed out after {timeout:g} seconds."
            ) from error
        raise ZeroGenConnectionError("The request failed to connect.") from error
    return _backoff(attempt)


def _error_retry_delay(
    response: httpx.Response, attempt: int, max_retries: int, storage: bool
) -> float:
    error = storage_error(response) if storage else ZeroGenError.from_response(response)
    delay = (
        _retry_delay(response.headers, attempt)
        if error.retryable and attempt < max_retries
        else None
    )
    if delay is None:
        raise error
    return delay
