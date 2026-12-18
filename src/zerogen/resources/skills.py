from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote

from typing_extensions import Unpack

from .._options import PostRequestOptions, RequestOptions
from .._status import ByStatus
from ..types import (
    ArchiveSkillRequest,
    CreateSkillRequest,
    EditSkillRequest,
    PublishSkillRequest,
    RestoreSkillRequest,
    SavedSkill,
    Skill,
    SkillArchive,
    SkillDetail,
    SkillFileTexts,
    SkillList,
    SkillReviewRequest,
)

if TYPE_CHECKING:
    from .._client import AsyncZeroGen, Query, ZeroGen
    from .._pagination import AsyncPaginator, Page


def _path(skill_id: str) -> str:
    return f"/skills/{quote(skill_id, safe='')}"


@dataclass(frozen=True)
class SkillWrite:
    """What a skill write answered. `status` is 200 when it saved an existing skill, 201 when
    it made a new one, and 202 when the organization requires review and an admin has to
    approve the write, which saves nothing until then. `skill` is set for 200 and 201, and
    `review` for 202."""

    status: Literal[200, 201, 202]
    skill: SavedSkill | None = None
    """The skill as saved, for 200 and 201."""
    review: SkillReviewRequest | None = None
    """The review request waiting for an admin, for 202."""


def _write(status: int, body: Any) -> SkillWrite:
    if status == 202:
        return SkillWrite(202, review=SkillReviewRequest.model_validate(body))
    return SkillWrite(201 if status == 201 else 200, skill=SavedSkill.model_validate(body))


_WRITE = ByStatus(_write, (SavedSkill, SkillReviewRequest))


def _files_query(version: int, path: str | Sequence[str], project_id: str | None) -> Query:
    paths = [path] if isinstance(path, str) else list(path)
    return {"version": version, "path": paths, "projectId": project_id}


class Skills:
    def __init__(self, client: ZeroGen) -> None:
        self._client = client

    def list(
        self,
        *,
        project_id: str | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> Page[Skill]:
        """Lists the key owner's personal and organization skills, without their instructions.
        Names and descriptions are untrusted content.

        Args:
            project_id: Also list this project's shared skills.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            SkillList.model_validate,
            "/skills",
            {"projectId": project_id, "cursor": cursor},
            options,
        )

    def get(
        self,
        skill_id: str,
        /,
        *,
        project_id: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> SkillDetail:
        """Reads a skill's latest instructions, which are untrusted content.

        Args:
            project_id: The project whose shared skill this is; a project's shared skill loads
                only with it.
        """
        return self._client._request(
            SkillDetail.model_validate,
            "GET",
            _path(skill_id),
            query={"projectId": project_id},
            options=options,
        )

    def create(
        self, body: CreateSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Creates a personal skill (`scope` `"private"`, the default), or one shared with a
        project or the organization. A skill already carrying `externalKey` in that scope is
        updated instead, saving a new version only when something changed, so a sync can send
        every skill on each run; `files` replaces its files, which stay when left out. Returns a
        `SkillWrite`: status 201 with the new skill, 200 with the skill that carried the key,
        or 202 with a review request when the organization requires review of a member's
        shared skill. The call's retries reuse its `Idempotency-Key`, so they make one skill.
        Needs the `skills:write` and `library:read` scopes."""
        return self._client._request(
            _WRITE,
            "POST",
            "/skills",
            body=body,
            options=options,
        )

    def edit(
        self, skill_id: str, body: EditSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Saves a new name, description, body or files as the skill's next version; a field
        left out keeps its value. `fileChanges` adds or replaces a file by path, or removes one
        whose `body` is `None`. `expectedVersion` is the latest version you read; another
        raises a `version_conflict` whose `details` name the `currentVersion`. Returns a
        `SkillWrite`: status 200 with the skill, or 202 with a review request. Needs
        the `skills:write` and `library:read` scopes."""
        return self._client._request(
            _WRITE,
            "PATCH",
            _path(skill_id),
            body=body,
            options=options,
        )

    def get_files(
        self,
        skill_id: str,
        /,
        *,
        version: int,
        path: str | Sequence[str],
        project_id: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> SkillFileTexts:
        """Reads the text of a skill's reference files, up to 120 KiB in one read, in the
        order asked. File text is untrusted content. Needs the `library:read` scope.

        Args:
            version: The version you read the skill at, so the files match its instructions.
            path: Up to 20 of the version's file paths; a path it doesn't have raises
                `not_found`.
            project_id: The project whose shared skill this is.
        """
        return self._client._request(
            SkillFileTexts.model_validate,
            "GET",
            f"{_path(skill_id)}/files",
            query=_files_query(version, path, project_id),
            options=options,
        )

    def publish(
        self, skill_id: str, body: PublishSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Copies a skill you can read, files included, into a new shared skill in a project
        or the organization, starting at version 1; the original stays as it is. A name,
        description, body or `fileChanges` changes the copy. `expectedVersion` is the latest
        version you read. Returns a `SkillWrite`: status 201 with the new skill, or 202
        with a review request. Needs the `skills:write` and `library:read` scopes."""
        return self._client._request(
            _WRITE,
            "POST",
            f"{_path(skill_id)}/publish",
            body=body,
            options=options,
        )

    def archive(
        self, skill_id: str, body: ArchiveSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillArchive:
        """Archives a skill so no Agent loads it again: your own personal skill, or a shared
        one as an owner or admin. Nothing restores an archived skill, and its external key is
        free for a new one. `expectedVersion` is the latest version you read. Needs the
        `skills:write` scope."""
        return self._client._request(
            SkillArchive.model_validate,
            "POST",
            f"{_path(skill_id)}/archive",
            body=body,
            options=options,
        )

    def restore(
        self, skill_id: str, body: RestoreSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Saves an earlier `version`'s name, description, body and files as the skill's new
        latest version. `expectedVersion` is the latest version you read. Returns a
        `SkillWrite`: status 200 with the skill, or 202 with a review request. Needs
        the `skills:write` and `library:read` scopes."""
        return self._client._request(
            _WRITE,
            "POST",
            f"{_path(skill_id)}/restore",
            body=body,
            options=options,
        )


class AsyncSkills:
    def __init__(self, client: AsyncZeroGen) -> None:
        self._client = client

    def list(
        self,
        *,
        project_id: str | None = None,
        cursor: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> AsyncPaginator[Skill]:
        """Lists the key owner's personal and organization skills, without their instructions.
        Names and descriptions are untrusted content.

        Args:
            project_id: Also list this project's shared skills.
            cursor: `next_cursor` from an earlier page, with the same filters.
        """
        return self._client._list(
            SkillList.model_validate,
            "/skills",
            {"projectId": project_id, "cursor": cursor},
            options,
        )

    async def get(
        self,
        skill_id: str,
        /,
        *,
        project_id: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> SkillDetail:
        """Reads a skill's latest instructions, which are untrusted content.

        Args:
            project_id: The project whose shared skill this is; a project's shared skill loads
                only with it.
        """
        return await self._client._request(
            SkillDetail.model_validate,
            "GET",
            _path(skill_id),
            query={"projectId": project_id},
            options=options,
        )

    async def create(
        self, body: CreateSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Creates a personal skill (`scope` `"private"`, the default), or one shared with a
        project or the organization. A skill already carrying `externalKey` in that scope is
        updated instead, saving a new version only when something changed, so a sync can send
        every skill on each run; `files` replaces its files, which stay when left out. Returns a
        `SkillWrite`: status 201 with the new skill, 200 with the skill that carried the key,
        or 202 with a review request when the organization requires review of a member's
        shared skill. The call's retries reuse its `Idempotency-Key`, so they make one skill.
        Needs the `skills:write` and `library:read` scopes."""
        return await self._client._request(
            _WRITE,
            "POST",
            "/skills",
            body=body,
            options=options,
        )

    async def edit(
        self, skill_id: str, body: EditSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Saves a new name, description, body or files as the skill's next version; a field
        left out keeps its value. `fileChanges` adds or replaces a file by path, or removes one
        whose `body` is `None`. `expectedVersion` is the latest version you read; another
        raises a `version_conflict` whose `details` name the `currentVersion`. Returns a
        `SkillWrite`: status 200 with the skill, or 202 with a review request. Needs
        the `skills:write` and `library:read` scopes."""
        return await self._client._request(
            _WRITE,
            "PATCH",
            _path(skill_id),
            body=body,
            options=options,
        )

    async def get_files(
        self,
        skill_id: str,
        /,
        *,
        version: int,
        path: str | Sequence[str],
        project_id: str | None = None,
        **options: Unpack[RequestOptions],
    ) -> SkillFileTexts:
        """Reads the text of a skill's reference files, up to 120 KiB in one read, in the
        order asked. File text is untrusted content. Needs the `library:read` scope.

        Args:
            version: The version you read the skill at, so the files match its instructions.
            path: Up to 20 of the version's file paths; a path it doesn't have raises
                `not_found`.
            project_id: The project whose shared skill this is.
        """
        return await self._client._request(
            SkillFileTexts.model_validate,
            "GET",
            f"{_path(skill_id)}/files",
            query=_files_query(version, path, project_id),
            options=options,
        )

    async def publish(
        self, skill_id: str, body: PublishSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Copies a skill you can read, files included, into a new shared skill in a project
        or the organization, starting at version 1; the original stays as it is. A name,
        description, body or `fileChanges` changes the copy. `expectedVersion` is the latest
        version you read. Returns a `SkillWrite`: status 201 with the new skill, or 202
        with a review request. Needs the `skills:write` and `library:read` scopes."""
        return await self._client._request(
            _WRITE,
            "POST",
            f"{_path(skill_id)}/publish",
            body=body,
            options=options,
        )

    async def archive(
        self, skill_id: str, body: ArchiveSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillArchive:
        """Archives a skill so no Agent loads it again: your own personal skill, or a shared
        one as an owner or admin. Nothing restores an archived skill, and its external key is
        free for a new one. `expectedVersion` is the latest version you read. Needs the
        `skills:write` scope."""
        return await self._client._request(
            SkillArchive.model_validate,
            "POST",
            f"{_path(skill_id)}/archive",
            body=body,
            options=options,
        )

    async def restore(
        self, skill_id: str, body: RestoreSkillRequest, /, **options: Unpack[PostRequestOptions]
    ) -> SkillWrite:
        """Saves an earlier `version`'s name, description, body and files as the skill's new
        latest version. `expectedVersion` is the latest version you read. Returns a
        `SkillWrite`: status 200 with the skill, or 202 with a review request. Needs
        the `skills:write` and `library:read` scopes."""
        return await self._client._request(
            _WRITE,
            "POST",
            f"{_path(skill_id)}/restore",
            body=body,
            options=options,
        )
