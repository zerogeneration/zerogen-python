from __future__ import annotations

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
