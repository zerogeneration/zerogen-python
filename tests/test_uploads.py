"""The recoverable upload flow: parts, new targets, missing parts, waiting while the upload
processes, failures, resuming and cancelling, against the API before and after asynchronous
completion."""

from __future__ import annotations

import io
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from conftest import MakeClient
from fakes import Call, Fake, api_error, json_response, raises, run, upload

from zerogen import (
    AsyncZeroGen,
    FileTokenStore,
    UploadCancelledError,
    UploadFailedError,
    UploadPart,
    UploadPartsTarget,
    UploadSingleTarget,
    UploadTarget,
    ZeroGen,
    ZeroGenError,
)
from zerogen.types import Upload, UploadUpload, UploadUpload1, UploadUpload1Part

API = "https://api.zerogen.com/v1"
STORAGE = "https://storage.example.com"
CONTENT = bytes(range(10)) * 300 + b"tail"
"""3,004 bytes, sent in parts of 1,200, 1,200 and 604 bytes."""
LATER = "2099-01-01T00:00:00.000Z"
TOKEN = "https://auth.zerogen.com/oauth2/token"


def signed_in(path: Path, access: str = "a1") -> FileTokenStore:
    """A sign-in stored for the API, with an access token good for an hour."""
    store = FileTokenStore(path)
    store.save(
        json.dumps(
            {
                "version": 1,
                "resource": API,
                "clientId": "client_1",
                "tokenEndpoint": TOKEN,
                "revocationEndpoint": "https://auth.zerogen.com/oauth2/revoke",
                "refreshToken": "r1",
                "accessToken": access,
                "expiresAt": time.time() + 3600,
            }
        )
    )
    return store


def part(number: int, url: str | None = None) -> dict[str, Any]:
    offset = (number - 1) * 1200
    size = min(1200, len(CONTENT) - offset)
    return {
        "partNumber": number,
        "offsetBytes": offset,
        "sizeBytes": size,
        "url": url or f"{STORAGE}/u1/{number}?X-Amz-Signature=s{number}",
    }


def parts(*numbers: int, expires_at: str = LATER, **urls: str) -> dict[str, Any]:
    return {
        "method": "PUT",
        "partSizeBytes": 1200,
        "partCount": 3,
        "parts": [part(number, urls.get(f"p{number}")) for number in numbers],
        "headers": {},
        "expiresAt": expires_at,
    }


def single(
    url: str = f"{STORAGE}/u1?X-Amz-Signature=s0", expires_at: str = LATER
) -> dict[str, Any]:
    return {
        "method": "PUT",
        "url": url,
        "headers": {"Content-Type": "video/mp4"},
        "expiresAt": expires_at,
    }


def pending(target: dict[str, Any] | None) -> dict[str, Any]:
    return upload(status="upload_required", inputAssetId=None, upload=target, error=None)


def processing() -> dict[str, Any]:
    return upload(status="processing", inputAssetId=None, error=None)


def completed_upload() -> dict[str, Any]:
    return upload(inputAssetId="a1", error=None)


def storage(*responses: httpx.Response) -> Any:
    """Replies to storage requests in whatever order they arrive, by URL: each URL's replies in
    turn, and 200 when it has none left."""
    by_url: dict[str, list[httpx.Response]] = {}
    for response in responses:
        by_url.setdefault(str(response.extensions["for"]), []).append(response)

    def reply(request: httpx.Request) -> httpx.Response:
        queued = by_url.get(str(request.url), [])
        return queued.pop(0) if queued else httpx.Response(200)

    return reply


def refuse(url: str, status: int = 403) -> httpx.Response:
    return httpx.Response(
        status,
        text="<Error><Code>AccessDenied</Code><Message>Request has expired</Message></Error>",
        extensions={"for": url},
    )


def puts(calls: list[Call]) -> dict[str, bytes]:
    return {call.url: call.body for call in calls if call.method == "PUT"}


def api_calls(calls: list[Call]) -> list[str]:
    return [f"{call.method} {call.url}" for call in calls if call.url.startswith(API)]


@pytest.fixture(params=["bytes", "path", "file object"])
def source(request: pytest.FixtureRequest, tmp_path: Path) -> Any:
    if request.param == "bytes":
        return CONTENT
    path = tmp_path / "cut.mp4"
    path.write_bytes(CONTENT)
    return path if request.param == "path" else io.BytesIO(CONTENT)


def test_sends_a_file_in_parts_at_once_and_waits_while_it_processes(
    make_client: MakeClient, source: Any
) -> None:
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage()] * 3,
        json_response(processing(), 202),
        json_response(processing(), 202),
        json_response(completed_upload()),
    )
    finished = run(zerogen.uploads.upload(source, filename="cut.mp4", part_concurrency=2))
    assert (finished.status, finished.input_asset_id) == ("completed", "a1")
    sent = puts(calls)
    assert sent == {
        part(1)["url"]: CONTENT[:1200],
        part(2)["url"]: CONTENT[1200:2400],
        part(3)["url"]: CONTENT[2400:],
    }
    for call in calls:
        if call.method == "PUT":
            assert call.headers["content-length"] == str(len(call.body))
            assert "authorization" not in call.headers
            assert call.timeout["read"] == 120
    assert api_calls(calls) == [
        f"POST {API}/uploads",
        f"POST {API}/uploads/u1/complete",
        f"GET {API}/uploads/u1",
        f"GET {API}/uploads/u1",
    ]
    complete, *reads = [call for call in calls if call.url.startswith(f"{API}/uploads/u1")]
    assert complete.headers["prefer"] == "wait=60"
    assert complete.timeout["read"] == 960
    assert [read.headers["prefer"] for read in reads] == ["wait=60", "wait=60"]


def test_completes_at_once_on_an_api_without_parts_or_async_completion(
    make_client: MakeClient,
) -> None:
    old_target = single()
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=old_target), 201),
        httpx.Response(200),
        json_response(upload(inputAssetId="a1")),
    )
    finished = run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert (finished.input_asset_id, finished.error) == ("a1", None)
    assert calls[1].body == CONTENT
    assert calls[1].headers["content-type"] == "video/mp4"
    assert len(calls) == 3


def test_ends_an_upload_whose_target_expires_on_an_api_without_targets(
    make_client: MakeClient,
) -> None:
    soon = (datetime.now(timezone.utc) + timedelta(seconds=20)).isoformat()
    old_target = single(expires_at=soon)
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=old_target), 201),
        api_error(404, "not_found"),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert error.message == (
        "Upload u1's target expired, and this API can't sign a new one. Upload the file again."
    )
    assert (error.status, error.code, error.request_id) == (404, "not_found", "req_test")
    assert isinstance(error.__cause__, ZeroGenError)
    assert error.__cause__.status == 404
    assert api_calls(calls) == [f"POST {API}/uploads", f"POST {API}/uploads/u1/target"]
    assert len(calls) == 2


def test_a_caller_catching_zerogen_error_catches_an_api_that_cant_sign_a_new_target(
    make_client: MakeClient,
) -> None:
    zerogen, _ = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=single()), 201),
        refuse(single()["url"]),
        api_error(404, "not_found"),
    )
    caught: ZeroGenError | None = None
    try:
        run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    except ZeroGenError as error:
        caught = error
    assert caught is not None
    assert "this API can't sign a new one" in caught.message
    assert (caught.status, caught.code) == (403, "unexpected_response")


def test_sends_a_refused_part_again_on_a_new_target(make_client: MakeClient) -> None:
    again = f"{STORAGE}/u1/2?X-Amz-Signature=new"
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage(refuse(part(2)["url"]))] * 3,
        json_response(pending(parts(2, p2=again))),
        storage(),
        json_response(completed_upload()),
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert puts(calls)[again] == CONTENT[1200:2400]
    target = next(call for call in calls if call.url == f"{API}/uploads/u1/target")
    assert (target.method, target.body) == ("POST", b"")
    assert len(target.headers["idempotency-key"]) == 36
    assert [call.url for call in calls if call.method == "PUT"].count(part(1)["url"]) == 1


def test_takes_a_new_target_rather_than_start_a_part_on_one_about_to_expire(
    make_client: MakeClient,
) -> None:
    soon = (datetime.now(timezone.utc) + timedelta(seconds=20)).isoformat()
    zerogen, calls = make_client(
        json_response(pending(single(expires_at=soon)), 201),
        json_response(pending(single(f"{STORAGE}/u1?X-Amz-Signature=fresh"))),
        httpx.Response(200),
        json_response(completed_upload()),
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert [f"{call.method} {call.url}" for call in calls] == [
        f"POST {API}/uploads",
        f"POST {API}/uploads/u1/target",
        f"PUT {STORAGE}/u1?X-Amz-Signature=fresh",
        f"POST {API}/uploads/u1/complete",
    ]


def test_sends_the_parts_completing_says_are_missing(make_client: MakeClient) -> None:
    again = f"{STORAGE}/u1/2?X-Amz-Signature=new"
    # details.missingParts is the contract; the error's param isn't.
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage()] * 3,
        api_error(400, "validation_failed", details={"missingParts": [2]}),
        json_response(pending(parts(2, p2=again))),
        storage(),
        json_response(completed_upload()),
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert api_calls(calls) == [
        f"POST {API}/uploads",
        f"POST {API}/uploads/u1/complete",
        f"POST {API}/uploads/u1/target",
        f"POST {API}/uploads/u1/complete",
    ]
    assert puts(calls)[again] == CONTENT[1200:2400]


def test_completes_at_most_three_times_for_missing_parts(make_client: MakeClient) -> None:
    missing = api_error(400, "validation_failed", param="parts", details={"missingParts": [2]})
    zerogen, calls = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        missing,
        json_response(pending(single())),
        httpx.Response(200),
        missing,
        json_response(pending(single())),
        httpx.Response(200),
        missing,
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert (error.code, error.details) == ("validation_failed", {"missingParts": [2]})
    assert api_calls(calls).count(f"POST {API}/uploads/u1/complete") == 3


def test_gives_up_after_three_rounds_that_store_no_part(make_client: MakeClient) -> None:
    url = single()["url"]
    zerogen, calls = make_client(
        json_response(pending(single()), 201),
        storage(refuse(url)),
        json_response(pending(single())),
        storage(refuse(url)),
        json_response(pending(single())),
        storage(refuse(url)),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert (error.status, error.code) == (403, "unexpected_response")
    assert "Signature" not in str(error)
    assert [call.method for call in calls] == ["POST", "PUT", "POST", "PUT", "POST", "PUT"]


def test_keeps_reissuing_while_each_round_stores_a_part(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage(refuse(part(2)["url"]), refuse(part(3)["url"]))] * 3,
        json_response(pending(parts(2, 3))),
        *[storage(refuse(part(3)["url"]))] * 2,
        json_response(pending(parts(3))),
        storage(),
        json_response(completed_upload()),
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4", part_concurrency=1))
    assert api_calls(calls).count(f"POST {API}/uploads/u1/target") == 2


def test_raises_the_uploads_error_when_it_fails(make_client: MakeClient) -> None:
    error_body = {
        "code": "internal",
        "message": "The upload stalled three times.",
        "param": None,
        "retryable": True,
        "details": {"reason": "stalled"},
    }
    failed = upload(status="failed", inputAssetId=None, error=error_body)
    zerogen, _ = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        json_response(processing(), 202),
        json_response(failed),
    )
    error: UploadFailedError = raises(
        UploadFailedError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4")
    )
    assert issubclass(UploadFailedError, ZeroGenError)
    assert (error.status, error.code, error.message) == (200, "internal", error_body["message"])
    assert (error.reason, error.details, error.retryable) == (
        "stalled",
        {"reason": "stalled"},
        True,
    )
    assert (error.upload_id, error.upload.status, error.request_id) == ("u1", "failed", "req_test")


def test_keeps_reading_while_the_api_holds_whatever_the_status_says(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        json_response(upload(status="verifying", inputAssetId=None, error=None), 202),
        json_response(upload(status="verifying", inputAssetId=None, error=None), 202),
        json_response(completed_upload()),
    )
    assert run(zerogen.uploads.upload(CONTENT, filename="cut.mp4")).input_asset_id == "a1"
    assert api_calls(calls)[-2:] == [f"GET {API}/uploads/u1"] * 2


def test_names_a_status_it_doesnt_know_once_the_api_stops_holding(
    make_client: MakeClient,
) -> None:
    zerogen, _ = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        json_response(
            upload(status="quarantined", inputAssetId=None, error=None),
            headers={"Request-Id": "req_last"},
        ),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert "'quarantined'" in error.message
    assert (error.status, error.code, error.retryable, error.request_id) == (
        200,
        "unexpected_response",
        False,
        "req_last",
    )


def test_raises_for_a_completed_upload_without_an_asset(make_client: MakeClient) -> None:
    zerogen, _ = make_client(
        json_response(upload(status="completed", inputAssetId=None, error=None), 201),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert error.message == "Upload u1 didn't complete."
    assert (error.status, error.code, error.retryable, error.request_id) == (
        201,
        "unexpected_response",
        False,
        "req_test",
    )


def test_gives_up_when_every_new_target_is_about_to_expire(make_client: MakeClient) -> None:
    soon = (datetime.now(timezone.utc) + timedelta(seconds=20)).isoformat()
    zerogen, calls = make_client(
        json_response(pending(single(expires_at=soon)), 201),
        json_response(pending(single(expires_at=soon))),
        json_response(pending(single(expires_at=soon)), headers={"Request-Id": "req_last"}),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    assert error.message == (
        "Upload u1's targets kept expiring before its parts could start. Check the system clock."
    )
    assert (error.status, error.code, error.retryable, error.request_id) == (
        200,
        "unexpected_response",
        False,
        "req_last",
    )
    assert [call.method for call in calls] == ["POST", "POST", "POST"]


def test_resumes_an_upload_by_sending_only_its_missing_parts(
    make_client: MakeClient, source: Any
) -> None:
    zerogen, calls = make_client(
        json_response(pending(None)),
        json_response(pending(parts(3))),
        storage(),
        json_response(processing(), 202),
        json_response(upload(inputAssetId="a1", runId="g9", error=None)),
    )
    resumed = run(zerogen.uploads.resume("u1", source))
    assert (resumed.input_asset_id, resumed.declaration_recorded) == ("a1", True)
    assert puts(calls) == {part(3)["url"]: CONTENT[2400:]}
    assert api_calls(calls) == [
        f"GET {API}/uploads/u1",
        f"POST {API}/uploads/u1/target",
        f"POST {API}/uploads/u1/complete",
        f"GET {API}/uploads/u1",
    ]


def test_resumes_an_upload_that_no_longer_waits_for_bytes(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(pending(None)),
        api_error(409, "invalid_state"),
        json_response(completed_upload()),
    )
    resumed = run(zerogen.uploads.resume("u1", CONTENT))
    assert (resumed.input_asset_id, resumed.declaration_recorded) == ("a1", False)
    assert api_calls(calls) == [
        f"GET {API}/uploads/u1",
        f"POST {API}/uploads/u1/target",
        f"POST {API}/uploads/u1/complete",
    ]


def test_resumes_a_processing_upload_without_asking_for_a_target(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(processing()),
        json_response(processing(), 202),
        json_response(completed_upload()),
    )
    assert run(zerogen.uploads.resume("u1", CONTENT)).input_asset_id == "a1"
    assert api_calls(calls) == [
        f"GET {API}/uploads/u1",
        f"POST {API}/uploads/u1/complete",
        f"GET {API}/uploads/u1",
    ]


def test_resumes_only_with_a_file_that_holds_the_missing_parts(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(pending(None)), json_response(pending(parts(3))))
    with pytest.raises(ValueError, match="isn't the file"):
        run(zerogen.uploads.resume("u1", CONTENT[:2500]))
    assert len(calls) == 2


def test_resumes_only_with_a_file_the_size_the_parts_imply(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(pending(None)), json_response(pending(parts(2))))
    with pytest.raises(ValueError, match="isn't the file"):
        run(zerogen.uploads.resume("u1", CONTENT * 2))
    assert len(calls) == 2


def test_resumes_only_with_a_file_that_ends_where_the_last_part_does(
    make_client: MakeClient,
) -> None:
    # One byte more still fits the last part's range, and would be left out of the asset.
    zerogen, calls = make_client(
        json_response(pending(None)),
        json_response(pending(parts(3))),
        httpx.Response(200),
        json_response(completed_upload()),
    )
    with pytest.raises(ValueError, match="isn't the file"):
        run(zerogen.uploads.resume("u1", CONTENT + b"x"))
    assert len(calls) == 2


def test_raises_an_async_uploads_file_error_as_itself(tmp_path: Path) -> None:
    path = tmp_path / "cut.mp4"
    path.write_bytes(CONTENT)
    fake = Fake([json_response(pending(parts(1, 2, 3)), 201)])
    zerogen = AsyncZeroGen(
        api_key="zg_test_key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
    )

    def remove(_: Upload) -> None:
        path.unlink()

    with pytest.raises(FileNotFoundError):
        anyio.run(lambda: zerogen.uploads.upload(path, on_created=remove))


def test_resumes_on_an_api_without_targets_by_failing_clearly(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=None)),
        api_error(404, "not_found"),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.resume("u1", CONTENT))
    assert error.message == (
        "This API can't sign a new target for an upload, so it can't resume one. Upload the "
        "file again."
    )
    assert (error.status, error.code) == (404, "not_found")
    assert isinstance(error.__cause__, ZeroGenError)
    assert api_calls(calls) == [f"GET {API}/uploads/u1", f"POST {API}/uploads/u1/target"]


def test_resumes_a_completed_upload_on_an_api_without_targets(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(upload()), json_response(upload()))
    assert run(zerogen.uploads.resume("u1", CONTENT)).input_asset_id == "a1"
    assert api_calls(calls) == [f"GET {API}/uploads/u1", f"POST {API}/uploads/u1/complete"]


def test_resumes_only_an_upload_the_api_knows(make_client: MakeClient) -> None:
    zerogen, calls = make_client(api_error(404, "not_found"))
    error = raises(ZeroGenError, lambda: zerogen.uploads.resume("u9", CONTENT))
    assert (error.status, error.code) == (404, "not_found")
    assert api_calls(calls) == [f"GET {API}/uploads/u9"]


@pytest.mark.parametrize("part_concurrency", [0, -1])
def test_refuses_a_part_concurrency_below_one_before_sending_anything(
    make_client: MakeClient, part_concurrency: int
) -> None:
    zerogen, calls = make_client()
    with pytest.raises(ValueError, match="part_concurrency"):
        run(zerogen.uploads.upload(CONTENT, filename="cut.mp4", part_concurrency=part_concurrency))
    with pytest.raises(ValueError, match="part_concurrency"):
        run(zerogen.uploads.resume("u1", CONTENT, part_concurrency=part_concurrency))
    assert calls == []


def test_hands_on_created_the_upload_before_sending_its_bytes(make_client: MakeClient) -> None:
    created: list[tuple[Upload, int]] = []
    zerogen, calls = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        json_response(completed_upload()),
    )
    run(
        zerogen.uploads.upload(
            CONTENT,
            filename="cut.mp4",
            on_created=lambda new: created.append((new, len(calls))),
        )
    )
    ((new, calls_then),) = created
    assert (new.id, new.status, calls_then) == ("u1", "upload_required", 1)


def test_awaits_an_async_on_created() -> None:
    fake = Fake(
        [
            json_response(pending(single()), 201),
            httpx.Response(200),
            json_response(completed_upload()),
        ]
    )
    zerogen = AsyncZeroGen(
        api_key="zg_test_key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
    )
    created: list[str] = []

    async def keep(new: Upload) -> None:
        await anyio.sleep(0)
        created.append(new.id)

    anyio.run(lambda: zerogen.uploads.upload(CONTENT, filename="cut.mp4", on_created=keep))
    assert created == ["u1"]


def test_sends_with_reissue_and_wait_on_the_low_level_methods(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(pending(parts(2))),
        json_response(processing(), 202),
        json_response(processing(), 202),
    )
    target = run(zerogen.uploads.reissue_target("u1", idempotency_key="resume-1")).upload
    assert isinstance(target, UploadUpload1)
    assert [p.part_number for p in target.parts] == [2]
    run(zerogen.uploads.complete("u1", wait=30))
    run(zerogen.uploads.get("u1", wait=5))
    assert calls[0].headers["idempotency-key"] == "resume-1"
    assert [call.headers.get("prefer") for call in calls] == [None, "wait=30", "wait=5"]
    assert "idempotency-key" not in calls[2].headers


def test_uploads_with_a_sign_in_and_organization_that_never_reach_storage(
    make_client: MakeClient, tmp_path: Path
) -> None:
    again = f"{STORAGE}/u1/2?X-Amz-Signature=new"
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage(refuse(part(2)["url"]))] * 3,
        json_response(pending(parts(2, p2=again))),
        storage(),
        json_response(processing(), 202),
        json_response(completed_upload()),
        token_store=signed_in(tmp_path / "login.json"),
        organization="o2",
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    api = [call for call in calls if call.url.startswith(API)]
    stored = [call for call in calls if call.url.startswith(STORAGE)]
    assert len(api) == 4
    assert len(stored) == 4
    for call in api:
        assert call.headers["authorization"] == "Bearer a1"
        assert call.headers["zerogen-organization"] == "o2"
    for call in stored:
        assert "authorization" not in call.headers
        assert "zerogen-organization" not in call.headers


def test_refreshes_a_refused_sign_in_while_completing_with_the_same_key(
    make_client: MakeClient, tmp_path: Path
) -> None:
    refreshed = json_response({"access_token": "a2", "token_type": "Bearer", "expires_in": 300})
    zerogen, calls = make_client(
        json_response(pending(single()), 201),
        httpx.Response(200),
        api_error(401, "invalid_token"),
        refreshed,
        json_response(completed_upload()),
        token_store=signed_in(tmp_path / "login.json"),
    )
    run(zerogen.uploads.upload(CONTENT, filename="cut.mp4"))
    refused, refresh, completed = calls[2:]
    assert refresh.url == TOKEN
    assert (refused.url, completed.url) == (f"{API}/uploads/u1/complete",) * 2
    assert refused.headers["authorization"] == "Bearer a1"
    assert completed.headers["authorization"] == "Bearer a2"
    assert refused.headers["idempotency-key"] == completed.headers["idempotency-key"]
    assert "authorization" not in calls[1].headers


def test_names_the_target_types() -> None:
    assert UploadSingleTarget is UploadUpload
    assert UploadPartsTarget is UploadUpload1
    assert UploadPart is UploadUpload1Part
    assert UploadTarget == UploadUpload | UploadUpload1
    loaded = Upload.model_validate(pending(parts(1)))
    assert isinstance(loaded.upload, UploadPartsTarget)
    assert isinstance(Upload.model_validate(pending(single())).upload, UploadSingleTarget)


class Tripwire(io.BytesIO):
    """A file that sets an event as soon as its second mebibyte is read."""

    def __init__(self, content: bytes, event: threading.Event) -> None:
        super().__init__(content)
        self.event = event

    def read(self, size: int | None = -1, /) -> bytes:
        if self.tell() >= 1024 * 1024:
            self.event.set()
        return super().read(size)


def upload_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("zerogen-upload-")]


def test_stops_a_sync_upload_partway_through_a_part_when_cancelled() -> None:
    cancel = threading.Event()
    content = bytes(3 * 1024 * 1024)
    fake = Fake(
        [
            json_response(pending(single()), 201),
            httpx.Response(200),
            json_response(completed_upload()),
        ]
    )
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    with pytest.raises(UploadCancelledError) as caught:
        zerogen.uploads.upload(
            Tripwire(content, cancel), filename="cut.mp4", sha256="0" * 64, cancel=cancel
        )
    assert caught.value.upload_id == "u1"
    assert [call.method for call in fake.calls] == ["POST"]
    assert upload_threads() == []


def test_holds_each_read_for_five_seconds_when_a_cancel_event_can_stop_it() -> None:
    fake = Fake(
        [
            json_response(pending(single()), 201),
            httpx.Response(200),
            json_response(processing(), 202),
            json_response(completed_upload()),
        ]
    )
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    zerogen.uploads.upload(CONTENT, filename="cut.mp4", cancel=threading.Event())
    assert [call.headers.get("prefer") for call in fake.calls[2:]] == ["wait=5", "wait=5"]
    assert upload_threads() == []


def test_stops_a_sync_upload_before_creating_it_when_already_cancelled() -> None:
    cancel = threading.Event()
    cancel.set()
    fake = Fake([])
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    with pytest.raises(UploadCancelledError) as caught:
        zerogen.uploads.upload(CONTENT, filename="cut.mp4", cancel=cancel)
    assert caught.value.upload_id is None
    assert fake.calls == []


def test_cancelling_an_async_upload_stops_every_part_at_once(tmp_path: Path) -> None:
    started: list[str] = []

    async def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "storage.example.com":
            started.append(str(request.url))
            await anyio.sleep(30)
            return httpx.Response(200)
        if request.url.path.endswith("/uploads"):
            return json_response(pending(parts(1, 2, 3)), 201)
        raise AssertionError(f"Unexpected request: {request.url}")

    zerogen = AsyncZeroGen(
        api_key="zg_test_key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )

    async def main() -> float:
        began = time.monotonic()
        with anyio.move_on_after(0.5) as scope:
            await zerogen.uploads.upload(path, filename="cut.mp4", part_concurrency=2)
        assert scope.cancelled_caught
        return time.monotonic() - began

    path = tmp_path / "cut.mp4"
    path.write_bytes(CONTENT)
    before = set(threading.enumerate())
    assert anyio.run(main) < 5
    assert len(started) == 2
    left = set(threading.enumerate()) - before
    for thread in left:
        thread.join(timeout=5)
    assert [thread for thread in left if thread.is_alive()] == []


class _ShortReads(io.BytesIO):
    """A file object that, like a raw stream, can return fewer bytes than it was asked for."""

    def read(self, size: int | None = -1, /) -> bytes:
        return super().read(7 if size is None or size < 0 else min(size, 7))


def test_reads_a_stream_that_returns_less_than_it_was_asked_for(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(pending(parts(1, 2, 3)), 201),
        *[storage()] * 3,
        json_response(completed_upload()),
    )
    run(zerogen.uploads.upload(_ShortReads(CONTENT), filename="cut.mp4"))
    assert puts(calls) == {
        part(1)["url"]: CONTENT[:1200],
        part(2)["url"]: CONTENT[1200:2400],
        part(3)["url"]: CONTENT[2400:],
    }


def test_task_cancel_waits_for_a_read_in_a_worker_thread() -> None:
    import asyncio

    class SlowFile(io.BytesIO):
        active = 0
        after_cancel = 0
        cancelled = False

        def read(self, size: int | None = -1, /) -> bytes:
            SlowFile.active += 1
            try:
                if SlowFile.cancelled:
                    SlowFile.after_cancel += 1
                time.sleep(0.3)
                return super().read(size)
            finally:
                SlowFile.active -= 1

    async def handle(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected request: {request.url}")

    zerogen = AsyncZeroGen(
        api_key="zg_test_key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )

    async def main() -> None:
        # Hashing reads the file in a worker thread; asyncio's own cancel doesn't wait for it.
        task = asyncio.create_task(zerogen.uploads.upload(SlowFile(CONTENT), filename="cut.mp4"))
        while not SlowFile.active:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        SlowFile.cancelled = True
        assert SlowFile.active == 0
        await asyncio.sleep(0.5)
        assert SlowFile.after_cancel == 0

    asyncio.run(main())
