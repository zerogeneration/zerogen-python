from __future__ import annotations

import hashlib
import inspect
import os
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import IO, TYPE_CHECKING, Literal, TypeAlias, Union
from urllib.parse import quote

import anyio
import anyio.to_thread
import httpx
from pydantic import Field
from typing_extensions import Unpack

from .._errors import UploadCancelledError, UploadFailedError, ZeroGenError
from .._options import PostRequestOptions, RequestOptions
from ..types import (
    CreateUploadRequest,
    CreateUploadRequestNaming,
    DeclareUploadRequest,
    Upload,
    UploadUpload,
    UploadUpload1,
    UploadUpload1Part,
)

if TYPE_CHECKING:
    from .._client import AsyncZeroGen, ZeroGen

UploadSource: TypeAlias = Union[str, "os.PathLike[str]", bytes, bytearray, memoryview, IO[bytes]]
"""A file to upload: a path, the file's bytes, or a binary file object that can seek."""

UploadSingleTarget: TypeAlias = UploadUpload
"""Where to send a file in one PUT: its `url`, with its `headers`."""
UploadPartsTarget: TypeAlias = UploadUpload1
"""Where to send a file larger than 64 MiB, one PUT per part: the `parts` still to send."""
UploadPart: TypeAlias = UploadUpload1Part
"""One part of a file to PUT: `size_bytes` bytes from `offset_bytes`, to its `url`."""
UploadTarget: TypeAlias = UploadSingleTarget | UploadPartsTarget
"""Where to send an upload's bytes, as creating the upload or `reissue_target` returns it."""

MAX_WAIT_SECONDS = 60
"""The most the API holds a response for an upload to finish processing."""
_CANCELLABLE_WAIT_SECONDS = 5
"""How long `ZeroGen`'s reads hold for processing when a `cancel` event can stop them."""
_CHUNK_BYTES = 1024 * 1024
_HASH_CHUNK_BYTES = 8 * 1024 * 1024
_EXPIRY_MARGIN = timedelta(seconds=30)
"""How long before a target's `expiresAt` a part no longer starts on it."""
_IDLE_ROUNDS = 3
"""How many rounds of sending in a row may store no part before the upload gives up."""
_COMPLETES = 3
"""How many times the upload completes, sending the parts completing says are missing."""
_COMPLETE_TIMEOUT = 900.0
"""Seconds `upload` waits on each step of completing: an API before async completion
completes a large file synchronously, for up to 800 seconds."""
_CANCEL_CHECK_SECONDS = 0.05
_MIME_TYPES = {
    "aac": "audio/aac",
    "aif": "audio/aiff",
    "aiff": "audio/aiff",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "avif": "image/avif",
    "bmp": "image/bmp",
    "gif": "image/gif",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "png": "image/png",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "webm": "video/webm",
    "mkv": "video/x-matroska",
    "avi": "video/x-msvideo",
}


class CompletedUpload(Upload):
    """A completed upload, whose Library asset can be used as a run input."""

    status: Literal["completed"]  # pyright: ignore[reportIncompatibleVariableOverride]
    input_asset_id: str = Field(alias="inputAssetId")  # pyright: ignore[reportIncompatibleVariableOverride]
    declaration_recorded: bool = False
    """Whether ZeroGen recorded the `declaration` given to `uploads.upload`: with the upload, or
    afterward on the identical file the project already had. False without a declaration, or
    when that file already had one, was made in ZeroGen, was uploaded by someone else, or is a
    declared source or what one was made from. `run_id` stays as the API returned it, so after
    a declaration on that existing file it's None, and the run is on the asset. From
    `uploads.resume`, which never declares, it says whether the upload has a declaration."""


class _Stopped(Exception):
    """Raised inside a sync transfer to abort it at the next chunk."""


class _Stop:
    """Whether a sync upload should stop: its caller's `cancel` event, or its own, which it sets
    to stop the other parts when one fails."""

    def __init__(self, cancel: threading.Event | None) -> None:
        self.cancel = cancel
        self.event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self.cancel is not None and self.cancel.is_set()

    def is_set(self) -> bool:
        return self.event.is_set() or self.cancelled

    def check(self, upload_id: str | None) -> None:
        if self.cancelled:
            raise UploadCancelledError(upload_id)


ReadyUpload = CompletedUpload
"""Deprecated: the API calls a finished upload `completed`. Use `CompletedUpload`."""


def _completed_status(upload: Upload) -> bool:
    # The API answered "ready" for a finished upload until it took the name "completed".
    return upload.status in ("completed", "ready")


class _File:
    """A file to upload, which can be read from any offset, again for each attempt to send
    it."""

    def __init__(self, file: UploadSource) -> None:
        self.data: bytes | None = None
        self.path: str | None = None
        self.stream: IO[bytes] | None = None
        self.start = 0
        self.lock = threading.Lock()
        self.name: str | None = None
        if isinstance(file, (bytes, bytearray, memoryview)):
            self.data = bytes(file)
            self.size = len(self.data)
        elif isinstance(file, (str, os.PathLike)):
            self.path = os.fspath(file)
            self.size = os.stat(self.path).st_size
            self.name = os.path.basename(self.path)
        else:
            if not file.seekable():
                raise ValueError("Pass a file object that can seek, or the file's bytes.")
            self.stream = file
            self.start = file.tell()
            self.size = file.seek(0, os.SEEK_END) - self.start
            file.seek(self.start)
            name = getattr(file, "name", None)
            self.name = os.path.basename(name) if isinstance(name, str) else None

    def sha256(self, stop: _Stop) -> str:
        digest = hashlib.sha256()
        with _Reader(self) as reader:
            for offset in range(0, self.size, _HASH_CHUNK_BYTES):
                if stop.is_set():
                    raise _Stopped
                digest.update(reader.read(offset, min(_HASH_CHUNK_BYTES, self.size - offset)))
        return digest.hexdigest()

    async def async_sha256(self) -> str:
        """Hashes the file a chunk at a time in worker threads, so cancelling the task stops it
        between chunks and leaves no thread running."""
        digest = hashlib.sha256()
        reader = await _open_reader(self)
        try:
            for offset in range(0, self.size, _HASH_CHUNK_BYTES):
                size = min(_HASH_CHUNK_BYTES, self.size - offset)
                await anyio.to_thread.run_sync(_hash_into, digest, reader, offset, size)
        finally:
            reader.close()
        return digest.hexdigest()


class _Reader:
    """Reads a file at any offset: through its own handle for a path, through the shared file
    object under a lock, or from the bytes. Closing it waits for reads in worker threads to end,
    so a task cancelled while a thread reads never leaves that thread using the file."""

    def __init__(self, file: _File) -> None:
        self.file = file
        self.handle = open(file.path, "rb") if file.path is not None else None  # noqa: SIM115
        self._busy = threading.Condition()
        self._reads = 0
        self._closed = False

    def read(self, offset: int, size: int) -> bytes:
        with self._busy:
            if self._closed:
                raise ValueError("The upload stopped reading the file.")
            self._reads += 1
        try:
            chunk = self._read(offset, size)
        finally:
            with self._busy:
                self._reads -= 1
                self._busy.notify_all()
        if len(chunk) != size:
            raise ValueError("The file is shorter than it was when the upload started.")
        return chunk

    def _read(self, offset: int, size: int) -> bytes:
        file = self.file
        if file.data is not None:
            return file.data[offset : offset + size]
        if self.handle is not None:
            self.handle.seek(offset)
            return _read_fully(self.handle, size)
        assert file.stream is not None
        with file.lock:
            file.stream.seek(file.start + offset)
            return _read_fully(file.stream, size)

    def close(self) -> None:
        with self._busy:
            self._closed = True
            while self._reads:
                self._busy.wait()
        if self.handle is not None:
            self.handle.close()

    def __enter__(self) -> _Reader:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _read_fully(stream: IO[bytes], size: int) -> bytes:
    """Reads `size` bytes, or fewer only at the end of the file: a stream may return less than
    it was asked for before then."""
    chunks: list[bytes] = []
    left = size
    while left:
        chunk = stream.read(left)
        if not chunk:
            break
        chunks.append(chunk)
        left -= len(chunk)
    return b"".join(chunks)


async def _open_reader(file: _File) -> _Reader:
    if file.path is None:
        return _Reader(file)
    return await anyio.to_thread.run_sync(_Reader, file)


def _hash_into(digest: hashlib._Hash, reader: _Reader, offset: int, size: int) -> None:
    digest.update(reader.read(offset, size))


@dataclass(frozen=True)
class _Piece:
    """One PUT of an upload: the whole file, or one part."""

    offset: int
    size: int
    url: str


@dataclass(frozen=True)
class _Signed:
    """A target to send bytes to, and the API response that signed it."""

    target: UploadTarget
    response: httpx.Response


def _signed(upload: Upload, response: httpx.Response) -> _Signed | None:
    if upload.status != "upload_required" or upload.upload is None:
        return None
    return _Signed(upload.upload, response)


def _pieces(target: UploadTarget, file: _File) -> list[_Piece]:
    if isinstance(target, UploadPartsTarget):
        pieces = [_Piece(part.offset_bytes, part.size_bytes, part.url) for part in target.parts]
        # Only the last part may be short, so the parts fix the file's size to within one part,
        # even when the target lists only the parts still missing. The last part, when listed,
        # ends where the file does.
        largest = target.part_count * target.part_size_bytes
        if not largest - target.part_size_bytes < file.size <= largest or any(
            part.part_number == target.part_count
            and part.offset_bytes + part.size_bytes != file.size
            for part in target.parts
        ):
            raise ValueError(
                "This file's size doesn't match the upload's parts, so it isn't the file the "
                "upload was created for."
            )
        return pieces
    return [_Piece(0, file.size, target.url)]


def _headers(target: UploadTarget, piece: _Piece) -> dict[str, str]:
    return {**target.headers, "Content-Length": str(piece.size)}


def _expiring(target: UploadTarget) -> bool:
    """Whether a part starting now would start too close to the target's expiry."""
    expires = target.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) >= expires - _EXPIRY_MARGIN


def _chunks(reader: _Reader, piece: _Piece, stop: _Stop) -> Iterator[bytes]:
    for offset in range(piece.offset, piece.offset + piece.size, _CHUNK_BYTES):
        if stop.is_set():
            raise _Stopped
        yield reader.read(offset, min(_CHUNK_BYTES, piece.offset + piece.size - offset))


async def _async_chunks(reader: _Reader, piece: _Piece) -> AsyncIterator[bytes]:
    for offset in range(piece.offset, piece.offset + piece.size, _CHUNK_BYTES):
        size = min(_CHUNK_BYTES, piece.offset + piece.size - offset)
        if reader.file.data is not None:
            yield reader.read(offset, size)
        else:
            yield await anyio.to_thread.run_sync(reader.read, offset, size)


def _missing_parts(error: ZeroGenError) -> bool:
    """Whether completing refused because parts are missing or the wrong size."""
    return error.code == "validation_failed" and isinstance(
        (error.details or {}).get("missingParts"), list
    )


def _not_waiting(error: ZeroGenError) -> bool:
    """Whether a target was refused because the upload no longer waits for bytes."""
    return error.status == 409 and error.code == "invalid_state"


def _cant_reissue(upload_id: str, resuming: bool, cause: ZeroGenError) -> ZeroGenError:
    """The error for an API without `POST /uploads/{uploadId}/target`, which answers it 404,
    with the status, code and headers of `cause`: the storage refusal that asked for a new
    target, or else that 404."""
    message = (
        "This API can't sign a new target for an upload, so it can't resume one. Upload the "
        "file again."
        if resuming
        else f"Upload {upload_id}'s target expired, and this API can't sign a new one. Upload "
        "the file again."
    )
    return ZeroGenError(message, status=cause.status, code=cause.code, headers=cause.headers)


def _unexpected(message: str, response: httpx.Response) -> ZeroGenError:
    """The error for an upload the API left where this library can't take it further, with
    the status and headers of the API's last response."""
    return ZeroGenError(
        message, status=response.status_code, code="unexpected_response", headers=response.headers
    )


def _settled(upload: Upload, response: httpx.Response) -> CompletedUpload:
    if _completed_status(upload):
        return _completed(upload, response)
    if upload.status == "failed":
        raise UploadFailedError(upload, response)
    raise _unexpected(
        f"Upload {upload.id} stopped processing as {upload.status!r}, a status this version of "
        "the library doesn't know.",
        response,
    )


def _check_concurrency(part_concurrency: int) -> None:
    if part_concurrency < 1:
        raise ValueError("part_concurrency takes 1 or more.")


def _create_body(
    file: _File,
    filename: str | None,
    mime_type: str | None,
    sha256: str,
    project_id: str | None,
    folder_id: str | None,
    declaration: DeclareUploadRequest | None,
    naming: CreateUploadRequestNaming | None,
) -> dict[str, object]:
    name = filename or file.name
    if not name:
        raise ValueError("Pass filename to upload a file that has no name.")
    mime_type = mime_type or _MIME_TYPES.get(os.path.splitext(name)[1][1:].lower())
    if not mime_type:
        raise ValueError(f"Pass mime_type: {name} has no type ZeroGen recognizes.")
    body: dict[str, object] = {
        "filename": name,
        "mimeType": mime_type,
        "sizeBytes": file.size,
        "sha256": sha256,
    }
    if project_id is not None:
        body["projectId"] = project_id
    if folder_id is not None:
        body["folderId"] = folder_id
    if declaration is not None:
        body.update(declaration)
    if naming is not None:
        body["naming"] = naming
    return body


def _refused(error: ZeroGenError) -> bool:
    """Whether the API refused a later declaration because the asset can't take one: it has a
    declaration or was made in ZeroGen, someone else uploaded it, or a declared source is the
    asset or was made from it. Any other `permission_denied`, such as a missing scope, is an
    error."""
    if error.code == "permission_denied":
        return error.reason == "not_creator"
    return error.code == "invalid_state" or (
        error.code == "validation_failed" and error.param == "sources"
    )


def _completed(upload: Upload, response: httpx.Response) -> CompletedUpload:
    if not _completed_status(upload) or upload.input_asset_id is None:
        raise _unexpected(f"Upload {upload.id} didn't complete.", response)
    return CompletedUpload.model_validate(
        {**upload.model_dump(by_alias=True), "status": "completed"}
    )


def _path(upload_id: str) -> str:
    return f"/uploads/{quote(upload_id, safe='')}"


def _complete_options(options: RequestOptions, timeout: float) -> RequestOptions:
    """The options for completing inside `upload`: a generous timeout unless the caller set
    one."""
    return {**options, "timeout": options.get("timeout", max(timeout, _COMPLETE_TIMEOUT))}


class Uploads:
    def __init__(self, client: ZeroGen) -> None:
        self._client = client

    def upload(
        self,
        file: UploadSource,
        /,
        *,
        filename: str | None = None,
        mime_type: str | None = None,
        project_id: str | None = None,
        folder_id: str | None = None,
        sha256: str | None = None,
        declaration: DeclareUploadRequest | None = None,
        naming: CreateUploadRequestNaming | None = None,
        part_concurrency: int = 4,
        on_created: Callable[[Upload], object] | None = None,
        cancel: threading.Event | None = None,
        **options: Unpack[RequestOptions],
    ) -> CompletedUpload:
        """Uploads a file into the Library and returns it when it completes, with the
        `input_asset_id` to use as a run input. A file larger than 64 MiB goes in parts, several
        at once, read from the file as they go. A part whose link expires or is refused gets a
        new one, and a completion that reports missing parts sends them again.

        Args:
            file: A path, the file's bytes, or a binary file object that can seek.
            filename: Defaults to the name of the path or file object.
            mime_type: Defaults to the type the filename's extension implies.
            project_id: The project to upload into; the organization's default project when
                omitted.
            folder_id: A folder in that project to add the asset to.
            sha256: The file's SHA-256 digest in lowercase hex, computed when omitted. An
                identical file already in the project is reused instead of uploaded again.
            declaration: What the file was made from and with, which ZeroGen records as a
                no-charge run without checking it: `tool` and any of `sources`, `prompt`,
                `workflow`, `externalRef` and `occurredAt`. When the project already has the
                file, the upload declares that asset instead, if it has no declaration and you
                uploaded it. `declaration_recorded` says whether ZeroGen recorded it.
            naming: Names a new asset with a naming preset, as a run's outputs are named.
                Needs `declaration`.
            part_concurrency: How many parts to send at once.
            on_created: Called with the upload as soon as it's created, before any bytes are
                sent. Keep its `id` to finish the upload with `resume` if this stops partway.
            cancel: An event that stops the upload when it's set, by raising
                `UploadCancelledError`: a part in flight stops at its next mebibyte, and a wait
                for processing within 5 seconds. Every worker thread finishes first.
        """
        _check_concurrency(part_concurrency)
        stop = _Stop(cancel)
        source = _File(file)
        try:
            digest = sha256 or source.sha256(stop)
        except _Stopped:
            raise UploadCancelledError(None) from None
        body = _create_body(
            source,
            filename,
            mime_type,
            digest,
            project_id,
            folder_id,
            declaration,
            naming,
        )
        stop.check(None)
        upload, response = self._client._request_with_response(
            Upload.model_validate, "POST", "/uploads", body=body, options=options
        )
        if on_created is not None:
            on_created(upload)
        if _completed_status(upload):
            ready = _completed(upload, response)
        else:
            if upload.status == "upload_required":
                self._send(
                    upload.id, _signed(upload, response), source, part_concurrency, stop, options
                )
            ready = self._finish(upload.id, source, part_concurrency, stop, options)
        if declaration is None:
            return ready
        recorded = ready.run_id is not None or self._declare(
            ready.input_asset_id, declaration, options
        )
        return ready.model_copy(update={"declaration_recorded": recorded})

    def resume(
        self,
        upload_id: str,
        file: UploadSource,
        /,
        *,
        part_concurrency: int = 4,
        cancel: threading.Event | None = None,
        **options: Unpack[RequestOptions],
    ) -> CompletedUpload:
        """Finishes an upload that stopped partway, such as when its process crashed, within 24
        hours of creating it: sends the parts it's still missing from `file`, the same file,
        completes it, and returns it when it completes. An upload that's processing or
        completed returns when it completes, and a failed one raises `UploadFailedError`. It never
        declares: the declaration goes with creating the upload.

        Args:
            part_concurrency: How many parts to send at once.
            cancel: An event that stops sending when it's set, as in `upload`.
        """
        _check_concurrency(part_concurrency)
        stop = _Stop(cancel)
        source = _File(file)
        stop.check(upload_id)
        if self.get(upload_id, **options).status == "upload_required":
            target = self._reissue(upload_id, None, options, resuming=True)
            if target is not None:
                self._send(upload_id, target, source, part_concurrency, stop, options)
        ready = self._finish(upload_id, source, part_concurrency, stop, options)
        return ready.model_copy(update={"declaration_recorded": ready.run_id is not None})

    def _declare(
        self, asset_id: str, declaration: DeclareUploadRequest, options: RequestOptions
    ) -> bool:
        """Declares the asset an identical upload returned, and returns whether the API
        recorded it."""
        try:
            self._client.assets.declare(asset_id, declaration, **options)
        except ZeroGenError as error:
            if _refused(error):
                return False
            raise
        return True

    def _reissue(
        self,
        upload_id: str,
        refusal: ZeroGenError | None,
        options: RequestOptions,
        *,
        resuming: bool = False,
    ) -> _Signed | None:
        """A new target for the parts still missing, or None when the upload no longer waits
        for bytes. An API without targets answers 404, which ends the upload with an error that
        says so, caused by the storage refusal that asked for a target, if there was one."""
        try:
            upload, response = self._client._request_with_response(
                Upload.model_validate, "POST", f"{_path(upload_id)}/target", options=options
            )
        except ZeroGenError as error:
            if _not_waiting(error):
                return None
            if error.status == 404:
                cause = refusal if refusal is not None else error
                raise _cant_reissue(upload_id, resuming, cause) from cause
            raise
        return _signed(upload, response)

    def _send(
        self,
        upload_id: str,
        signed: _Signed | None,
        source: _File,
        part_concurrency: int,
        stop: _Stop,
        options: RequestOptions,
    ) -> None:
        """Sends the file's bytes to `signed`'s target, and to new targets while each round of
        sending stores a part."""
        idle = 0
        refusal: ZeroGenError | None = None
        while True:
            if signed is None:
                signed = self._reissue(upload_id, refusal, options)
                if signed is None:
                    return
            pieces = _pieces(signed.target, source)
            if not pieces:
                return
            stored, refusal = self._send_round(
                upload_id, signed.target, pieces, source, part_concurrency, stop, options
            )
            if stored == len(pieces):
                return
            idle = 0 if stored else idle + 1
            if idle >= _IDLE_ROUNDS:
                if refusal is not None:
                    raise refusal
                raise _unexpected(
                    f"Upload {upload_id}'s targets kept expiring before its parts could start. "
                    "Check the system clock.",
                    signed.response,
                )
            signed = None

    def _send_round(
        self,
        upload_id: str,
        target: UploadTarget,
        pieces: list[_Piece],
        source: _File,
        part_concurrency: int,
        stop: _Stop,
        options: RequestOptions,
    ) -> tuple[int, ZeroGenError | None]:
        """PUTs each piece, up to `part_concurrency` at once, and returns how many it stored and
        a storage refusal that asks for a new target, if any. Any other error stops the rest and
        is raised once every worker has finished."""
        timeout = options.get("timeout", self._client.timeout)
        max_retries = options.get("max_retries", self._client.max_retries)

        def put(piece: _Piece) -> ZeroGenError | bool:
            if stop.is_set():
                raise _Stopped
            if _expiring(target):
                return False
            with _Reader(source) as reader:
                try:
                    self._client._storage(
                        "PUT",
                        piece.url,
                        headers=_headers(target, piece),
                        content=lambda: _chunks(reader, piece, stop),
                        timeout=timeout,
                        max_retries=max_retries,
                    )
                except ZeroGenError as error:
                    if error.status == 403:
                        return error
                    raise
            return True

        outcomes: list[ZeroGenError | bool] = []
        failure: BaseException | None = None
        workers = min(part_concurrency, len(pieces))
        pool = ThreadPoolExecutor(workers, thread_name_prefix=f"zerogen-upload-{upload_id}")
        try:
            pending: set[Future[ZeroGenError | bool]] = {pool.submit(put, p) for p in pieces}
            while pending and failure is None and not stop.cancelled:
                done, pending = wait(pending, _CANCEL_CHECK_SECONDS, FIRST_COMPLETED)
                for future in done:
                    error = future.exception()
                    if error is None:
                        outcomes.append(future.result())
                    elif not isinstance(error, _Stopped) and failure is None:
                        failure = error
        except BaseException:
            stop.event.set()
            raise
        finally:
            if failure is not None or stop.cancelled:
                stop.event.set()
            pool.shutdown(wait=True, cancel_futures=True)
        stop.check(upload_id)
        if failure is not None:
            raise failure
        refusals = [outcome for outcome in outcomes if isinstance(outcome, ZeroGenError)]
        return outcomes.count(True), refusals[0] if refusals else None

    def _finish(
        self,
        upload_id: str,
        source: _File,
        part_concurrency: int,
        stop: _Stop,
        options: RequestOptions,
    ) -> CompletedUpload:
        """Completes the upload, sending any parts completing says are missing, and waits while
        it processes."""
        hold = _CANCELLABLE_WAIT_SECONDS if stop.cancel is not None else MAX_WAIT_SECONDS
        completing = _complete_options(options, self._client.timeout)
        attempt = 1
        while True:
            stop.check(upload_id)
            try:
                upload, response = self._client._request_with_response(
                    Upload.model_validate,
                    "POST",
                    f"{_path(upload_id)}/complete",
                    wait=hold,
                    options=completing,
                )
                break
            except ZeroGenError as error:
                if attempt >= _COMPLETES or not _missing_parts(error):
                    raise
            attempt += 1
            self._send(upload_id, None, source, part_concurrency, stop, options)
        while response.status_code == 202:
            stop.check(upload_id)
            upload, response = self._client._request_with_response(
                Upload.model_validate, "GET", _path(upload_id), wait=hold, options=options
            )
        return _settled(upload, response)

    def create(self, body: CreateUploadRequest, /, **options: Unpack[PostRequestOptions]) -> Upload:
        """Starts an upload. PUT the file's bytes to the returned target, in one PUT or a PUT for
        each part, then complete it. A retry with the same `idempotency_key` returns the upload
        as it is now, with a fresh target while it waits for bytes."""
        return self._client._request(
            Upload.model_validate, "POST", "/uploads", body=body, options=options
        )

    def get(
        self, upload_id: str, /, *, wait: int | None = None, **options: Unpack[RequestOptions]
    ) -> Upload:
        """Reads one of your uploads: whether it waits for bytes, is processing, is completed
        with its asset, or failed with its `error`. It never carries a target; use `reissue_target`.

        Args:
            wait: Seconds the API may hold the response while the upload processes, up to 60.
        """
        return self._client._request(
            Upload.model_validate, "GET", _path(upload_id), wait=wait, options=options
        )

    def reissue_target(self, upload_id: str, /, **options: Unpack[PostRequestOptions]) -> Upload:
        """Signs a pending upload's target again, after its `expiresAt` or to resume a transfer.
        An upload in parts gets a PUT only for each part not yet stored at its full size; no
        parts means every part is stored, so complete it. An upload that no longer waits for
        bytes raises `invalid_state`."""
        return self._client._request(
            Upload.model_validate, "POST", f"{_path(upload_id)}/target", options=options
        )

    def complete(
        self, upload_id: str, /, *, wait: int | None = None, **options: Unpack[PostRequestOptions]
    ) -> Upload:
        """Checks that the bytes are stored and makes them a Library asset, as `processing` until
        it's `completed` or `failed`. Missing or wrong-sized parts raise `validation_failed` with
        their numbers in `details["missingParts"]`. Completing again is safe.

        Args:
            wait: Seconds the API may hold the response while the upload processes, up to 60.
        """
        return self._client._request(
            Upload.model_validate,
            "POST",
            f"{_path(upload_id)}/complete",
            wait=wait,
            options=options,
        )


class AsyncUploads:
    def __init__(self, client: AsyncZeroGen) -> None:
        self._client = client

    async def upload(
        self,
        file: UploadSource,
        /,
        *,
        filename: str | None = None,
        mime_type: str | None = None,
        project_id: str | None = None,
        folder_id: str | None = None,
        sha256: str | None = None,
        declaration: DeclareUploadRequest | None = None,
        naming: CreateUploadRequestNaming | None = None,
        part_concurrency: int = 4,
        on_created: Callable[[Upload], object] | None = None,
        **options: Unpack[RequestOptions],
    ) -> CompletedUpload:
        """Uploads a file into the Library and returns it when it completes, with the
        `input_asset_id` to use as a run input. A file larger than 64 MiB goes in parts, several
        at once, read from the file as they go. A part whose link expires or is refused gets a
        new one, and a completion that reports missing parts sends them again. Cancel the task to
        stop: every part in flight stops with it.

        Args:
            file: A path, the file's bytes, or a binary file object that can seek.
            filename: Defaults to the name of the path or file object.
            mime_type: Defaults to the type the filename's extension implies.
            project_id: The project to upload into; the organization's default project when
                omitted.
            folder_id: A folder in that project to add the asset to.
            sha256: The file's SHA-256 digest in lowercase hex, computed in worker threads,
                a chunk at a time, when omitted. An identical file already in the project is
                reused instead of uploaded again.
            declaration: What the file was made from and with, which ZeroGen records as a
                no-charge run without checking it: `tool` and any of `sources`, `prompt`,
                `workflow`, `externalRef` and `occurredAt`. When the project already has the
                file, the upload declares that asset instead, if it has no declaration and you
                uploaded it. `declaration_recorded` says whether ZeroGen recorded it.
            naming: Names a new asset with a naming preset, as a run's outputs are named.
                Needs `declaration`.
            part_concurrency: How many parts to send at once.
            on_created: Called with the upload as soon as it's created, before any bytes are
                sent; awaited when it returns an awaitable. Keep its `id` to finish the upload
                with `resume` if this stops partway.
        """
        _check_concurrency(part_concurrency)
        source = _File(file)
        digest = sha256 or await source.async_sha256()
        body = _create_body(
            source,
            filename,
            mime_type,
            digest,
            project_id,
            folder_id,
            declaration,
            naming,
        )
        upload, response = await self._client._request_with_response(
            Upload.model_validate, "POST", "/uploads", body=body, options=options
        )
        if on_created is not None:
            result = on_created(upload)
            if inspect.isawaitable(result):
                await result
        if _completed_status(upload):
            ready = _completed(upload, response)
        else:
            if upload.status == "upload_required":
                await self._send(
                    upload.id, _signed(upload, response), source, part_concurrency, options
                )
            ready = await self._finish(upload.id, source, part_concurrency, options)
        if declaration is None:
            return ready
        recorded = ready.run_id is not None or await self._declare(
            ready.input_asset_id, declaration, options
        )
        return ready.model_copy(update={"declaration_recorded": recorded})

    async def resume(
        self,
        upload_id: str,
        file: UploadSource,
        /,
        *,
        part_concurrency: int = 4,
        **options: Unpack[RequestOptions],
    ) -> CompletedUpload:
        """Finishes an upload that stopped partway, such as when its process crashed, within 24
        hours of creating it: sends the parts it's still missing from `file`, the same file,
        completes it, and returns it when it completes. An upload that's processing or
        completed returns when it completes, and a failed one raises `UploadFailedError`. It never
        declares: the declaration goes with creating the upload. Cancel the task to stop.

        Args:
            part_concurrency: How many parts to send at once.
        """
        _check_concurrency(part_concurrency)
        source = _File(file)
        if (await self.get(upload_id, **options)).status == "upload_required":
            target = await self._reissue(upload_id, None, options, resuming=True)
            if target is not None:
                await self._send(upload_id, target, source, part_concurrency, options)
        ready = await self._finish(upload_id, source, part_concurrency, options)
        return ready.model_copy(update={"declaration_recorded": ready.run_id is not None})

    async def _declare(
        self, asset_id: str, declaration: DeclareUploadRequest, options: RequestOptions
    ) -> bool:
        """Declares the asset an identical upload returned, and returns whether the API
        recorded it."""
        try:
            await self._client.assets.declare(asset_id, declaration, **options)
        except ZeroGenError as error:
            if _refused(error):
                return False
            raise
        return True

    async def _reissue(
        self,
        upload_id: str,
        refusal: ZeroGenError | None,
        options: RequestOptions,
        *,
        resuming: bool = False,
    ) -> _Signed | None:
        """A new target for the parts still missing, or None when the upload no longer waits
        for bytes. An API without targets answers 404, which ends the upload with an error that
        says so, caused by the storage refusal that asked for a target, if there was one."""
        try:
            upload, response = await self._client._request_with_response(
                Upload.model_validate, "POST", f"{_path(upload_id)}/target", options=options
            )
        except ZeroGenError as error:
            if _not_waiting(error):
                return None
            if error.status == 404:
                cause = refusal if refusal is not None else error
                raise _cant_reissue(upload_id, resuming, cause) from cause
            raise
        return _signed(upload, response)

    async def _send(
        self,
        upload_id: str,
        signed: _Signed | None,
        source: _File,
        part_concurrency: int,
        options: RequestOptions,
    ) -> None:
        """Sends the file's bytes to `signed`'s target, and to new targets while each round of
        sending stores a part."""
        idle = 0
        refusal: ZeroGenError | None = None
        while True:
            if signed is None:
                signed = await self._reissue(upload_id, refusal, options)
                if signed is None:
                    return
            pieces = _pieces(signed.target, source)
            if not pieces:
                return
            stored, refusal = await self._send_round(
                signed.target, pieces, source, part_concurrency, options
            )
            if stored == len(pieces):
                return
            idle = 0 if stored else idle + 1
            if idle >= _IDLE_ROUNDS:
                if refusal is not None:
                    raise refusal
                raise _unexpected(
                    f"Upload {upload_id}'s targets kept expiring before its parts could start. "
                    "Check the system clock.",
                    signed.response,
                )
            signed = None

    async def _send_round(
        self,
        target: UploadTarget,
        pieces: list[_Piece],
        source: _File,
        part_concurrency: int,
        options: RequestOptions,
    ) -> tuple[int, ZeroGenError | None]:
        """PUTs each piece, up to `part_concurrency` at once, and returns how many it stored and
        a storage refusal that asks for a new target, if any. Any other error stops the rest and
        is raised."""
        timeout = options.get("timeout", self._client.timeout)
        max_retries = options.get("max_retries", self._client.max_retries)
        limiter = anyio.CapacityLimiter(part_concurrency)
        outcomes: list[ZeroGenError | bool] = []
        failures: list[Exception] = []

        async def put(piece: _Piece, scope: anyio.CancelScope) -> None:
            async with limiter:
                if _expiring(target):
                    outcomes.append(False)
                    return
                try:
                    reader = await _open_reader(source)
                except Exception as error:
                    failures.append(error)
                    scope.cancel()
                    return
                try:
                    await self._client._storage(
                        "PUT",
                        piece.url,
                        headers=_headers(target, piece),
                        content=lambda: _async_chunks(reader, piece),
                        timeout=timeout,
                        max_retries=max_retries,
                    )
                except ZeroGenError as error:
                    if error.status != 403:
                        failures.append(error)
                        scope.cancel()
                        return
                    outcomes.append(error)
                    return
                except Exception as error:
                    failures.append(error)
                    scope.cancel()
                    return
                finally:
                    reader.close()
                outcomes.append(True)

        async with anyio.create_task_group() as group:
            for piece in pieces:
                group.start_soon(put, piece, group.cancel_scope)
        if failures:
            raise failures[0]
        refusals = [outcome for outcome in outcomes if isinstance(outcome, ZeroGenError)]
        return outcomes.count(True), refusals[0] if refusals else None

    async def _finish(
        self, upload_id: str, source: _File, part_concurrency: int, options: RequestOptions
    ) -> CompletedUpload:
        """Completes the upload, sending any parts completing says are missing, and waits while
        it processes."""
        completing = _complete_options(options, self._client.timeout)
        attempt = 1
        while True:
            try:
                upload, response = await self._client._request_with_response(
                    Upload.model_validate,
                    "POST",
                    f"{_path(upload_id)}/complete",
                    wait=MAX_WAIT_SECONDS,
                    options=completing,
                )
                break
            except ZeroGenError as error:
                if attempt >= _COMPLETES or not _missing_parts(error):
                    raise
            attempt += 1
            await self._send(upload_id, None, source, part_concurrency, options)
        while response.status_code == 202:
            upload, response = await self._client._request_with_response(
                Upload.model_validate,
                "GET",
                _path(upload_id),
                wait=MAX_WAIT_SECONDS,
                options=options,
            )
        return _settled(upload, response)

    async def create(
        self, body: CreateUploadRequest, /, **options: Unpack[PostRequestOptions]
    ) -> Upload:
        """Starts an upload. PUT the file's bytes to the returned target, in one PUT or a PUT for
        each part, then complete it. A retry with the same `idempotency_key` returns the upload
        as it is now, with a fresh target while it waits for bytes."""
        return await self._client._request(
            Upload.model_validate, "POST", "/uploads", body=body, options=options
        )

    async def get(
        self, upload_id: str, /, *, wait: int | None = None, **options: Unpack[RequestOptions]
    ) -> Upload:
        """Reads one of your uploads: whether it waits for bytes, is processing, is completed
        with its asset, or failed with its `error`. It never carries a target; use `reissue_target`.

        Args:
            wait: Seconds the API may hold the response while the upload processes, up to 60.
        """
        return await self._client._request(
            Upload.model_validate, "GET", _path(upload_id), wait=wait, options=options
        )

    async def reissue_target(
        self, upload_id: str, /, **options: Unpack[PostRequestOptions]
    ) -> Upload:
        """Signs a pending upload's target again, after its `expiresAt` or to resume a transfer.
        An upload in parts gets a PUT only for each part not yet stored at its full size; no
        parts means every part is stored, so complete it. An upload that no longer waits for
        bytes raises `invalid_state`."""
        return await self._client._request(
            Upload.model_validate, "POST", f"{_path(upload_id)}/target", options=options
        )

    async def complete(
        self, upload_id: str, /, *, wait: int | None = None, **options: Unpack[PostRequestOptions]
    ) -> Upload:
        """Checks that the bytes are stored and makes them a Library asset, as `processing` until
        it's `completed` or `failed`. Missing or wrong-sized parts raise `validation_failed` with
        their numbers in `details["missingParts"]`. Completing again is safe.

        Args:
            wait: Seconds the API may hold the response while the upload processes, up to 60.
        """
        return await self._client._request(
            Upload.model_validate,
            "POST",
            f"{_path(upload_id)}/complete",
            wait=wait,
            options=options,
        )
