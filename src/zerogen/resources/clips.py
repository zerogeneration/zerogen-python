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
    from .._client import AsyncZeroGen, ZeroGen
    from .._pagination import AsyncPaginator, Page


def _path(clip_id: str) -> str:
    return f"/clips/{quote(clip_id, safe='')}"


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
        self, version_ids: str | Sequence[str], /, **options: Unpack[RequestOptions]
    ) -> ClipVersionList:
        """Reads up to 100 versions by ID, from any of the organization's clips and projects,
        in the order asked, each with its `clip_id`. An ID that isn't one of the
        organization's versions is left out, so a missing row means the version is gone. A
        ready version's `sha256` and `size_bytes` describe the file its asset's download
        returns: compare them with a local copy before downloading it again. One page holds
        every result. Needs the `story:read` and `library:read` scopes."""
        ids = [version_ids] if isinstance(version_ids, str) else list(version_ids)
        return self._client._request(
            ClipVersionList.model_validate,
            "GET",
            "/clip-versions",
            query={"versionId": ids},
            options=options,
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

    async def lookup_versions(
        self, version_ids: str | Sequence[str], /, **options: Unpack[RequestOptions]
    ) -> ClipVersionList:
        """Reads up to 100 versions by ID, from any of the organization's clips and projects,
        in the order asked, each with its `clip_id`. An ID that isn't one of the
        organization's versions is left out, so a missing row means the version is gone. A
        ready version's `sha256` and `size_bytes` describe the file its asset's download
        returns: compare them with a local copy before downloading it again. One page holds
        every result. Needs the `story:read` and `library:read` scopes."""
        ids = [version_ids] if isinstance(version_ids, str) else list(version_ids)
        return await self._client._request(
            ClipVersionList.model_validate,
            "GET",
            "/clip-versions",
            query={"versionId": ids},
            options=options,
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
