from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from conftest import MakeClient
from fakes import Client, api_error, first_page, json_response, page, raises, run

from zerogen import ZeroGenError

API = "https://api.zerogen.com/v1"
CONNECTION = {"id": "b1", "name": "studio-renders/shots", "canImport": True, "canExport": False}
FILE = {
    "kind": "file",
    "name": "SH010.mov",
    "path": "SH010/SH010.mov",
    "mimeType": "video/quicktime",
    "sizeBytes": 5_368_709_121,
    "cannotImport": "large",
    "retrievalFee": True,
    "alreadyInLibrary": False,
}
IMPORT = {
    "projectId": "p1",
    "files": [
        {"path": "a.png", "status": "imported", "assetId": "a1", "name": "a.png", "error": None},
        {"path": "b.png", "status": "not_started", "assetId": None, "name": None, "error": None},
    ],
    "folder": {"id": "f1", "filedAssetIds": ["a1"], "error": None},
}
EXPORT = {"status": "exists", "path": "out/a_a1.png", "sidecar": None, "sidecarError": None}

ROUTES: list[tuple[Callable[[Client], object], str, Any, dict[str, Any]]] = [
    (
        lambda z: first_page(z.bucket_connections.files("b1", path="SH010/", cursor="c1")),
        "GET /bucket-connections/b1/files?path=SH010%2F&cursor=c1",
        None,
        page(FILE),
    ),
    (
        lambda z: z.bucket_connections.import_files(
            "b1", {"projectId": "p1", "paths": ["a.png", "b.png"], "folderId": "f1"}
        ),
        "POST /bucket-connections/b1/import",
        {"projectId": "p1", "paths": ["a.png", "b.png"], "folderId": "f1"},
        IMPORT,
    ),
    (
        lambda z: z.bucket_connections.export_asset(
            "b1", {"assetId": "a1", "destinationPath": "out"}
        ),
        "POST /bucket-connections/b1/export",
        {"assetId": "a1", "destinationPath": "out"},
        EXPORT,
    ),
]


@pytest.mark.parametrize(("call", "route", "body", "reply"), ROUTES, ids=[r[1] for r in ROUTES])
def test_sends_each_bucket_request_to_its_route(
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
    assert ("idempotency-key" in calls[0].headers) == (method == "POST")


def test_lists_connections_and_reads_what_each_allows(make_client: MakeClient) -> None:
    zerogen, calls = make_client(json_response(page(CONNECTION)))
    (connection,) = first_page(zerogen.bucket_connections.list()).data
    assert calls[0].url == f"{API}/bucket-connections"
    assert (connection.id, connection.can_import, connection.can_export) == ("b1", True, False)


def test_reads_a_file_that_cannot_be_imported(make_client: MakeClient) -> None:
    zerogen, _ = make_client(json_response(page(FILE)))
    (entry,) = first_page(zerogen.bucket_connections.files("b1")).data
    assert (entry.kind, entry.cannot_import, entry.retrieval_fee) == ("file", "large", True)
    assert entry.size_bytes == 5_368_709_121


def test_reads_each_imported_paths_outcome(make_client: MakeClient) -> None:
    zerogen, _ = make_client(json_response(IMPORT))
    result = run(
        zerogen.bucket_connections.import_files(
            "b1", {"projectId": "p1", "paths": ["a.png", "b.png"], "folderId": "f1"}
        )
    )
    assert [(f.path, f.status) for f in result.files] == [
        ("a.png", "imported"),
        ("b.png", "not_started"),
    ]
    assert result.folder is not None
    assert result.folder.filed_asset_ids == ["a1"]


def test_raises_a_connection_that_lost_its_access_as_a_conflict(make_client: MakeClient) -> None:
    zerogen, _ = make_client(api_error(409, "conflict"))
    error = raises(ZeroGenError, lambda: first_page(zerogen.bucket_connections.files("b1")))
    assert (error.status, error.code) == (409, "conflict")
