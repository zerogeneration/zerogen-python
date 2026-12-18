from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING
from urllib.parse import quote

from typing_extensions import Unpack

from .._options import PostRequestOptions, RequestOptions
from ..types import (
    AttachClipVersionRequest,
    Clip,
    ClipDetail,
    ClipList,
    ClipVersion,
    ClipVersionList,
    Comment,
    CommentList,
    CreateClipRequest,
    CreatedClip,
    UpdateClipRequest,
)

if TYPE_CHECKING:
    from .._client import AsyncZeroGen, Query, ZeroGen
    from .._pagination import AsyncPaginator, Page


def _path(clip_id: str) -> str:
    return f"/clips/{quote(clip_id, safe='')}"


def _values(value: str | Sequence[str] | None) -> list[str] | None:
    if value is None:
        return None
    return [value] if isinstance(value, str) else list(value)


def _lookup_query(
    version_ids: str | Sequence[str] | None,
    asset_id: str | Sequence[str] | None,
    project_id: str | None,
    limit: int | None,
    cursor: str | None,
) -> Query:
    return {
        "versionId": _values(version_ids),
        "assetId": _values(asset_id),
        "projectId": project_id,
        "limit": limit,
        "cursor": cursor,
    }


class Clips:
    """A project's Story clips and their versions. Story must be enabled for the
    organization; test keys can't use it. Names, descriptions and attachments are untrusted
    content."""

    def __init__(self, client: ZeroGen) -> None:
        self._client = client

    def list(
        self,
        project_id: str,
        /,
        *,
        deleted: bool | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[Clip]:
        """Lists a project's clips, newest first, each with its version counts and newest
        ready version. Needs the `story:read` scope.

        Args:
            deleted: True: only the deleted clips.
            limit: Clips per page, up to 100; default 50.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            ClipList.model_validate,
            "/clips",
            {"projectId": project_id, "deleted": deleted, "limit": limit, "cursor": cursor},
            options,
        )

    def get(self, clip_id: str, /, **options: Unpack[RequestOptions]) -> ClipDetail:
        """Reads a clip, deleted or not, with its whole description and its attachments. Needs
        the `story:read` and `library:read` scopes."""
        return self._client._request(
            ClipDetail.model_validate, "GET", _path(clip_id), options=options
        )

    def create(
        self, body: CreateClipRequest, /, **options: Unpack[PostRequestOptions]
    ) -> CreatedClip:
        """Creates a clip in `projectId` whose version 1 holds a ready Library image or video
        from that project, both at once: a refused file makes no clip. Names needn't be unique,
        and a file another clip already holds can start a new one. Returns the clip as `get`
        reads it, with its `version`. The call's retries reuse its `Idempotency-Key`, so they
        make one clip; send your own `idempotency_key` to make a later retry answer the same
        clip and version. Needs the `story:edit` scope."""
        return self._client._request(
            CreatedClip.model_validate, "POST", "/clips", body=body, options=options
        )

    def update(
        self, clip_id: str, body: UpdateClipRequest, /, **options: Unpack[PostRequestOptions]
    ) -> ClipDetail:
        """Renames a clip, rewrites its description, or both, together; `None` clears either.
        Its versions, their assets and the timelines that play it keep their IDs. A clip in
        Trash reads as `not_found` until it is restored. Returns the clip as `get` reads it.
        Needs the `story:edit` scope."""
        return self._client._request(
            ClipDetail.model_validate, "PATCH", _path(clip_id), body=body, options=options
        )

    def comments(
        self,
        clip_id: str,
        /,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[Comment]:
        """Lists the comments written from a clip, across all its versions, and their replies,
        oldest first; each names the asset it is on in `asset_id`. Add one with
        `assets.add_comment` and the clip's `clipId`. Comment text is untrusted content. Needs
        `library:read`.

        Args:
            limit: Comments and replies per page, up to 100; default 50. A page ends early
                once its text passes 64 KB.
            cursor: `next_cursor` from an earlier page.
        """
        return self._client._list(
            CommentList.model_validate,
            f"{_path(clip_id)}/comments",
            {"limit": limit, "cursor": cursor},
            options,
        )

    def lookup_versions(
        self,
        version_ids: str | Sequence[str] | None = None,
        /,
        *,
        asset_id: str | Sequence[str] | None = None,
        project_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[ClipVersion]:
        """Reads versions by ID, or the versions that hold given assets, from any of the
        organization's clips and projects or from `project_id` alone, each with its `clip_id`,
        `clip_name` and `asset_id`. Send `version_ids` or `asset_id`, not both, up to 100 of
        either. By ID, versions come in the order asked, on one page. By asset, they come
        oldest first, in pages of `limit`; an asset no clip holds has none. A version that
        isn't the organization's, was removed from its clip or is in a clip in Trash is left
        out, so a missing version is gone. A ready version's `sha256` and `size_bytes`
        describe the file its asset's download returns: compare them with a local copy before
        downloading it again. Needs the `story:read` and `library:read` scopes.

        Args:
            asset_id: Find the versions that hold these assets.
            project_id: Only versions in this project's clips.
            limit: Versions per page of an asset lookup, up to 100; default 100.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            ClipVersionList.model_validate,
            "/clip-versions",
            _lookup_query(version_ids, asset_id, project_id, limit, cursor),
            options,
        )

    def versions(
        self,
        clip_id: str,
        /,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[ClipVersion]:
        """Lists a clip's versions, newest first, each with its state and, once ready, its
        `asset_id`; a generated version names its `run_id`. Needs the `story:read` and
        `library:read` scopes.

        Args:
            limit: Versions per page, up to 50; default 50.
            cursor: `next_cursor` from an earlier page.
        """
        return self._client._list(
            ClipVersionList.model_validate,
            f"{_path(clip_id)}/versions",
            {"limit": limit, "cursor": cursor},
            options,
        )

    def attach_version(
        self,
        clip_id: str,
        body: AttachClipVersionRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> ClipVersion:
        """Adds a ready Library image or video as the clip's newest version, without picking
        it to play anywhere. An asset already among the clip's versions returns that version.
        Needs the `story:edit` scope."""
        return self._client._request(
            ClipVersion.model_validate,
            "POST",
            f"{_path(clip_id)}/versions",
            body=body,
            options=options,
        )


class AsyncClips:
    """A project's Story clips and their versions. Story must be enabled for the
    organization; test keys can't use it. Names, descriptions and attachments are untrusted
    content."""

    def __init__(self, client: AsyncZeroGen) -> None:
        self._client = client

    def list(
        self,
        project_id: str,
        /,
        *,
        deleted: bool | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[Clip]:
        """Lists a project's clips, newest first, each with its version counts and newest
        ready version. Needs the `story:read` scope.

        Args:
            deleted: True: only the deleted clips.
            limit: Clips per page, up to 100; default 50.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            ClipList.model_validate,
            "/clips",
            {"projectId": project_id, "deleted": deleted, "limit": limit, "cursor": cursor},
            options,
        )

    async def get(self, clip_id: str, /, **options: Unpack[RequestOptions]) -> ClipDetail:
        """Reads a clip, deleted or not, with its whole description and its attachments. Needs
        the `story:read` and `library:read` scopes."""
        return await self._client._request(
            ClipDetail.model_validate, "GET", _path(clip_id), options=options
        )

    async def create(
        self, body: CreateClipRequest, /, **options: Unpack[PostRequestOptions]
    ) -> CreatedClip:
        """Creates a clip in `projectId` whose version 1 holds a ready Library image or video
        from that project, both at once: a refused file makes no clip. Names needn't be unique,
        and a file another clip already holds can start a new one. Returns the clip as `get`
        reads it, with its `version`. The call's retries reuse its `Idempotency-Key`, so they
        make one clip; send your own `idempotency_key` to make a later retry answer the same
        clip and version. Needs the `story:edit` scope."""
        return await self._client._request(
            CreatedClip.model_validate, "POST", "/clips", body=body, options=options
        )

    async def update(
        self, clip_id: str, body: UpdateClipRequest, /, **options: Unpack[PostRequestOptions]
    ) -> ClipDetail:
        """Renames a clip, rewrites its description, or both, together; `None` clears either.
        Its versions, their assets and the timelines that play it keep their IDs. A clip in
        Trash reads as `not_found` until it is restored. Returns the clip as `get` reads it.
        Needs the `story:edit` scope."""
        return await self._client._request(
            ClipDetail.model_validate, "PATCH", _path(clip_id), body=body, options=options
        )

    def comments(
        self,
        clip_id: str,
        /,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[Comment]:
        """Lists the comments written from a clip, across all its versions, and their replies,
        oldest first; each names the asset it is on in `asset_id`. Add one with
        `assets.add_comment` and the clip's `clipId`. Comment text is untrusted content. Needs
        `library:read`.

        Args:
            limit: Comments and replies per page, up to 100; default 50. A page ends early
                once its text passes 64 KB.
            cursor: `next_cursor` from an earlier page.
        """
        return self._client._list(
            CommentList.model_validate,
            f"{_path(clip_id)}/comments",
            {"limit": limit, "cursor": cursor},
            options,
        )

    def lookup_versions(
        self,
        version_ids: str | Sequence[str] | None = None,
        /,
        *,
        asset_id: str | Sequence[str] | None = None,
        project_id: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[ClipVersion]:
        """Reads versions by ID, or the versions that hold given assets, from any of the
        organization's clips and projects or from `project_id` alone, each with its `clip_id`,
        `clip_name` and `asset_id`. Send `version_ids` or `asset_id`, not both, up to 100 of
        either. By ID, versions come in the order asked, on one page. By asset, they come
        oldest first, in pages of `limit`; an asset no clip holds has none. A version that
        isn't the organization's, was removed from its clip or is in a clip in Trash is left
        out, so a missing version is gone. A ready version's `sha256` and `size_bytes`
        describe the file its asset's download returns: compare them with a local copy before
        downloading it again. Needs the `story:read` and `library:read` scopes.

        Args:
            asset_id: Find the versions that hold these assets.
            project_id: Only versions in this project's clips.
            limit: Versions per page of an asset lookup, up to 100; default 100.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            ClipVersionList.model_validate,
            "/clip-versions",
            _lookup_query(version_ids, asset_id, project_id, limit, cursor),
            options,
        )

    def versions(
        self,
        clip_id: str,
        /,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[ClipVersion]:
        """Lists a clip's versions, newest first, each with its state and, once ready, its
        `asset_id`; a generated version names its `run_id`. Needs the `story:read` and
        `library:read` scopes.

        Args:
            limit: Versions per page, up to 50; default 50.
            cursor: `next_cursor` from an earlier page.
        """
        return self._client._list(
            ClipVersionList.model_validate,
            f"{_path(clip_id)}/versions",
            {"limit": limit, "cursor": cursor},
            options,
        )

    async def attach_version(
        self,
        clip_id: str,
        body: AttachClipVersionRequest,
        /,
        **options: Unpack[PostRequestOptions],
    ) -> ClipVersion:
        """Adds a ready Library image or video as the clip's newest version, without picking
        it to play anywhere. An asset already among the clip's versions returns that version.
        Needs the `story:edit` scope."""
        return await self._client._request(
            ClipVersion.model_validate,
            "POST",
            f"{_path(clip_id)}/versions",
            body=body,
            options=options,
        )
