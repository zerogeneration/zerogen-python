from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import quote

from typing_extensions import Unpack

from .._options import PostRequestOptions, RequestOptions
from ..types import (
    BucketConnection,
    BucketConnectionList,
    BucketEntry,
    BucketEntryList,
    BucketExport,
    BucketImport,
    ExportToBucketRequest,
    ImportFromBucketRequest,
)

if TYPE_CHECKING:
    from .._client import AsyncZeroGen, ZeroGen
    from .._pagination import AsyncPaginator, Page


def _path(bucket_connection_id: str) -> str:
    return f"/bucket-connections/{quote(bucket_connection_id, safe='')}"


class BucketConnections:
    """Google Cloud Storage, Amazon S3 and Cloudflare R2 buckets your organization's admins
    connected in ZeroGen: browse them, import files into the Library, and export assets to
    them. Browsing and importing need the `external:import` scope, and exporting needs
    `external:export`. Bucket connections must be enabled for the organization, and test keys
    can't use them. Admins connect buckets in ZeroGen's settings; the API can't."""

    def __init__(self, client: ZeroGen) -> None:
        self._client = client

    def list(self, **options: Unpack[RequestOptions]) -> Page[BucketConnection]:
        """Lists the organization's bucket connections, and whether ZeroGen can import from and
        export to each. One page holds them all."""
        return self._client._list(
            BucketConnectionList.model_validate, "/bucket-connections", {}, options
        )

    def files(
        self,
        bucket_connection_id: str,
        /,
        *,
        path: str | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[BucketEntry]:
        """Lists one folder of a connection, a page at a time: its subfolders, then the image,
        video and audio files the Library can take. A file's `cannot_import` says why it can't
        be imported, `retrieval_fee` that reading it costs the bucket's owner a fee, and
        `already_in_library` that the Library holds its bytes already. Browsing changes
        nothing. A connection that has lost its access, or can only export, raises a
        `ZeroGenError` with status 409.

        Args:
            path: The folder to list, an entry's `path` from an earlier listing; leave it out
                for the connection's top folder.
            cursor: `next_cursor` from an earlier page, with the same path.
        """
        return self._client._list(
            BucketEntryList.model_validate,
            f"{_path(bucket_connection_id)}/files",
            {"path": path, "cursor": cursor},
            options,
        )

    def import_files(
        self,
        bucket_connection_id: str,
        body: ImportFromBucketRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> BucketImport:
        """Copies up to 10 files from a connection into `projectId`'s Library, and with
        `folderId` adds them to that folder; the bucket is unchanged. Each path gets its own
        `status`: `imported`, `exists` when the project already holds those bytes (with that
        asset's ID), `failed`, or `not_started` when the request ran out of time first, so send
        those paths again. Importing charges nothing; reading the bucket may cost its owner a
        fee."""
        return self._client._request(
            BucketImport.model_validate,
            "POST",
            f"{_path(bucket_connection_id)}/import",
            body=body,
            options=options,
        )

    def export_asset(
        self,
        bucket_connection_id: str,
        body: ExportToBucketRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> BucketExport:
        """Writes one asset into a folder of a connection, as a file with the asset's download
        name. It never overwrites or deletes: if a file is already at that path, `status` is
        `exists` and the file is left as it is. When the asset's project writes metadata
        sidecars, a generation also gets a JSON file beside it, reported in `sidecar`.
        Exporting charges nothing."""
        return self._client._request(
            BucketExport.model_validate,
            "POST",
            f"{_path(bucket_connection_id)}/export",
            body=body,
            options=options,
        )


class AsyncBucketConnections:
    """Google Cloud Storage, Amazon S3 and Cloudflare R2 buckets your organization's admins
    connected in ZeroGen: browse them, import files into the Library, and export assets to
    them. Browsing and importing need the `external:import` scope, and exporting needs
    `external:export`. Bucket connections must be enabled for the organization, and test keys
    can't use them. Admins connect buckets in ZeroGen's settings; the API can't."""

    def __init__(self, client: AsyncZeroGen) -> None:
        self._client = client

    def list(self, **options: Unpack[RequestOptions]) -> AsyncPaginator[BucketConnection]:
        """Lists the organization's bucket connections, and whether ZeroGen can import from and
        export to each. One page holds them all."""
        return self._client._list(
            BucketConnectionList.model_validate, "/bucket-connections", {}, options
        )

    def files(
        self,
        bucket_connection_id: str,
        /,
        *,
        path: str | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[BucketEntry]:
        """Lists one folder of a connection, a page at a time: its subfolders, then the image,
        video and audio files the Library can take. A file's `cannot_import` says why it can't
        be imported, `retrieval_fee` that reading it costs the bucket's owner a fee, and
        `already_in_library` that the Library holds its bytes already. Browsing changes
        nothing. A connection that has lost its access, or can only export, raises a
        `ZeroGenError` with status 409.

        Args:
            path: The folder to list, an entry's `path` from an earlier listing; leave it out
                for the connection's top folder.
            cursor: `next_cursor` from an earlier page, with the same path.
        """
        return self._client._list(
            BucketEntryList.model_validate,
            f"{_path(bucket_connection_id)}/files",
            {"path": path, "cursor": cursor},
            options,
        )

    async def import_files(
        self,
        bucket_connection_id: str,
        body: ImportFromBucketRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> BucketImport:
        """Copies up to 10 files from a connection into `projectId`'s Library, and with
        `folderId` adds them to that folder; the bucket is unchanged. Each path gets its own
        `status`: `imported`, `exists` when the project already holds those bytes (with that
        asset's ID), `failed`, or `not_started` when the request ran out of time first, so send
        those paths again. Importing charges nothing; reading the bucket may cost its owner a
        fee."""
        return await self._client._request(
            BucketImport.model_validate,
            "POST",
            f"{_path(bucket_connection_id)}/import",
            body=body,
            options=options,
        )

    async def export_asset(
        self,
        bucket_connection_id: str,
        body: ExportToBucketRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> BucketExport:
        """Writes one asset into a folder of a connection, as a file with the asset's download
        name. It never overwrites or deletes: if a file is already at that path, `status` is
        `exists` and the file is left as it is. When the asset's project writes metadata
        sidecars, a generation also gets a JSON file beside it, reported in `sidecar`.
        Exporting charges nothing."""
        return await self._client._request(
            BucketExport.model_validate,
            "POST",
            f"{_path(bucket_connection_id)}/export",
            body=body,
            options=options,
        )
