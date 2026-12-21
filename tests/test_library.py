from __future__ import annotations

import asyncio
import io
import logging
import os
import stat
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NoReturn

import httpx
import pytest
from conftest import MakeClient
from fakes import (
    CREATOR,
    DECLARATION,
    FOLDER,
    LABEL,
    WORKFLOW,
    Client,
    Fake,
    api_error,
    asset,
    collect,
    declared,
    download_link,
    first_page,
    json_response,
    page,
    preview,
    raises,
    run,
)

from zerogen import (
    AsyncZeroGen,
    DownloadInfo,
    SavedDownload,
    ZeroGenConnectionError,
    ZeroGenError,
)
from zerogen.resources import _downloads as downloads_module
from zerogen.types import (
    CreateClipRequest,
    CreateSkillRequest,
    EditSkillRequest,
    PublishSkillRequest,
    RestoreSkillRequest,
)

API = "https://api.zerogen.com/v1"
SIGNED = "https://storage.example.com/a1.png?X-Amz-Expires=300&X-Amz-Signature=first"
RESIGNED = "https://storage.example.com/a1.png?X-Amz-Expires=300&X-Amz-Signature=second"
EXPIRED = "<Error><Code>AccessDenied</Code><Message>Request has expired</Message></Error>"
HELLO = b"hello"
BATCH_CHANGE = {"updatedAssetIds": ["a1"], "skippedAssetIds": ["a2"]}
FOLDER_DELETE = {
    "id": "f1",
    "deletedAt": "2026-10-25T00:00:00.000Z",
    "restorableUntilAt": "2026-11-24T00:00:00.000Z",
}
UPDATED = {
    "updatedAt": "2026-10-25T00:00:00.000Z",
    "updatedBy": {"id": "u1", "name": "Ana"},
    "updatedVia": "api",
    "updatedViaClient": None,
}
ATTACHMENT = {
    "id": "t1",
    "title": "Direction",
    "description": "The look; read before prompting.",
    "sizeBytes": 4,
    "version": 1,
    "parent": {"kind": "asset", "id": "a1", "name": "leo_ref_03.png"},
    **UPDATED,
}
PROJECT = {
    "id": "p1",
    "name": "Lighthouse",
    "slug": "lighthouse",
    "default": True,
    "apiSandbox": False,
    "createdAt": "2026-10-25T00:00:00.000Z",
    "attachments": None,
}
DETAIL = asset(prompt="A lighthouse", promptTruncated=False, attachments=None)
NAMING_PRESET: dict[str, Any] = {"id": "n1", "projectId": "p1", "name": "Plates", "definition": {}}
PRESET_DEFINITION: Any = {
    "delimiter": "_",
    "fields": [
        {
            "id": "plate",
            "kind": "text",
            "label": "Plate",
            "prefix": "",
            "padding": 1,
            "step": 1,
            "sequence": "number",
            "artistFormat": "initials",
            "dateFormat": "YYYY-MM-DD",
            "defaultValue": "",
        }
    ],
}
ATTACHMENT_DETAIL = {
    "title": "Direction",
    "description": "The look; read before prompting.",
    "body": "Warm light.",
    "parent": {"kind": "project", "id": "p1", "name": "Lighthouse"},
    "version": 2,
    "latestVersion": 2,
    "id": "t1",
    "sizeBytes": 11,
    **UPDATED,
}
COMMENT = {
    "id": "c1",
    "assetId": "a1",
    "parentId": None,
    "clipId": None,
    "body": "Too dark in the corner.",
    "mediaTimeUs": 3_128_125,
    "annotations": [{"id": "n1", "mediaTimeUs": 3_128_125}],
    "createdAt": "2026-12-15T00:00:00.000Z",
    "createdBy": CREATOR,
    "shotgrid": None,
    "resolvedAt": None,
}
ANNOTATION_DOWNLOAD = {
    "assetId": "a1",
    "commentId": "c1",
    "annotationId": "n1",
    "url": "https://storage.example.com/n1.png?X-Amz-Signature=secret",
    "expiresAt": "2026-12-21T11:00:00.000Z",
    "filename": "annotation.png",
    "mimeType": "image/png",
}
CLIP: dict[str, Any] = {
    "id": "k1",
    "projectId": "p1",
    "name": "SH010 Market, dawn",
    "description": None,
    "descriptionTruncated": False,
    "versionCounts": {"ready": 1, "staged": 0, "generating": 0, "failed": 0, "hidden": 0},
    "latestReadyVersionId": "v1",
    "deletedAt": None,
    "attachmentCount": 0,
    "attachments": [],
}
VERSION = {
    "id": "v1",
    "clipId": "k1",
    "clipName": "SH010 Market, dawn",
    "number": 1,
    "state": "ready",
    "hidden": False,
    "assetId": "a1",
    "assetDeleted": False,
    "type": "video",
    "durationMs": 5000,
    "sha256": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824",
    "sizeBytes": 5,
    "runId": None,
    "runStatus": None,
    "basedOnVersionId": None,
}
SKILL_FILE = {"path": "references/style.md", "sizeBytes": 12}
SKILL_DETAIL = {
    "id": "s1",
    "version": 2,
    "name": "Storyboards",
    "description": "Boards",
    "body": "Draw",
    "files": [SKILL_FILE],
}
SAVED_SKILL = {**SKILL_DETAIL, "scope": "project", "projectId": "p1", "externalKey": "boards"}
SKILL_REVIEW = {
    "id": "r1",
    "status": "pending",
    "operation": "create",
    "scope": "project",
    "projectId": "p1",
    "skillId": "s2",
    "name": "Storyboards",
    "description": "Boards",
    "body": "Draw",
    "files": [SKILL_FILE],
    "externalKey": "boards",
    "createdAt": "2026-12-18T00:00:00.000Z",
}
CREATE_SKILL: CreateSkillRequest = {
    "scope": "project",
    "projectId": "p1",
    "name": "Storyboards",
    "description": "Boards",
    "body": "Draw",
    "files": [{"path": "references/style.md", "body": "Thick lines."}],
    "externalKey": "boards",
}
CREATE_CLIP: CreateClipRequest = {"projectId": "p1", "name": "SH010 Market, dawn", "assetId": "a1"}
CREATED_CLIP = {**CLIP, "version": VERSION}
ROUTES: list[tuple[Callable[[Client], object], str, Any, dict[str, Any]]] = [
    (lambda z: z.assets.comments("a1"), "GET /assets/a1/comments", None, page(COMMENT)),
    (
        lambda z: z.assets.add_comment("a1", {"body": "Too dark.", "mediaTimeUs": 3_128_125}),
        "POST /assets/a1/comments",
        {"body": "Too dark.", "mediaTimeUs": 3_128_125},
        COMMENT,
    ),
    (
        lambda z: z.assets.update_comment("a1", "c1", {"resolved": True}),
        "PATCH /assets/a1/comments/c1",
        {"resolved": True},
        {**COMMENT, "resolvedAt": "2026-12-15T01:00:00.000Z"},
    ),
    (
        lambda z: z.assets.get_comment_annotation_download("a1", "c1", "n/1"),
        "GET /assets/a1/comments/c1/annotations/n%2F1/download",
        None,
        ANNOTATION_DOWNLOAD,
    ),
    (
        lambda z: z.clips.update("k1", {"name": "SH010 Market, dawn", "description": None}),
        "PATCH /clips/k1",
        {"name": "SH010 Market, dawn", "description": None},
        CLIP,
    ),
    (lambda z: z.clips.comments("k1"), "GET /clips/k1/comments", None, page(COMMENT)),
    (
        lambda z: z.clips.update("k1", {"status": "on_hold"}),
        "PATCH /clips/k1",
        {"status": "on_hold"},
        CLIP,
    ),
    (
        lambda z: z.clips.lookup_versions(asset_id="a1", project_id="p1", limit=10),
        "GET /clip-versions?assetId=a1&projectId=p1&limit=10",
        None,
        page(VERSION),
    ),
    (
        lambda z: z.clips.create(CREATE_CLIP),
        "POST /clips",
        CREATE_CLIP,
        CREATED_CLIP,
    ),
    (lambda z: z.projects.get("p1"), "GET /projects/p1", None, PROJECT),
    (
        lambda z: z.assets.get("a1"),
        "GET /assets/a1",
        None,
        asset(prompt="A lighthouse", promptTruncated=False, attachments=None),
    ),
    (
        lambda z: z.assets.get("a1", include_workflow=True),
        "GET /assets/a1?includeWorkflow=true",
        None,
        asset(
            prompt="A lighthouse", promptTruncated=False, attachments=None, workflow={"nodes": []}
        ),
    ),
    (
        lambda z: z.assets.declare("a1", DECLARATION),
        "POST /assets/a1/declaration",
        DECLARATION,
        asset(runId="g9", declared=declared()),
    ),
    (lambda z: z.assets.get_download("a1"), "GET /assets/a1/download", None, download_link(SIGNED)),
    (
        lambda z: z.assets.update("a1", {"favorite": True}),
        "PATCH /assets/a1",
        {"favorite": True},
        {**DETAIL, "favorite": True},
    ),
    (
        lambda z: z.assets.delete("a1"),
        "DELETE /assets/a1",
        None,
        {"id": "a1", "deletedAt": "2026-10-25T00:00:00.000Z"},
    ),
    (lambda z: z.assets.restore("a1"), "POST /assets/a1/restore", None, DETAIL),
    (lambda z: z.folders.get("f1"), "GET /folders/f1", None, FOLDER),
    (
        lambda z: z.folders.create({"projectId": "p1", "name": "Shots"}),
        "POST /folders",
        {"projectId": "p1", "name": "Shots"},
        FOLDER,
    ),
    (
        lambda z: z.folders.update("f1", {"parentId": None}),
        "PATCH /folders/f1",
        {"parentId": None},
        FOLDER,
    ),
    (
        lambda z: z.folders.add_assets("f1", {"assetIds": ["a1", "a2"]}),
        "POST /folders/f1/assets",
        {"assetIds": ["a1", "a2"]},
        BATCH_CHANGE,
    ),
    (
        lambda z: z.folders.move_assets("f1", {"assetIds": ["a1"], "fromFolderId": "f0"}),
        "POST /folders/f1/assets/move",
        {"assetIds": ["a1"], "fromFolderId": "f0"},
        BATCH_CHANGE,
    ),
    (
        lambda z: z.folders.remove_assets("f1", {"assetIds": ["a1"]}),
        "POST /folders/f1/assets/remove",
        {"assetIds": ["a1"]},
        BATCH_CHANGE,
    ),
    (
        lambda z: z.folders.delete("f1", assets="keep"),
        "DELETE /folders/f1?assets=keep",
        None,
        FOLDER_DELETE,
    ),
    (
        lambda z: z.folders.restore("f1"),
        "POST /folders/f1/restore",
        None,
        FOLDER,
    ),
    (lambda z: z.labels.get("l1"), "GET /labels/l1", None, LABEL),
    (lambda z: z.labels.create({"name": "Hero"}), "POST /labels", {"name": "Hero"}, LABEL),
    (
        lambda z: z.labels.update("l1", {"color": "#22c55e"}),
        "PATCH /labels/l1",
        {"color": "#22c55e"},
        LABEL,
    ),
    (lambda z: z.labels.archive("l1"), "POST /labels/l1/archive", None, LABEL),
    (lambda z: z.labels.restore("l1"), "POST /labels/l1/restore", None, LABEL),
    (
        lambda z: z.labels.add_assets("l1", {"assetIds": ["a1", "a2"]}),
        "POST /labels/l1/assets",
        {"assetIds": ["a1", "a2"]},
        BATCH_CHANGE,
    ),
    (
        lambda z: z.labels.remove_assets("l1", {"assetIds": ["a1"]}),
        "POST /labels/l1/assets/remove",
        {"assetIds": ["a1"]},
        BATCH_CHANGE,
    ),
    (
        lambda z: z.naming_presets.create(
            {"projectId": "p1", "name": "Plates", "definition": PRESET_DEFINITION}
        ),
        "POST /naming-presets",
        {"projectId": "p1", "name": "Plates", "definition": PRESET_DEFINITION},
        NAMING_PRESET,
    ),
    (
        lambda z: z.skills.get("s1", project_id="p1"),
        "GET /skills/s1?projectId=p1",
        None,
        SKILL_DETAIL,
    ),
    (lambda z: z.skills.create(CREATE_SKILL), "POST /skills", CREATE_SKILL, SAVED_SKILL),
    (
        lambda z: z.skills.edit(
            "s1",
            {"expectedVersion": 2, "fileChanges": [{"path": "references/old.md", "body": None}]},
        ),
        "PATCH /skills/s1",
        {"expectedVersion": 2, "fileChanges": [{"path": "references/old.md", "body": None}]},
        SAVED_SKILL,
    ),
    (
        lambda z: z.skills.get_files(
            "s1", version=2, path=["references/style.md", "notes.md"], project_id="p1"
        ),
        "GET /skills/s1/files?version=2&path=references%2Fstyle.md&path=notes.md&projectId=p1",
        None,
        {"id": "s1", "version": 2, "files": [{**SKILL_FILE, "body": "Thick lines."}]},
    ),
    (
        lambda z: z.skills.publish("s1", {"expectedVersion": 2, "scope": "organization"}),
        "POST /skills/s1/publish",
        {"expectedVersion": 2, "scope": "organization"},
        SAVED_SKILL,
    ),
    (
        lambda z: z.skills.archive("s1", {"expectedVersion": 2}),
        "POST /skills/s1/archive",
        {"expectedVersion": 2},
        {"id": "s1", "archivedAt": "2026-12-18T00:00:00.000Z"},
    ),
    (
        lambda z: z.skills.restore("s1", {"expectedVersion": 3, "version": 1}),
        "POST /skills/s1/restore",
        {"expectedVersion": 3, "version": 1},
        SAVED_SKILL,
    ),
    (lambda z: z.attachments.get("t1"), "GET /attachments/t1", None, ATTACHMENT_DETAIL),
    (
        lambda z: z.attachments.get("t1", version=1),
        "GET /attachments/t1?version=1",
        None,
        {**ATTACHMENT_DETAIL, "version": 1},
    ),
    (
        lambda z: z.attachments.create(
            {
                "projectId": "p1",
                "assetId": "a1",
                "title": "Direction",
                "description": "The look; read before prompting.",
                "body": "Warm",
            }
        ),
        "POST /attachments",
        {
            "projectId": "p1",
            "assetId": "a1",
            "title": "Direction",
            "description": "The look; read before prompting.",
            "body": "Warm",
        },
        ATTACHMENT,
    ),
    (
        lambda z: z.attachments.revise(
            "t1", {"expectedVersion": 1, "title": "Look", "body": "Cool"}
        ),
        "PATCH /attachments/t1",
        {"expectedVersion": 1, "title": "Look", "body": "Cool"},
        {**ATTACHMENT, "title": "Look", "version": 2},
    ),
    (
        lambda z: z.attachments.delete("t1", expected_version=2),
        "DELETE /attachments/t1?expectedVersion=2",
        None,
        {"id": "t1", "deletedAt": "2026-10-25T00:00:00.000Z"},
    ),
    (
        lambda z: z.attachments.restore("t1", {"version": 1, "expectedVersion": 3}),
        "POST /attachments/t1/restore",
        {"version": 1, "expectedVersion": 3},
        {**ATTACHMENT, "version": 4},
    ),
]


PATH_DOWNLOADS: list[tuple[Callable[[Client, Path], object], dict[str, Any]]] = [
    (lambda z, path: z.assets.download("a1", path), download_link(SIGNED)),
    (lambda z, path: z.runs.download_output("g1", "a1", path), download_link(SIGNED)),
    (
        lambda z, path: z.assets.download_comment_annotation("a1", "c1", "n1", path),
        ANNOTATION_DOWNLOAD,
    ),
]


class Broken(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A response body that drops the connection partway."""

    def __init__(self) -> None:
        self.closed = False

    def __iter__(self) -> Iterator[bytes]:
        yield HELLO[:2]
        raise httpx.ReadError("The connection dropped.")

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield HELLO[:2]
        raise httpx.ReadError("The connection dropped.")

    def close(self) -> None:
        self.closed = True

    async def aclose(self) -> None:
        self.closed = True


def _files(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir()}


@pytest.mark.parametrize(("call", "route", "body", "reply"), ROUTES, ids=[r[1] for r in ROUTES])
def test_sends_each_library_request_to_its_route(
    make_client: MakeClient,
    call: Callable[[Client], object],
    route: str,
    body: Any,
    reply: dict[str, Any],
) -> None:
    zerogen, calls = make_client(json_response(reply))
    run(call(zerogen))
    method, path = route.split(" ")
    assert (calls[0].method, calls[0].url) == (method, API + path)
    assert (calls[0].json() if calls[0].body else None) == body
    assert ("idempotency-key" in calls[0].headers) == (method in ("POST", "PATCH", "DELETE"))


def test_reads_what_a_batch_changed_and_skipped(make_client: MakeClient) -> None:
    zerogen, _ = make_client(json_response(BATCH_CHANGE), json_response(BATCH_CHANGE))
    for change in (
        run(zerogen.folders.add_assets("f1", {"assetIds": ["a1", "a2"]})),
        run(zerogen.labels.add_assets("l1", {"assetIds": ["a1", "a2"]})),
    ):
        assert (change.updated_asset_ids, change.skipped_asset_ids) == (["a1"], ["a2"])


@pytest.mark.usefixtures("no_backoff")
def test_retries_a_patch_with_the_same_idempotency_key(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        api_error(503, "unavailable", retryable=True),
        json_response({**DETAIL, "name": "Hero shot"}),
        json_response(LABEL),
    )
    updated = run(zerogen.assets.update("a1", {"name": "Hero shot"}))
    assert updated.name == "Hero shot"
    first, retry = (call.headers["idempotency-key"] for call in calls[:2])
    assert first == retry
    run(zerogen.labels.update("l1", {"name": "Hero"}, idempotency_key="label-1"))
    assert calls[2].headers["idempotency-key"] == "label-1"


def test_ensure_path_finds_or_creates_each_folder_in_turn(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(FOLDER), json_response({**FOLDER, "id": "f2", "parentId": "f1"}, 201)
    )
    folder = run(zerogen.folders.ensure_path("p1", "/Shots//anim/"))
    assert (folder.id, folder.parent_id) == ("f2", "f1")
    assert [call.json() for call in calls] == [
        {"projectId": "p1", "name": "Shots", "parentId": None, "reuseExisting": True},
        {"projectId": "p1", "name": "anim", "parentId": "f1", "reuseExisting": True},
    ]
    assert {call.url for call in calls} == {f"{API}/folders"}
    assert len({call.headers["idempotency-key"] for call in calls}) == 2


def test_ensure_path_takes_names_that_contain_a_slash_as_a_list(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response({**FOLDER, "id": "f2", "parentId": "f0"}))
    run(zerogen.folders.ensure_path("p1", ["2026/11/01"], parent_id="f0"))
    assert calls[0].json() == {
        "projectId": "p1",
        "name": "2026/11/01",
        "parentId": "f0",
        "reuseExisting": True,
    }


@pytest.mark.parametrize("path", ["", "/", []])
def test_ensure_path_needs_a_folder_name(make_client: MakeClient, path: str | list[str]) -> None:
    zerogen, calls = make_client()
    raises(ValueError, lambda: zerogen.folders.ensure_path("p1", path))
    assert calls == []


def test_lists_library_collections_with_their_filters(make_client: MakeClient) -> None:
    zerogen, calls = make_client(*[json_response(page()) for _ in range(14)])
    first_page(zerogen.projects.list(limit=2))
    first_page(zerogen.folders.list("p1", limit=100))
    first_page(zerogen.naming_presets.list("p1", cursor="c1"))
    first_page(zerogen.skills.list(project_id="p1"))
    first_page(zerogen.labels.list(archived=True))
    first_page(zerogen.labels.list(archived=False, limit=5))
    first_page(zerogen.assets.folders("a1", limit=10))
    first_page(zerogen.assets.sources("a1"))
    first_page(zerogen.assets.uses("a1", cursor="c2"))
    first_page(zerogen.luts.list(limit=20))
    first_page(zerogen.attachments.list("p1"))
    first_page(zerogen.attachments.list("p1", folder_id="f1", limit=10))
    first_page(zerogen.attachments.list("p1", asset_id="a1"))
    first_page(zerogen.attachments.versions("t1", cursor="c3"))
    assert [call.url for call in calls] == [
        f"{API}/projects?limit=2",
        f"{API}/folders?projectId=p1&limit=100",
        f"{API}/naming-presets?projectId=p1&cursor=c1",
        f"{API}/skills?projectId=p1",
        f"{API}/labels?archived=true",
        f"{API}/labels?archived=false&limit=5",
        f"{API}/assets/a1/folders?limit=10",
        f"{API}/assets/a1/sources",
        f"{API}/assets/a1/uses?cursor=c2",
        f"{API}/luts?limit=20",
        f"{API}/attachments?projectId=p1",
        f"{API}/attachments?projectId=p1&folderId=f1&limit=10",
        f"{API}/attachments?projectId=p1&assetId=a1",
        f"{API}/attachments/t1/versions?cursor=c3",
    ]


def test_pages_through_every_project(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(page(PROJECT, next_cursor="c2")),
        json_response(page({**PROJECT, "id": "p2", "default": False})),
    )
    assert [project.id for project in collect(zerogen.projects.list())] == ["p1", "p2"]
    assert [call.url for call in calls] == [f"{API}/projects", f"{API}/projects?cursor=c2"]


def test_rebuilds_an_assets_lineage_from_its_pages_of_sources(make_client: MakeClient) -> None:
    def source(asset_id: str, depth: int, made: str) -> dict[str, Any]:
        edge = {"assetId": made, "sourceAssetId": asset_id, "role": "reference", "kind": "image"}
        return {
            "id": asset_id,
            "depth": depth,
            "found": True,
            "deletedAt": None,
            "name": asset_id,
            "origin": "upload",
            "mimeType": "image/png",
            "runId": None,
            "prompt": None,
            "edges": [{**edge, "declared": True}],
        }

    zerogen, calls = make_client(
        json_response(page(source("a0", 1, "a1"), next_cursor="c2")),
        json_response(page(source("a00", 2, "a0"))),
    )
    sources = collect(zerogen.assets.sources("a1", limit=1))
    assert [(edge.source_asset_id, edge.asset_id) for s in sources for edge in s.edges] == [
        ("a0", "a1"),
        ("a00", "a0"),
    ]
    assert sources[0].edges[0].declared
    assert calls[1].url == f"{API}/assets/a1/sources?limit=1&cursor=c2"


def test_reads_an_assets_folders_and_the_luts_to_grade_it_with(make_client: MakeClient) -> None:
    lut = {
        "id": "lut1",
        "name": "Film",
        "size": 33,
        "inputColor": "slog3-sgamut3cine",
        "createdAt": "2026-10-25T00:00:00.000Z",
    }
    zerogen, _ = make_client(
        json_response(page({"id": "f1", "path": "Shots/SH010", "attachmentCount": 0})),
        json_response(page(lut, {**lut, "id": "lut2", "inputColor": "future-log"})),
    )
    (folder,) = first_page(zerogen.assets.folders("a1")).data
    assert (folder.id, folder.path) == ("f1", "Shots/SH010")
    film, future = first_page(zerogen.luts.list()).data
    assert (film.id, film.input_color, future.input_color) == (
        "lut1",
        "slog3-sgamut3cine",
        "future-log",
    )


def test_reads_attachment_ids_as_strings_and_a_stale_revision_as_a_conflict(
    make_client: MakeClient,
) -> None:
    listed = {
        "id": "7c1d2e3f-4a5b-4c6d-8e9f-0a1b2c3d4e5f",
        "title": "Direction",
        "description": "The look; read before prompting.",
        "parent": {"kind": "asset", "id": "a1", "name": "leo_ref_03.png"},
        "version": 2,
        "sizeBytes": 11,
        **UPDATED,
    }
    zerogen, _ = make_client(
        json_response(page(listed)),
        api_error(409, "version_conflict", param="expectedVersion", details={"currentVersion": 3}),
    )
    (attachment,) = first_page(zerogen.attachments.list("p1")).data
    assert attachment.id == listed["id"]
    assert attachment.parent.kind == "asset"
    assert attachment.size_bytes == 11
    error = raises(
        ZeroGenError,
        lambda: zerogen.attachments.revise(attachment.id, {"expectedVersion": 2, "body": "Cool"}),
    )
    assert (error.status, error.code, error.param) == (409, "version_conflict", "expectedVersion")
    assert error.details == {"currentVersion": 3}
    assert error.reason is None


def test_searches_assets_with_repeated_and_boolean_filters(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(page(asset(), next_cursor="c2")), json_response(page())
    )
    found = first_page(
        zerogen.assets.search(
            project_id="p1",
            folder_id="unfiled",
            favorite=True,
            label_id=["l1", "l2"],
            type="video",
            resolution="4k",
            sort="oldest",
        )
    )
    assert found.data[0].run_id == "g1"
    first_page(zerogen.assets.search(favorite=False, deleted=True, label_id=[]))
    assert [call.url for call in calls] == [
        f"{API}/assets?projectId=p1&folderId=unfiled&favorite=true&labelId=l1&labelId=l2"
        "&type=video&resolution=4k&sort=oldest",
        f"{API}/assets?favorite=false&deleted=true",
    ]


def test_finds_who_made_an_asset_and_where_to_open_it(make_client: MakeClient) -> None:
    url = "https://acme.zerogen.com/library/a1"
    zerogen, calls = make_client(
        json_response(
            page(
                asset("a1", createdVia="mcp", webUrl=url),
                asset("a2", createdBy=None, createdVia=None),
            )
        ),
        json_response(
            asset("a1", prompt="A lighthouse", promptTruncated=False, attachments=None, webUrl=url)
        ),
    )
    made, unknown = first_page(zerogen.assets.search(created_by=["u1", "u2"])).data
    assert calls[0].url == f"{API}/assets?createdBy=u1&createdBy=u2"
    assert made.created_by is not None
    assert (made.created_by.id, made.created_by.name) == ("u1", CREATOR["name"])
    assert (made.created_via, made.web_url) == ("mcp", url)
    assert (unknown.created_by, unknown.created_via, unknown.web_url) == (None, None, None)
    detail = run(zerogen.assets.get("a1"))
    assert detail.created_by is not None
    assert (detail.created_by.id, detail.web_url) == ("u1", url)


@pytest.mark.usefixtures("no_backoff")
def test_retries_a_folder_deletion_with_the_same_idempotency_key_and_can_undo_it(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        api_error(503, "unavailable", retryable=True),
        json_response(FOLDER_DELETE),
        json_response(FOLDER_DELETE),
        json_response({**FOLDER, "parentId": "f0"}),
    )
    deleted = run(zerogen.folders.delete("f1", assets="delete"))
    assert [call.url for call in calls] == [f"{API}/folders/f1?assets=delete"] * 2
    first, retry = (call.headers["idempotency-key"] for call in calls)
    assert first == retry
    assert len(first) == 36
    run(zerogen.folders.delete("f1", assets="keep", idempotency_key="job-1"))
    assert calls[2].headers["idempotency-key"] == "job-1"
    assert deleted.id == "f1"
    assert deleted.restorable_until_at == datetime(2026, 11, 24, tzinfo=timezone.utc)
    restored = run(zerogen.folders.restore(deleted.id))
    assert (restored.id, restored.parent_id) == ("f1", "f0")
    assert (calls[3].method, calls[3].url) == ("POST", f"{API}/folders/f1/restore")
    assert not calls[3].body


def test_reads_each_assets_preview_or_null_until_its_made(make_client: MakeClient) -> None:
    video = preview("a1", clip=True)
    still = preview("a3")
    zerogen, _ = make_client(
        json_response(
            page(
                asset("a1", type="video", mimeType="video/mp4", preview=video),
                asset("a2", type="audio", mimeType="audio/mpeg", width=None, height=None),
            )
        ),
        json_response(
            asset(
                "a3", prompt="A lighthouse", promptTruncated=False, attachments=None, preview=still
            )
        ),
    )
    clip, sound = first_page(zerogen.assets.search(project_id="p1")).data
    assert clip.preview is not None
    assert clip.preview.image96_url == video["image96Url"]
    assert clip.preview.image512_url == video["image512Url"]
    assert clip.preview.video_url == video["videoUrl"]
    assert clip.preview.expires_at == datetime(2026, 10, 25, 0, 5, tzinfo=timezone.utc)
    assert sound.preview is None
    detail = run(zerogen.assets.get("a3"))
    assert detail.preview is not None
    assert detail.preview.image512_url == still["image512Url"]
    assert detail.preview.video_url is None
    assert detail.declared is None


def test_reads_what_an_upload_declared_and_its_workflow_when_asked(
    make_client: MakeClient,
) -> None:
    detail = asset(
        origin="upload",
        runId="g9",
        prompt="A lighthouse at dawn",
        promptTruncated=False,
        attachments=None,
        declared=declared(),
        workflow=WORKFLOW,
    )
    zerogen, calls = make_client(json_response(detail))
    read = run(zerogen.assets.get("a1", include_workflow=True))
    assert read.declared is not None
    assert read.declared.tool.name == "comfyui"
    assert read.declared.tool.integration is not None
    assert read.declared.tool.integration.name == "zerogen-nodes"
    assert read.declared.external_ref is not None
    assert read.declared.external_ref.id == "prompt-1"
    assert read.declared.occurred_at == datetime(2026, 10, 25, tzinfo=timezone.utc)
    assert read.workflow == WORKFLOW
    assert calls[0].url == f"{API}/assets/a1?includeWorkflow=true"


def test_downloads_from_storage_without_the_api_key_or_any_of_the_clients_headers(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        default_headers={"X-Team": "t1"},
        http_options={"headers": {"X-Proxy-Tag": "p1"}},
    )
    download = run(zerogen.assets.download("a1", headers={"X-Trace": "r1"}))
    assert download.content == HELLO
    assert (download.asset_id, download.filename) == ("a1", "lighthouse.png")
    assert (download.mime_type, download.size_bytes) == ("image/png", 5)
    assert "content" not in repr(download)
    api, storage = calls
    assert api.url == f"{API}/assets/a1/download"
    assert api.headers["authorization"] == "Bearer zg_test_key"
    assert (api.headers["x-team"], api.headers["x-trace"]) == ("t1", "r1")
    assert (storage.method, storage.url) == ("GET", SIGNED)
    assert dict(storage.headers) == {"host": "storage.example.com"}
    assert storage.timeout["read"] == 120


def test_downloads_a_comments_annotation_from_its_own_link(
    make_client: MakeClient, tmp_path: Path
) -> None:
    replies = [
        reply
        for _ in range(3)
        for reply in (json_response(ANNOTATION_DOWNLOAD), httpx.Response(200, content=HELLO))
    ]
    zerogen, calls = make_client(*replies)
    path = tmp_path / "drawing.png"
    info = DownloadInfo("a1", "annotation.png", "image/png", 5)
    assert run(zerogen.assets.download_comment_annotation("a1", "c1", "n1")).content == HELLO
    assert run(zerogen.assets.download_comment_annotation("a1", "c1", "n1", path)) == info
    saved = run(zerogen.assets.download_comment_annotation_to("a1", "c1", "n1", tmp_path))
    assert Path(saved.path) == tmp_path / "annotation.png"
    assert path.read_bytes() == Path(saved.path).read_bytes() == HELLO
    link = f"{API}/assets/a1/comments/c1/annotations/n1/download"
    assert [call.url for call in calls] == [link, ANNOTATION_DOWNLOAD["url"]] * 3
    assert "authorization" not in calls[1].headers


def test_reads_a_comments_shotgrid_author_and_annotations(make_client: MakeClient) -> None:
    mirrored = {**COMMENT, "createdBy": None, "shotgrid": {"authorName": "Sam Lee"}}
    zerogen, _ = make_client(json_response(mirrored))
    comment = run(zerogen.assets.update_comment("a1", "c1", {"resolved": True}))
    assert comment.shotgrid is not None
    assert comment.shotgrid.author_name == "Sam Lee"
    assert comment.annotations[0].media_time_us == 3_128_125


def test_doesnt_follow_a_storage_redirect_with_the_clients_cookies(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(302, headers={"Location": "https://elsewhere.example.com/a1.png"}),
        http_options={"follow_redirects": True, "cookies": {"session": "s1"}},
    )
    error = raises(ZeroGenError, lambda: zerogen.assets.download("a1"))
    assert error.status == 302
    assert [call.url for call in calls] == [f"{API}/assets/a1/download", SIGNED]
    assert "cookie" not in calls[1].headers


def test_streams_each_download_into_a_path_or_a_file_from_a_new_link(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        json_response(download_link(RESIGNED)),
        httpx.Response(200, content=HELLO),
    )
    path = tmp_path / "lighthouse.png"
    file = io.BytesIO()
    info = DownloadInfo("a1", "lighthouse.png", "image/png", 5)
    assert run(zerogen.assets.download("a1", path)) == info
    assert run(zerogen.assets.download("a1", file)) == info
    assert path.read_bytes() == HELLO
    assert file.getvalue() == HELLO
    assert [call.url for call in calls] == [
        f"{API}/assets/a1/download",
        SIGNED,
        f"{API}/assets/a1/download",
        RESIGNED,
    ]


def test_reads_a_new_link_once_when_storage_refuses_an_expired_one(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(403, text=EXPIRED),
        json_response(download_link(RESIGNED)),
        httpx.Response(200, content=HELLO),
    )
    assert run(zerogen.assets.download("a1")).content == HELLO
    assert [call.url for call in calls][1::2] == [SIGNED, RESIGNED]


def test_reports_storage_refusing_the_new_link_too_without_the_link(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(403, text=EXPIRED),
        json_response(download_link(RESIGNED)),
        httpx.Response(403, text=EXPIRED),
    )
    error = raises(ZeroGenError, lambda: zerogen.assets.download("a1"))
    assert (error.status, error.code) == (403, "unexpected_response")
    assert "Signature" not in f"{error} {error.args}"
    assert len(calls) == 4


def test_quotes_only_the_storage_errors_code_and_message(make_client: MakeClient) -> None:
    echo = (
        "<Error><Code>SignatureDoesNotMatch</Code><Message>The signature does not match"
        "</Message><StringToSign>AWS4-HMAC-SHA256 X-Amz-Credential=AKIDEXAMPLE</StringToSign>"
        "<CanonicalRequest>GET /a1.png X-Amz-Signature=first</CanonicalRequest></Error>"
    )
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(400, text=echo),
    )
    error = raises(ZeroGenError, lambda: zerogen.assets.download("a1"))
    assert str(error) == (
        "unexpected_response: Storage answered HTTP 400: SignatureDoesNotMatch: "
        "The signature does not match"
    )
    assert error.details is None
    for secret in ("AKIDEXAMPLE", "X-Amz-Signature", "StringToSign"):
        assert secret not in f"{error} {error.args}"


@pytest.mark.usefixtures("no_backoff")
def test_quotes_nothing_from_a_storage_error_that_isnt_s3s(make_client: MakeClient) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(500, text=f"proxy failed fetching {SIGNED}"),
        max_retries=0,
    )
    error = raises(ZeroGenError, lambda: zerogen.assets.download("a1"))
    assert (str(error), error.retryable) == (
        "unexpected_response: Storage answered HTTP 500",
        True,
    )


def test_downloads_a_run_output_with_only_its_runs_link(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        json_response(download_link(RESIGNED)),
        httpx.Response(403, text=EXPIRED),
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        json_response(download_link(RESIGNED)),
        httpx.Response(200, content=HELLO),
    )
    output = run(zerogen.runs.download_output("g1", "a1"))
    assert (output.content, output.filename) == (HELLO, "lighthouse.png")
    saved = run(zerogen.runs.download_output_to("g1", "a1", tmp_path))
    assert Path(saved.path).read_bytes() == HELLO
    file = io.BytesIO()
    info = run(zerogen.runs.download_output("g1", "a1", file))
    assert (info, file.getvalue()) == (DownloadInfo("a1", "lighthouse.png", "image/png", 5), HELLO)
    link = f"{API}/runs/g1/outputs/a1/download"
    assert [call.url for call in calls] == [
        link,
        SIGNED,
        link,
        RESIGNED,
        link,
        SIGNED,
        link,
        RESIGNED,
    ]
    assert all("authorization" not in call.headers for call in calls[1::2])


@pytest.mark.usefixtures("no_backoff")
def test_reports_a_storage_connection_error_without_the_link(make_client: MakeClient) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)),
        httpx.ConnectError("Connection refused"),
        max_retries=0,
    )
    error = raises(ZeroGenConnectionError, lambda: zerogen.assets.download("a1"))
    assert "Signature" not in f"{error} {error.args}"


@pytest.mark.parametrize("existing", [None, b"original"])
@pytest.mark.parametrize(
    ("download", "link"), PATH_DOWNLOADS, ids=["asset", "output", "annotation"]
)
def test_leaves_the_path_as_it_was_when_the_download_stops(
    make_client: MakeClient,
    tmp_path: Path,
    download: Callable[[Client, Path], object],
    link: dict[str, Any],
    existing: bytes | None,
) -> None:
    zerogen, _ = make_client(json_response(link), httpx.Response(200, stream=Broken()))
    path = tmp_path / "lighthouse.png"
    if existing is not None:
        path.write_bytes(existing)
    error = raises(ZeroGenConnectionError, lambda: download(zerogen, path))
    assert str(error) == "The download stopped before it finished."
    assert _files(tmp_path) == ({} if existing is None else {"lighthouse.png": existing})


def test_leaves_the_path_as_it_was_when_an_async_download_is_cancelled(tmp_path: Path) -> None:
    path = tmp_path / "lighthouse.png"
    path.write_bytes(b"original")

    async def cancel_partway() -> None:
        reading = asyncio.Event()

        class Stalled(httpx.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield HELLO[:2]
                reading.set()
                await asyncio.Event().wait()

        fake = Fake([json_response(download_link(SIGNED)), httpx.Response(200, stream=Stalled())])
        transport = httpx.MockTransport(fake.handle)
        async with httpx.AsyncClient(transport=transport) as http_client:
            zerogen = AsyncZeroGen(api_key="zg_test_key", http_client=http_client)
            task = asyncio.ensure_future(zerogen.assets.download("a1", path))
            await reading.wait()
            assert len(_files(tmp_path)) == 2
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(cancel_partway())
    assert _files(tmp_path) == {"lighthouse.png": b"original"}


def test_leaves_the_path_as_it_was_when_it_cant_be_replaced(
    make_client: MakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object) -> NoReturn:
        raise PermissionError("The file is in use.")

    monkeypatch.setattr(os, "replace", refuse)
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    path = tmp_path / "lighthouse.png"
    path.write_bytes(b"original")
    raises(PermissionError, lambda: zerogen.assets.download("a1", path))
    assert _files(tmp_path) == {"lighthouse.png": b"original"}


def test_replaces_a_file_once_its_download_finishes(
    make_client: MakeClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    path = tmp_path / "lighthouse.png"
    path.write_bytes(b"original")
    path.chmod(0o600)
    mode = path.stat().st_mode
    monkeypatch.chdir(tmp_path)
    assert run(zerogen.assets.download("a1", "lighthouse.png")).size_bytes == 5
    assert _files(tmp_path) == {"lighthouse.png": HELLO}
    assert path.stat().st_mode == mode


def test_replaces_the_file_a_symbolic_link_points_to(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    folder = tmp_path / "renders"
    folder.mkdir()
    (folder / "v1.png").write_bytes(b"original")
    link = tmp_path / "latest.png"
    try:
        link.symlink_to(Path("renders", "v1.png"))
    except OSError:
        pytest.skip("This account can't create symbolic links.")
    run(zerogen.assets.download("a1", link))
    assert link.is_symlink()
    assert _files(folder) == {"v1.png": HELLO}


def test_follows_a_link_inside_a_linked_directory_as_the_system_does(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    renders = tmp_path / "store" / "renders"
    work = tmp_path / "work"
    renders.mkdir(parents=True)
    work.mkdir()
    (tmp_path / "store" / "image.png").write_bytes(b"original")
    (work / "image.png").write_bytes(b"other")
    try:
        (work / "renders").symlink_to(renders, target_is_directory=True)
        (renders / "latest.png").symlink_to(Path("..", "image.png"))
    except OSError:
        pytest.skip("This account can't create symbolic links.")
    run(zerogen.assets.download("a1", work / "renders" / "latest.png"))
    assert (tmp_path / "store" / "image.png").read_bytes() == HELLO
    assert (work / "image.png").read_bytes() == b"other"


@pytest.mark.skipif(os.name == "nt", reason="Windows drops a missing directory before `..`")
def test_keeps_a_file_that_a_broken_link_doesnt_reach(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    folder = tmp_path / "renders"
    folder.mkdir()
    (folder / "v1.png").write_bytes(b"original")
    link = tmp_path / "latest.png"
    link.symlink_to("renders/missing/../v1.png")
    raises(FileNotFoundError, lambda: zerogen.assets.download("a1", link))
    assert _files(folder) == {"v1.png": b"original"}


def test_writes_straight_into_a_device(make_client: MakeClient) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        json_response(download_link(RESIGNED)),
        httpx.Response(200, stream=Broken()),
    )
    assert run(zerogen.assets.download("a1", os.devnull)).size_bytes == 5
    raises(ZeroGenConnectionError, lambda: zerogen.assets.download("a1", os.devnull))
    assert not stat.S_ISREG(os.stat(os.devnull).st_mode)


def test_saves_into_a_directory_under_a_free_name_without_overwriting(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, calls = make_client(
        json_response(download_link(SIGNED)),
        httpx.Response(200, content=HELLO),
        json_response(download_link(RESIGNED)),
        httpx.Response(200, content=HELLO),
    )
    (tmp_path / "lighthouse.png").write_bytes(b"original")
    first = run(zerogen.assets.download_to("a1", tmp_path))
    second = run(zerogen.assets.download_to("a1", str(tmp_path)))
    assert first == SavedDownload(
        "a1", "lighthouse.png", "image/png", 5, str(tmp_path / "lighthouse (1).png")
    )
    assert second.path == str(tmp_path / "lighthouse (2).png")
    assert (tmp_path / "lighthouse.png").read_bytes() == b"original"
    assert Path(first.path).read_bytes() == Path(second.path).read_bytes() == HELLO
    assert [call.url for call in calls][1::2] == [SIGNED, RESIGNED]


def test_saves_an_untrusted_filename_inside_the_directory(
    make_client: MakeClient, tmp_path: Path
) -> None:
    link = {**download_link(SIGNED), "filename": "../../outside.png"}
    zerogen, _ = make_client(json_response(link), httpx.Response(200, content=HELLO))
    saved = run(zerogen.assets.download_to("a1", tmp_path))
    assert saved.filename == "../../outside.png"
    assert saved.path == str(tmp_path / "_.._outside.png")
    assert [path.name for path in tmp_path.iterdir()] == ["_.._outside.png"]


def test_removes_a_file_it_saved_into_a_directory_when_the_download_stops(
    make_client: MakeClient, tmp_path: Path
) -> None:
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, stream=Broken())
    )
    raises(ZeroGenConnectionError, lambda: zerogen.assets.download_to("a1", tmp_path))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("filename", "saved_as"),
    [
        ("lighthouse.png", "lighthouse.png"),
        ("../../etc/passwd", "_.._etc_passwd"),
        ("C:\\Windows\\win.ini", "C__Windows_win.ini"),
        ('a<b>c:d"e|f?g*h.png', "a_b_c_d_e_f_g_h.png"),
        ("tab\tand\x00null.png", "tab_and_null.png"),
        ("  .hidden.png. ", "hidden.png"),
        ("CON.png", "_CON.png"),
        ("lpt1", "_lpt1"),
        ("CON .png", "_CON .png"),
        ("com1  .tar.gz", "_com1  .tar.gz"),
        ("CONOUT$.log", "_CONOUT$.log"),
        ("console.png", "console.png"),
        ("", "a1.png"),
        ("...", "a1.png"),
        ("x" * 300 + ".png", "x" * 236 + ".png"),
        ("é" * 200 + ".png", "é" * 118 + ".png"),
        ("notes." + "y" * 40, "notes." + "y" * 40),
    ],
)
def test_makes_a_safe_name_from_the_files_untrusted_filename(filename: str, saved_as: str) -> None:
    assert downloads_module._safe_name(filename, "a1", "image/png") == saved_as


@pytest.mark.usefixtures("no_backoff")
def test_closes_a_storage_error_whose_body_stops(make_client: MakeClient) -> None:
    body = Broken()
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(500, stream=body), max_retries=0
    )
    raises(ZeroGenConnectionError, lambda: zerogen.assets.download("a1"))
    assert body.closed


def test_keeps_an_existing_file_it_may_not_write_to(
    make_client: MakeClient, tmp_path: Path
) -> None:
    path = tmp_path / "lighthouse.png"
    path.write_bytes(b"original")
    path.chmod(0o444)
    if os.access(path, os.W_OK):
        pytest.skip("This account can write to any file.")
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    raises(PermissionError, lambda: zerogen.assets.download("a1", path))
    assert _files(tmp_path) == {"lighthouse.png": b"original"}


def test_keeps_the_signature_out_of_httpxs_request_log(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="httpx")
    zerogen, _ = make_client(
        json_response(download_link(SIGNED)), httpx.Response(200, content=HELLO)
    )
    run(zerogen.assets.download("a1"))
    lines = [record.getMessage() for record in caplog.records if record.name == "httpx"]
    assert len(lines) == 2
    assert f"GET {API}/assets/a1/download " in lines[0]
    assert 'GET https://storage.example.com/a1.png "HTTP/1.1 200 OK"' in lines[1]


def test_looks_up_versions_by_id_with_each_files_sha256(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(page(VERSION)), json_response(page(VERSION)))
    found = first_page(zerogen.clips.lookup_versions(["v1", "v2"]))
    assert str(calls[0].url) == f"{API}/clip-versions?versionId=v1&versionId=v2"
    assert [(v.id, v.clip_id, v.sha256, v.size_bytes) for v in found.data] == [
        ("v1", "k1", VERSION["sha256"], 5)
    ]
    assert not found.has_next_page()
    first_page(zerogen.clips.lookup_versions("v1"))
    assert str(calls[1].url) == f"{API}/clip-versions?versionId=v1"


def test_reads_a_comment_and_where_it_was_written(make_client: MakeClient) -> None:
    zerogen, _ = make_client(json_response(page({**COMMENT, "clipId": "k1"})))
    comment = first_page(zerogen.clips.comments("k1")).data[0]
    assert (comment.asset_id, comment.clip_id, comment.media_time_us) == ("a1", "k1", 3_128_125)
    assert comment.resolved_at is None


def test_creates_a_clip_with_its_first_version(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(CREATED_CLIP, 201, {"Location": "/v1/clips/k1"}),
    )
    created = run(zerogen.clips.create(CREATE_CLIP, idempotency_key="sh010-a1"))
    assert (calls[0].method, str(calls[0].url)) == ("POST", f"{API}/clips")
    assert calls[0].json() == CREATE_CLIP
    assert calls[0].headers["idempotency-key"] == "sh010-a1"
    assert (created.id, created.project_id, created.latest_ready_version_id) == ("k1", "p1", "v1")
    version = created.version
    assert (version.id, version.clip_id, version.number, version.asset_id) == ("v1", "k1", 1, "a1")


@pytest.mark.usefixtures("no_backoff")
def test_retries_a_clip_creation_with_the_same_idempotency_key(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        api_error(503, "unavailable", retryable=True),
        json_response(CREATED_CLIP, 201, {"Idempotent-Replayed": "true"}),
    )
    created = run(zerogen.clips.create(CREATE_CLIP))
    assert (created.id, created.version.id) == ("k1", "v1")
    assert [call.json() for call in calls] == [CREATE_CLIP, CREATE_CLIP]
    first, retry = (call.headers["idempotency-key"] for call in calls)
    assert first == retry


def test_raises_when_a_clips_file_is_refused(make_client: MakeClient) -> None:
    zerogen, calls = make_client(api_error(400, "validation_failed", param="assetId"))
    error = raises(ZeroGenError, lambda: zerogen.clips.create(CREATE_CLIP))
    assert (error.status, error.code, error.param, error.retryable) == (
        400,
        "validation_failed",
        "assetId",
        False,
    )
    assert len(calls) == 1


def test_looks_up_the_versions_that_hold_assets_page_by_page(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(page(VERSION, next_cursor="c1")),
        json_response(page({**VERSION, "id": "v2", "assetId": "a2", "clipName": None})),
    )
    found = collect(zerogen.clips.lookup_versions(asset_id=["a1", "a2"], project_id="p1", limit=1))
    assert [(v.id, v.asset_id, v.clip_id, v.clip_name) for v in found] == [
        ("v1", "a1", "k1", "SH010 Market, dawn"),
        ("v2", "a2", "k1", None),
    ]
    query = "assetId=a1&assetId=a2&projectId=p1&limit=1"
    assert [call.url for call in calls] == [
        f"{API}/clip-versions?{query}",
        f"{API}/clip-versions?{query}&cursor=c1",
    ]


def test_tells_a_saved_skill_from_the_review_request_an_admin_approves(
    make_client: MakeClient,
) -> None:
    review = {**SKILL_REVIEW, "skillId": "s1"}
    zerogen, calls = make_client(
        json_response(SAVED_SKILL, 201, {"Location": "/v1/skills/s1"}),
        json_response({**SAVED_SKILL, "version": 3}),
        json_response(SKILL_REVIEW, 202),
        json_response({**SAVED_SKILL, "version": 3}),
        json_response({**review, "operation": "edit"}, 202),
        json_response({**SAVED_SKILL, "id": "s3", "version": 1}, 201),
        json_response({**review, "operation": "publish"}, 202),
        json_response({**SAVED_SKILL, "version": 4}),
        json_response({**review, "operation": "restore"}, 202),
    )
    created = run(zerogen.skills.create(CREATE_SKILL, idempotency_key="boards"))
    assert (created.status, created.review) == (201, None)
    assert created.skill is not None
    assert (created.skill.id, created.skill.external_key) == ("s1", "boards")
    assert created.skill.files[0].size_bytes == 12
    updated = run(zerogen.skills.create(CREATE_SKILL))
    assert (updated.status, updated.skill and updated.skill.version) == (200, 3)
    pending = run(zerogen.skills.create(CREATE_SKILL))
    assert (pending.status, pending.skill) == (202, None)
    assert pending.review is not None
    assert (pending.review.status, pending.review.operation) == ("pending", "create")
    assert pending.review.skill_id == "s2"
    edit: EditSkillRequest = {"expectedVersion": 2, "body": "Draw boldly"}
    restore: RestoreSkillRequest = {"expectedVersion": 3, "version": 1}
    publish: PublishSkillRequest = {"expectedVersion": 2, "scope": "organization"}
    writes = [
        run(zerogen.skills.edit("s1", edit)),
        run(zerogen.skills.edit("s1", edit)),
        run(zerogen.skills.publish("s1", publish)),
        run(zerogen.skills.publish("s1", publish)),
        run(zerogen.skills.restore("s1", restore)),
        run(zerogen.skills.restore("s1", restore)),
    ]
    assert [write.status for write in writes] == [200, 202, 201, 202, 200, 202]
    assert [w.review.operation for w in writes if w.review is not None] == [
        "edit",
        "publish",
        "restore",
    ]
    assert [w.skill.id for w in writes if w.skill is not None] == ["s1", "s3", "s1"]
    assert calls[0].headers["idempotency-key"] == "boards"
    assert all(call.headers["idempotency-key"] for call in calls)


@pytest.mark.usefixtures("no_backoff")
def test_retries_a_skill_write_with_the_same_idempotency_key(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        api_error(503, "unavailable", retryable=True),
        json_response(SAVED_SKILL, 201, {"Idempotent-Replayed": "true"}),
        api_error(503, "unavailable", retryable=True),
        json_response({"id": "s1", "archivedAt": "2026-12-18T00:00:00.000Z"}),
    )
    created = run(zerogen.skills.create(CREATE_SKILL))
    assert created.skill is not None
    archived = run(zerogen.skills.archive("s1", {"expectedVersion": 2}))
    assert archived.archived_at == datetime(2026, 12, 18, tzinfo=timezone.utc)
    keys = [call.headers["idempotency-key"] for call in calls]
    assert keys[0] == keys[1] != keys[2] == keys[3]
    assert [call.json() for call in calls[:2]] == [CREATE_SKILL, CREATE_SKILL]


def test_raises_a_skill_version_conflict_with_the_current_version(
    make_client: MakeClient,
) -> None:
    zerogen, calls = make_client(
        api_error(409, "version_conflict", details={"currentVersion": 3}),
    )
    error = raises(
        ZeroGenError,
        lambda: zerogen.skills.edit("s1", {"expectedVersion": 2, "name": "Boards"}),
    )
    assert (error.status, error.code, error.details) == (
        409,
        "version_conflict",
        {"currentVersion": 3},
    )
    assert len(calls) == 1


def test_reads_a_skills_files_at_the_version_read(make_client: MakeClient) -> None:
    zerogen, calls = make_client(
        json_response(SKILL_DETAIL),
        json_response(
            {"id": "s1", "version": 2, "files": [{**SKILL_FILE, "body": "Thick lines."}]}
        ),
    )
    skill = run(zerogen.skills.get("s1"))
    paths = [file.path for file in skill.files]
    texts = run(zerogen.skills.get_files("s1", version=skill.version, path=paths[0]))
    assert str(calls[1].url) == f"{API}/skills/s1/files?version=2&path=references%2Fstyle.md"
    assert [(f.path, f.size_bytes, f.body) for f in texts.files] == [
        ("references/style.md", 12, "Thick lines.")
    ]
