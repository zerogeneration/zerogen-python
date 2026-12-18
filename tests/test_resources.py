from __future__ import annotations

import asyncio
import hashlib
import io
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, get_args

import httpx
import pytest
from conftest import MakeClient
from fakes import (
    DECLARATION,
    ENDED_AT,
    Fake,
    api_error,
    asset,
    collect,
    declared,
    first_page,
    json_response,
    model,
    page,
    preview,
    raises,
    run,
    run_body,
    run_output,
    transform_body,
    upload,
)
from typing_extensions import get_type_hints

from zerogen import (
    AsyncZeroGen,
    AudioRecipe,
    FrameRecipe,
    ImageRecipe,
    Lut,
    TransformRecipe,
    VideoRecipe,
    WaitCancelledError,
    ZeroGen,
    ZeroGenError,
    has_ended,
)
from zerogen.types import (
    CreateUploadRequestNaming,
    Run,
    TransformAssetRequestRecipe3Convert,
    TransformRun,
)

HELLO = b"hello"
HELLO_SHA256 = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
TARGET = {
    "method": "PUT",
    "url": "https://storage.example.com/u1",
    "headers": {"Content-Type": "image/png"},
    "expiresAt": "2099-01-01T00:00:00.000Z",
}


def test_create_and_wait_holds_the_create_then_waits_until_the_run_ends(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(run_body(status="running"), 202),
        json_response(run_body(status="running"), 202),
        json_response(run_body(status="succeeded")),
    )
    ended = run(
        zerogen.runs.create_and_wait(
            {"model": "openai/gpt-image-2/generate", "prompt": "A lighthouse at dawn"},
            idempotency_key="job-1",
        )
    )
    assert ended.status == "succeeded"
    assert [f"{call.method} {call.url} {call.headers['prefer']}" for call in calls] == [
        "POST https://api.zerogen.com/v1/runs wait=60",
        "GET https://api.zerogen.com/v1/runs/g1 wait=60",
        "GET https://api.zerogen.com/v1/runs/g1 wait=60",
    ]
    assert calls[0].json() == {
        "model": "openai/gpt-image-2/generate",
        "prompt": "A lighthouse at dawn",
    }
    assert calls[0].headers["idempotency-key"] == "job-1"
    assert calls[0].timeout["read"] == 180


def test_create_and_wait_returns_a_run_that_ended_within_the_create(
    make_client: MakeClient,
) -> None:
    failed = run_body(
        status="failed",
        error={
            "code": "provider_error",
            "message": "The provider failed.",
            "param": None,
            "retryable": True,
            "details": None,
        },
    )
    zerogen, calls = make_client(json_response(failed))
    ended = run(zerogen.runs.create_and_wait({"model": "openai/gpt-image-2/generate"}))
    assert ended.status == "failed"
    assert ended.error is not None
    assert ended.error.code == "provider_error"
    assert len(calls) == 1


def test_waits_with_each_read_held_for_the_poll_and_reports_every_run(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(run_body(status="queued")),
        json_response(run_body(status="running")),
        json_response(run_body(status="succeeded")),
    )
    updates: list[Run] = []
    ended = run(zerogen.runs.wait_for("g1", poll=5, on_update=updates.append))
    assert ended.status == "succeeded"
    assert [update.status for update in updates] == ["queued", "running", "succeeded"]
    assert updates[-1] is ended
    assert [call.headers["prefer"] for call in calls] == ["wait=5"] * 3
    assert calls[0].timeout["read"] == 125


def test_awaits_an_async_update_callback() -> None:
    fake = Fake(
        [json_response(run_body(status="running")), json_response(run_body("g1", "failed"))]
    )
    zerogen = AsyncZeroGen(
        api_key="zg_test_key",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake.handle)),
    )
    statuses: list[str] = []

    async def report(update: Run) -> None:
        await asyncio.sleep(0)
        statuses.append(update.status)

    ended = asyncio.run(zerogen.runs.wait_for("g1", on_update=report))
    assert ended.status == "failed"
    assert statuses == ["running", "failed"]
    assert fake.calls[0].headers["prefer"] == "wait=60"


@pytest.mark.parametrize("poll", [0, 61])
def test_refuses_a_poll_outside_1_to_60_seconds(make_client: MakeClient, poll: int) -> None:
    zerogen, calls = make_client()
    error = raises(ValueError, lambda: zerogen.runs.wait_for("g1", poll=poll))
    assert str(error) == "poll takes 1 to 60 seconds."
    assert calls == []


def held_read(release: threading.Event, status: str = "running") -> Any:
    """A read the API holds until `release` is set, as it holds a long poll."""

    def reply(request: httpx.Request) -> httpx.Response:
        release.wait(10)
        return json_response(run_body(status=status))

    return reply


def test_stops_waiting_as_soon_as_the_cancel_event_is_set() -> None:
    release = threading.Event()
    fake = Fake([held_read(release)])
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    started = time.monotonic()
    try:
        with pytest.raises(WaitCancelledError) as caught:
            zerogen.runs.wait_for("g1", cancel=cancel)
        assert time.monotonic() - started < 2
    finally:
        release.set()
    assert caught.value.run_id == "g1"
    assert str(caught.value) == "Stopped waiting for run g1; it keeps running."
    assert len(fake.calls) == 1


def test_doesnt_read_once_the_cancel_event_is_set() -> None:
    fake = Fake([json_response(run_body(status="running"))])
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    cancel = threading.Event()
    updates: list[Run] = []

    def stop(update: Run) -> None:
        updates.append(update)
        cancel.set()

    with pytest.raises(WaitCancelledError):
        zerogen.runs.wait_for("g1", poll=1, on_update=stop, cancel=cancel)
    assert [update.status for update in updates] == ["running"]
    assert len(fake.calls) == 1


def test_waits_out_a_run_and_reports_errors_with_a_cancel_event_never_set() -> None:
    fake = Fake(
        [
            json_response(run_body(status="running")),
            json_response(run_body(status="succeeded")),
            api_error(404, "not_found"),
        ]
    )
    zerogen = ZeroGen(
        api_key="zg_test_key", http_client=httpx.Client(transport=httpx.MockTransport(fake.handle))
    )
    cancel = threading.Event()
    assert zerogen.runs.wait_for("g1", cancel=cancel).status == "succeeded"
    with pytest.raises(ZeroGenError) as caught:
        zerogen.runs.wait_for("g2", cancel=cancel)
    assert caught.value.code == "not_found"


def test_reads_who_made_a_run_and_where_to_open_it(make_client: MakeClient) -> None:
    url = "https://acme.zerogen.com/generate?run=g1"
    zerogen, _ = make_client(
        json_response(run_body(createdVia="agent", webUrl=url)),
        json_response(run_body(createdBy=None, createdVia=None)),
    )
    made = run(zerogen.runs.get("g1"))
    assert made.created_by is not None
    assert (made.created_by.id, made.created_via, made.web_url) == ("u1", "agent", url)
    unknown = run(zerogen.runs.get("g1"))
    assert (unknown.created_by, unknown.created_via, unknown.web_url) == (None, None, None)


def test_sends_labels_and_a_draft_upscale_as_given(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(run_body()), json_response(run_body()))
    run(zerogen.runs.create({"model": "a/b/generate", "prompt": "A dawn", "labelIds": ["l1"]}))
    run(
        zerogen.runs.create(
            {"model": "a/b/generate", "upscaleDraft": {"runId": "g0", "outputIndex": 1}}
        )
    )
    assert calls[0].json()["labelIds"] == ["l1"]
    assert calls[1].json() == {
        "model": "a/b/generate",
        "upscaleDraft": {"runId": "g0", "outputIndex": 1},
    }


def test_reads_statuses_and_fields_it_doesnt_know_yet(make_client: MakeClient) -> None:
    zerogen, _ = make_client(json_response(run_body(status="paused", priority="high")))
    later = run(zerogen.runs.get("g1"))
    assert later.status == "paused"
    assert not has_ended(later)
    assert later.model_extra == {"priority": "high"}


def test_stops_waiting_when_the_run_ends_with_a_status_it_doesnt_know(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(run_body(status="paused"), 202),
        json_response(run_body(status="expired", endedAt=ENDED_AT)),
    )
    ended = run(zerogen.runs.wait_for("g1"))
    assert (ended.status, ended.ended_at) == (
        "expired",
        datetime(2026, 10, 25, 0, 0, 10, tzinfo=timezone.utc),
    )
    assert has_ended(ended)
    assert len(calls) == 2


def test_reads_what_a_run_is_and_what_it_was_asked(make_client: MakeClient) -> None:
    request = {
        "model": "google/nano-banana-2/edit",
        "prompt": "Make it dusk",
        "inputs": [{"role": "source", "assetId": "a0"}],
        "continuation": "none",
    }
    zerogen, calls = make_client(
        json_response(run_body(status="succeeded", request=request)),
        json_response(run_body(status="queued")),
    )
    ended = run(zerogen.runs.get("g1"))
    assert (ended.kind, ended.ended_at is not None) == ("generation", True)
    assert ended.request is not None
    again = ended.request.model_dump(by_alias=True, exclude_none=True)
    assert again == request
    run(zerogen.runs.create(again))  # type: ignore[arg-type]
    assert calls[1].json() == request


def test_quotes_with_the_inputs_a_create_would_use(make_client: MakeClient) -> None:
    quote = {
        "model": "a/b/edit",
        "inputs": [{"role": "source", "assetId": "a9"}],
        "billing": {"mode": "platform", "quotedMicroUsd": 42000},
    }
    zerogen, calls = make_client(json_response(quote))
    priced = run(
        zerogen.runs.quote(
            {"model": "a/b/edit", "inputs": [{"role": "source", "url": "https://x.test/a.png"}]}
        )
    )
    assert [(i.role, i.asset_id) for i in priced.inputs] == [("source", "a9")]
    assert priced.billing.quoted_micro_usd == 42000
    assert calls[0].url == "https://api.zerogen.com/v1/runs/quote"


def test_lists_the_organizations_runs_by_who_started_them_status_and_time(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(json_response(page()), json_response(page()))
    first_page(
        zerogen.runs.list(
            created_by=["u1", "u2"],
            status=["failed", "cancelled"],
            created_after=datetime(2026, 11, 10, tzinfo=timezone.utc),
            created_before="2026-11-11T00:00:00Z",
            limit=100,
        )
    )
    first_page(zerogen.runs.list(created_by="u1", status="running"))
    assert [call.url for call in calls] == [
        "https://api.zerogen.com/v1/runs?createdBy=u1&createdBy=u2&status=failed&status=cancelled"
        "&createdAfter=2026-11-10T00%3A00%3A00%2B00%3A00&createdBefore=2026-11-11T00%3A00%3A00Z"
        "&limit=100",
        "https://api.zerogen.com/v1/runs?createdBy=u1&status=running",
    ]


def test_refuses_a_time_filter_without_a_time_zone(make_client: MakeClient) -> None:
    zerogen, calls = make_client()
    with pytest.raises(ValueError, match="time zone"):
        first_page(zerogen.runs.list(created_after=datetime(2026, 11, 10)))
    assert calls == []


def test_transforms_an_asset_and_waits_for_the_copy(make_client: MakeClient) -> None:
    recipe: TransformRecipe = {"trim": {"startSeconds": 2, "endSeconds": 8}, "removeAudio": True}
    zerogen, calls = make_client(
        json_response(transform_body(status="running", reused=False), 202),
        json_response(transform_body(status="succeeded", outputs=[run_output(0)])),
        json_response(transform_body(status="succeeded", reused=True, outputs=[run_output(0)])),
    )
    ended = run(zerogen.assets.transform_and_wait("a0", {"recipe": recipe, "folderId": "f1"}))
    assert isinstance(ended, TransformRun)
    assert (ended.kind, ended.status, ended.reused, ended.request) == (
        "transform",
        "succeeded",
        False,
        None,
    )
    assert ended.outputs[0].asset is not None
    assert ended.outputs[0].asset.id == "a1"
    reused = run(zerogen.assets.transform("a0", {"recipe": recipe}, wait=10))
    assert reused.reused
    assert [f"{call.method} {call.url} {call.headers['prefer']}" for call in calls] == [
        "POST https://api.zerogen.com/v1/assets/a0/transform wait=60",
        "GET https://api.zerogen.com/v1/runs/g1 wait=60",
        "POST https://api.zerogen.com/v1/assets/a0/transform wait=10",
    ]
    assert calls[0].json() == {"recipe": recipe, "folderId": "f1"}
    assert "idempotency-key" not in calls[1].headers


def test_names_each_transform_recipe_by_what_it_makes() -> None:
    def keys(recipe: type) -> set[str]:
        return set(get_type_hints(recipe))

    assert "extractFrame" in keys(FrameRecipe)
    assert {"crop", "convert"} <= keys(ImageRecipe)
    assert "trim" not in keys(ImageRecipe)
    assert {"trim", "frameRate", "reverse", "lengthen"} <= keys(VideoRecipe)
    assert keys(AudioRecipe) == {"trim", "convert"}
    assert "mp3" in get_args(get_type_hints(TransformAssetRequestRecipe3Convert)["format"])
    assert set(get_args(TransformRecipe)) == {FrameRecipe, ImageRecipe, VideoRecipe, AudioRecipe}
    assert set(Lut.model_fields) >= {"id", "input_color"}


def test_reads_each_outputs_preview_or_null_until_its_made(make_client: MakeClient) -> None:
    video = preview("a1", clip=True)
    outputs = [
        run_output(0, mimeType="video/mp4", durationMs=8000, preview=video),
        run_output(1, mimeType="video/mp4", durationMs=8000),
    ]
    zerogen, _ = make_client(json_response(run_body(status="succeeded", outputs=outputs)))
    ended = run(zerogen.runs.get("g1"))
    clip, fresh = (output.asset for output in ended.outputs)
    assert clip is not None
    assert clip.preview is not None
    assert clip.preview.image96_url == video["image96Url"]
    assert clip.preview.image512_url == video["image512Url"]
    assert clip.preview.video_url == video["videoUrl"]
    assert clip.preview.expires_at == datetime(2026, 10, 25, 0, 5, tzinfo=timezone.utc)
    assert fresh is not None
    assert fresh.preview is None


def test_lists_every_page_with_the_same_filters(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response({"data": [run_body("g1"), run_body("g2")], "nextCursor": "c2"}),
        json_response({"data": [run_body("g3")], "nextCursor": None}),
    )
    listed = collect(zerogen.runs.list(project_id="p1", limit=2))
    assert [item.id for item in listed] == ["g1", "g2", "g3"]
    assert [call.url for call in calls] == [
        "https://api.zerogen.com/v1/runs?projectId=p1&limit=2",
        "https://api.zerogen.com/v1/runs?projectId=p1&limit=2&cursor=c2",
    ]


def test_returns_a_list_as_its_first_page(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response({"data": [model("a/b/generate")], "nextCursor": "c2"}),
        json_response({"data": [model("a/c/generate")], "nextCursor": None}),
    )
    page = first_page(zerogen.models.list(capability="video", audio=True))
    assert len(page.data) == 1
    assert page.next_cursor == "c2"
    assert page.has_next_page()
    assert len(calls) == 1
    assert calls[0].url == "https://api.zerogen.com/v1/models?capability=video&audio=true"
    last = run(page.get_next_page())
    assert [item.id for item in last.data] == ["a/c/generate"]
    assert not last.has_next_page()


def test_lists_music_models_and_reads_a_sound_effect_model(make_client: MakeClient) -> None:
    effect = {
        **model("e/s/text-to-sound-effect"),
        "capability": "soundEffect",
        "operation": "text-to-sound-effect",
    }
    zerogen, calls = make_client(json_response({"data": [effect], "nextCursor": None}))
    found = first_page(zerogen.models.list(capability="music")).data[0]
    assert calls[0].url == "https://api.zerogen.com/v1/models?capability=music"
    assert (found.capability, found.operation) == ("soundEffect", "text-to-sound-effect")


def test_lists_video_models_that_cant_generate_audio(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response({"data": [], "nextCursor": None}))
    first_page(zerogen.models.list(audio=False))
    assert calls[0].url == "https://api.zerogen.com/v1/models?audio=false"


def test_uploads_bytes_to_the_target_without_the_api_key_then_completes(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(200),
        json_response(upload(inputAssetId="a1")),
    )
    ready = run(zerogen.uploads.upload(HELLO, filename="shot.PNG", project_id="p1"))
    asset_id: str = ready.input_asset_id
    assert asset_id == "a1"
    assert ready.status == "completed"
    assert calls[0].json() == {
        "filename": "shot.PNG",
        "mimeType": "image/png",
        "sizeBytes": 5,
        "sha256": HELLO_SHA256,
        "projectId": "p1",
    }
    put = calls[1]
    assert (put.method, put.url, put.body) == ("PUT", "https://storage.example.com/u1", HELLO)
    assert put.headers["content-type"] == "image/png"
    assert put.headers["content-length"] == "5"
    assert "authorization" not in put.headers
    assert put.timeout["read"] == 120
    assert calls[2].url == "https://api.zerogen.com/v1/uploads/u1/complete"


def test_streams_a_path_again_when_the_target_asks_for_a_retry(
    make_client: MakeClient, tmp_path: Path
) -> None:
    content = bytes(range(256)) * 9000
    path = tmp_path / "storyboard.png"
    path.write_bytes(content)
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(503, headers={"Retry-After": "0"}),
        httpx.Response(200),
        json_response(upload()),
    )
    run(zerogen.uploads.upload(path))
    assert calls[0].json()["filename"] == "storyboard.png"
    assert calls[0].json()["sha256"] == hashlib.sha256(content).hexdigest()
    assert calls[1].body == content
    assert calls[2].body == content
    assert calls[2].headers["content-length"] == str(len(content))
    assert "transfer-encoding" not in calls[2].headers


def test_uploads_a_file_object_from_where_it_stands(make_client: MakeClient) -> None:
    file = io.BytesIO(b"skip:" + HELLO)
    file.seek(5)
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(200),
        json_response(upload()),
    )
    run(zerogen.uploads.upload(file, filename="hello.png"))
    assert calls[0].json()["sizeBytes"] == 5
    assert calls[0].json()["sha256"] == HELLO_SHA256
    assert calls[1].body == HELLO


def test_reuses_an_identical_file_the_project_already_has(
    make_client: MakeClient, tmp_path: Path
) -> None:
    path = tmp_path / "clip.mov"
    path.write_bytes(HELLO)
    # An API from before the rename answers ready for a finished upload.
    zerogen, calls = make_client(json_response(upload(status="ready", inputAssetId="a0")))
    with path.open("rb") as file:
        ready = run(zerogen.uploads.upload(file))
    assert ready.input_asset_id == "a0"
    assert ready.status == "completed"
    assert not ready.declaration_recorded
    assert calls[0].json()["filename"] == "clip.mov"
    assert calls[0].json()["mimeType"] == "video/quicktime"
    assert len(calls) == 1


NAMING: CreateUploadRequestNaming = {
    "presetId": None,
    "definition": {
        "delimiter": "_",
        "fields": [
            {
                "id": "shot",
                "kind": "shot",
                "label": "Shot",
                "prefix": "SH",
                "padding": 3,
                "step": 10,
                "sequence": "number",
                "artistFormat": "initials",
                "dateFormat": "YYYYMMDD",
                "defaultValue": "",
            }
        ],
    },
    "values": {"shot": "SH010"},
}


def test_declares_with_the_upload_and_names_the_new_asset(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(200),
        json_response(upload(inputAssetId="a1", runId="g9")),
    )
    ready = run(
        zerogen.uploads.upload(
            HELLO,
            filename="save.png",
            declaration=DECLARATION,
            naming=NAMING,
        )
    )
    assert ready.declaration_recorded
    assert ready.run_id == "g9"
    assert calls[0].json() == {
        "filename": "save.png",
        "mimeType": "image/png",
        "sizeBytes": 5,
        "sha256": HELLO_SHA256,
        **DECLARATION,
        "naming": NAMING,
    }
    assert [call.url for call in calls][2:] == ["https://api.zerogen.com/v1/uploads/u1/complete"]


def test_declares_the_identical_file_the_project_already_had(make_client: MakeClient) -> None:
    declaration = asset("a0", runId="g9", declared=declared())
    zerogen, calls = make_client(
        json_response(upload(inputAssetId="a0")), json_response(declaration)
    )
    ready = run(
        zerogen.uploads.upload(
            HELLO,
            filename="save.png",
            declaration=DECLARATION,
            naming=NAMING,
        )
    )
    assert ready.input_asset_id == "a0"
    assert ready.declaration_recorded
    assert ready.run_id is None
    declare = calls[1]
    assert (declare.method, declare.url) == (
        "POST",
        "https://api.zerogen.com/v1/assets/a0/declaration",
    )
    assert declare.json() == DECLARATION
    assert len(declare.headers["idempotency-key"]) == 36


@pytest.mark.parametrize(
    ("status", "code", "param", "reason"),
    [
        (409, "invalid_state", None, None),
        (403, "permission_denied", None, "not_creator"),
        (400, "validation_failed", "sources", None),
    ],
    ids=["declared or generated", "someone else's upload", "its own source"],
)
def test_keeps_a_reused_files_lineage_when_it_cant_take_the_declaration(
    make_client: MakeClient, status: int, code: str, param: str | None, reason: str | None
) -> None:
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(200),
        json_response(upload(inputAssetId="a0")),
        api_error(status, code, param=param, details={"reason": reason} if reason else None),
    )
    ready = run(
        zerogen.uploads.upload(
            HELLO,
            filename="save.png",
            declaration=DECLARATION,
        )
    )
    assert ready.input_asset_id == "a0"
    assert not ready.declaration_recorded
    assert calls[3].url == "https://api.zerogen.com/v1/assets/a0/declaration"


@pytest.mark.parametrize(
    "details", [{"reason": "scope_required", "scope": "library:read"}, None], ids=["scope", "none"]
)
def test_reports_a_declaration_refused_for_a_permission_other_than_the_uploaders(
    make_client: MakeClient, details: dict[str, Any] | None
) -> None:
    zerogen, _ = make_client(
        json_response(upload(inputAssetId="a0")),
        api_error(403, "permission_denied", details=details),
    )
    error = raises(
        ZeroGenError,
        lambda: zerogen.uploads.upload(HELLO, filename="save.png", declaration=DECLARATION),
    )
    assert error.code == "permission_denied"
    assert error.reason == (details or {}).get("reason")


def test_reports_a_declaration_the_api_fails_for_another_reason(make_client: MakeClient) -> None:
    zerogen, _ = make_client(
        json_response(upload(inputAssetId="a0")), api_error(400, "validation_failed", param="tool")
    )
    error = raises(
        ZeroGenError,
        lambda: zerogen.uploads.upload(
            HELLO,
            filename="save.png",
            declaration=DECLARATION,
        ),
    )
    assert (error.code, error.param) == ("validation_failed", "tool")


def test_needs_a_name_and_a_type_it_can_send(make_client: MakeClient) -> None:
    zerogen, calls = make_client()
    with pytest.raises(ValueError, match="filename"):
        run(zerogen.uploads.upload(HELLO))
    with pytest.raises(ValueError, match="mime_type"):
        run(zerogen.uploads.upload(HELLO, filename="notes.txt"))
    assert calls == []


def test_reports_a_target_refusing_the_bytes_when_the_api_cant_reissue_it(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(upload(status="upload_required", inputAssetId=None, upload=TARGET), 201),
        httpx.Response(403, text="<Error><Code>AccessDenied</Code></Error>"),
        api_error(404, "not_found"),
    )
    error = raises(ZeroGenError, lambda: zerogen.uploads.upload(HELLO, filename="hello.png"))
    assert type(error) is ZeroGenError
    assert error.message == (
        "Upload u1's target expired, and this API can't sign a new one. Upload the file again."
    )
    assert (error.status, error.code, error.retryable) == (403, "unexpected_response", False)
    refusal = error.__cause__
    assert isinstance(refusal, ZeroGenError)
    assert (refusal.status, str(refusal)) == (
        403,
        "unexpected_response: Storage answered HTTP 403: AccessDenied",
    )
    assert calls[2].url == "https://api.zerogen.com/v1/uploads/u1/target"
    assert len(calls) == 3


def test_completes_an_upload_with_a_new_idempotency_key(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(upload()), api_error(404, "not_found"))
    run(zerogen.uploads.complete("u1"))
    raises(Exception, lambda: zerogen.uploads.get("missing"))
    assert calls[0].headers["idempotency-key"]
    assert calls[1].url == "https://api.zerogen.com/v1/uploads/missing"
