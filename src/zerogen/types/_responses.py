# Generated from openapi.json by scripts/generate.py. Don't edit it by hand.

from __future__ import annotations

from typing import Any, Dict, Literal
from datetime import datetime
from pydantic import ConfigDict, Field
from zerogen._models import BaseModel


class MeApiKey(BaseModel):
    id: str
    name: str
    mode: Literal["live", "test"] | str
    """
    test keys run on placeholder providers, charge nothing and stay in the sandbox
    """
    scopes: list[str]
    """
    What this key can do now: its scopes that its owner's role still allows
    """
    created_at: datetime = Field(..., alias="createdAt")
    expires_at: datetime | None = Field(..., alias="expiresAt")
    """
    When the key stops working; null for never
    """


class MeApp(BaseModel):
    client_id: str = Field(..., alias="clientId")
    """
    The app's OAuth client ID
    """
    name: str
    mode: Literal["live", "test"] | str
    """
    A test app runs as a test key does, in its person's sandbox
    """
    scopes: list[str]
    """
    What this app can do here now: the scopes its person consented to, that the app is registered for and the person's role allows
    """


class MeOrganization(BaseModel):
    id: str
    name: str


class MeSandbox(BaseModel):
    project_id: str = Field(..., alias="projectId")


class BalanceLimitsOrganizationMonthly(BaseModel):
    limit_micro_usd: int | None = Field(..., alias="limitMicroUsd")
    spent_micro_usd: int = Field(..., alias="spentMicroUsd")
    """
    This UTC month's spend, as admission counts it
    """
    enforced: bool


class BalanceLimitsProjectMonthly(BaseModel):
    limit_micro_usd: int | None = Field(..., alias="limitMicroUsd")
    spent_micro_usd: int = Field(..., alias="spentMicroUsd")


class BalanceLimits(BaseModel):
    organization_monthly: BalanceLimitsOrganizationMonthly | None = Field(
        ..., alias="organizationMonthly"
    )
    project_monthly: BalanceLimitsProjectMonthly | None = Field(..., alias="projectMonthly")
    """
    With projectId, that project's monthly budget
    """


class Balance(BaseModel):
    currency: Literal["USD"] | str
    balance_micro_usd: int = Field(..., alias="balanceMicroUsd")
    held_micro_usd: int | None = Field(..., alias="heldMicroUsd")
    """
    Reserved for runs that have not settled; a hold is not a charge
    """
    available_micro_usd: int = Field(..., alias="availableMicroUsd")
    """
    What a new run's quote must fit within; it can be negative
    """
    unlimited: bool
    """
    The funds check is bypassed; usage is still charged
    """
    limits: BalanceLimits


class Model(BaseModel):
    id: str
    name: str
    capability: Literal["image", "video", "speech", "music", "soundEffect"] | str
    operation: (
        Literal[
            "generate",
            "edit",
            "inpaint",
            "remix",
            "text-to-vector",
            "image-to-matte",
            "image-to-layers",
            "upscale-image",
            "text-to-video",
            "image-to-video",
            "first-last-frame-to-video",
            "keyframes-to-video",
            "reference-to-video",
            "audio-to-video",
            "video-to-video",
            "video-to-matte",
            "extend-video",
            "upscale-video",
            "motion-control",
            "lip-sync",
            "clean-plate",
            "render-to-real",
            "hdr",
            "outpaint",
            "video-compositing",
            "reference-video-to-video",
            "text-to-speech",
            "text-to-music",
            "text-to-sound-effect",
        ]
        | str
    )
    status: Literal["active", "deprecated"] | str
    sunset_at: datetime | None = Field(..., alias="sunsetAt")
    """
    A deprecated model refuses new requests from this time
    """


class ModelList(BaseModel):
    data: list[Model]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of models; null on the last page
    """


class ModelDetail(BaseModel):
    id: str
    name: str
    capability: Literal["image", "video", "speech", "music", "soundEffect"] | str
    operation: (
        Literal[
            "generate",
            "edit",
            "inpaint",
            "remix",
            "text-to-vector",
            "image-to-matte",
            "image-to-layers",
            "upscale-image",
            "text-to-video",
            "image-to-video",
            "first-last-frame-to-video",
            "keyframes-to-video",
            "reference-to-video",
            "audio-to-video",
            "video-to-video",
            "video-to-matte",
            "extend-video",
            "upscale-video",
            "motion-control",
            "lip-sync",
            "clean-plate",
            "render-to-real",
            "hdr",
            "outpaint",
            "video-compositing",
            "reference-video-to-video",
            "text-to-speech",
            "text-to-music",
            "text-to-sound-effect",
        ]
        | str
    )
    status: Literal["active", "deprecated"] | str
    sunset_at: datetime | None = Field(..., alias="sunsetAt")
    """
    A deprecated model refuses new requests from this time
    """
    request_schema: dict[str, Any] = Field(..., alias="requestSchema")
    """
    JSON Schema (2020-12) for POST /v1/runs with this model; x-roles lists each input role's accepted media and limits
    """


class QuoteInput(BaseModel):
    role: (
        Literal[
            "source", "reference", "face-reference", "start-frame", "end-frame", "keyframe", "mask"
        ]
        | str
    )
    asset_id: str = Field(..., alias="assetId")
    """
    Library asset ID
    """
    time_seconds: float | None = Field(None, alias="timeSeconds")
    """
    Keyframes only, and required for them: seconds from the start of the video, on one of the model's frames
    """


class QuoteBilling(BaseModel):
    mode: Literal["platform", "byok", "test"] | str
    quoted_micro_usd: int = Field(..., alias="quotedMicroUsd")
    """
    Reserved maximum expected charge
    """


class Quote(BaseModel):
    model: str
    inputs: list[QuoteInput]
    """
    The request's inputs in order, each as the Library asset create would use: a url input's asset is the one ZeroGen imported for this quote. Send these as the create's inputs so it doesn't import the URLs again. Empty when the request has none
    """
    billing: QuoteBilling


class RunOutputWarning(BaseModel):
    code: str
    message: str


class RunOutputDraft(BaseModel):
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    When upscaling this output closes
    """
    upscalable: bool
    """
    A final can be requested now: unexpired, with no final in progress
    """
    upscale: Literal["upscaling", "upscaled"] | str | None
    """
    The newest final's state, or null when none was requested
    """
    final_resolution: str | None = Field(..., alias="finalResolution")
    final_asset_id: str | None = Field(..., alias="finalAssetId")


class RunBillingHold(BaseModel):
    state: Literal["running", "ended", "needs_attention"] | str
    """
    running: the run has not ended; ended: it ended and the hold is still pending; needs_attention: it has stayed pending 30 minutes after ending, or 24 hours after admission with no end recorded (endedAt then stays null), so ZeroGen is looking into it
    """
    ended_at: datetime | None = Field(..., alias="endedAt")
    """
    When the run ended; null while it runs or when no end was recorded
    """


class RunBilling(BaseModel):
    mode: Literal["platform", "byok", "test"] | str
    state: Literal["held", "charged", "released"] | str | None
    """
    held: an amount is reserved and nothing is charged yet; charged: chargedMicroUsd is the final charge; released: the hold ended with no charge; null: billing never admitted the run, so nothing was held or charged
    """
    hold: RunBillingHold | None
    """
    While held, where the run stands; null in any other state. It reports facts, not what settlement will do
    """
    quoted_micro_usd: int | None = Field(..., alias="quotedMicroUsd")
    """
    Reserved maximum expected charge
    """
    held_micro_usd: int | None = Field(..., alias="heldMicroUsd")
    """
    While held, the amount reserved now; it is never a charge
    """
    charged_micro_usd: int | None = Field(..., alias="chargedMicroUsd")
    """
    The final charge once charged, zero once released; it can rarely exceed the quote
    """


class RunRequestInput(BaseModel):
    role: (
        Literal[
            "source", "reference", "face-reference", "start-frame", "end-frame", "keyframe", "mask"
        ]
        | str
    )
    asset_id: str = Field(..., alias="assetId")
    """
    Library asset ID
    """
    time_seconds: float | None = Field(None, alias="timeSeconds")
    """
    Keyframes only, and required for them: seconds from the start of the video, on one of the model's frames
    """


class RunRequestOutput(BaseModel):
    count: int | None = None
    size: str | None = None
    """
    Image size: auto or WIDTHxHEIGHT in pixels, such as 1024x1536
    """
    quality: str | None = None
    background: str | None = None
    format: Literal["png", "jpeg", "webp"] | str | None = None
    aspect_ratio: str | None = Field(None, alias="aspectRatio")
    resolution: str | None = None
    duration_seconds: float | None = Field(None, alias="durationSeconds")
    include_audio: bool | None = Field(None, alias="includeAudio")


class RunRequestLayers(BaseModel):
    max: int | None = None
    """
    The most layers to return, the base layer included
    """
    text_recognition: bool | None = Field(None, alias="textRecognition")
    """
    Also read each plain text layer's text, lines and approximate style
    """


class RunRequestUpscaleDraft(BaseModel):
    run_id: str = Field(..., alias="runId")
    output_index: int = Field(..., alias="outputIndex")
    resolution: str | None = None


class RunRequest(BaseModel):
    model: str | None
    prompt: str | None = None
    """
    Untrusted content
    """
    inputs: list[RunRequestInput] | None = None
    output: RunRequestOutput | None = None
    voice: str | None = None
    """
    Speech models only: the voice to read the prompt in, from the model's voices
    """
    parameters: dict[str, str | float | bool] | None = None
    """
    Only the parameters the model's schema lists
    """
    seed: int | None = None
    continuation: Literal["auto", "none"] | str | None = None
    """
    Nano Banana edits of their own outputs continue that conversation; none sends the image alone
    """
    layers: RunRequestLayers | None = None
    """
    Only for image-to-layers models: each output is a layer, the base first, and the quote holds max of them
    """
    upscale_draft: RunRequestUpscaleDraft | None = Field(None, alias="upscaleDraft")
    """
    For a final, the draft output it upscaled, in place of the draft's settings
    """


class UploadUpload(BaseModel):
    method: Literal["PUT"] | str
    url: str
    headers: dict[str, str]
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    Start every PUT before this time. Request a new target with POST /v1/uploads/{uploadId}/target if it passes.
    """


class UploadUpload1Part(BaseModel):
    part_number: int = Field(..., alias="partNumber")
    offset_bytes: int = Field(..., alias="offsetBytes")
    size_bytes: int = Field(..., alias="sizeBytes")
    url: str


class UploadUpload1(BaseModel):
    method: Literal["PUT"] | str
    part_size_bytes: int = Field(..., alias="partSizeBytes")
    """
    The size of every part but the last, which holds the rest of the file
    """
    part_count: int = Field(..., alias="partCount")
    """
    How many parts the file is sent in
    """
    parts: list[UploadUpload1Part]
    """
    The parts still to send: PUT each part's sizeBytes bytes, read from offsetBytes in the file, to its url. Parts can go in any order and at once. Sending a part again replaces it.
    """
    headers: dict[str, str]
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    Start every PUT before this time. Request a new target with POST /v1/uploads/{uploadId}/target if it passes.
    """


class UploadFolder(BaseModel):
    id: str
    filed: bool
    error: str | None
    """
    Why it wasn't added; null once it was
    """


class AssetLabel(BaseModel):
    id: str
    name: str


class AssetDeclaredToolIntegration(BaseModel):
    name: str
    version: str | None


class AssetDeclaredTool(BaseModel):
    name: str
    version: str | None
    integration: AssetDeclaredToolIntegration | None
    models: list[str] | None


class AssetDeclaredExternalRef(BaseModel):
    system: str
    id: str


class AssetDeclared(BaseModel):
    tool: AssetDeclaredTool
    external_ref: AssetDeclaredExternalRef | None = Field(..., alias="externalRef")
    occurred_at: datetime | None = Field(..., alias="occurredAt")


class AssetDetailLabel(BaseModel):
    id: str
    name: str


class AssetDetailDeclaredToolIntegration(BaseModel):
    name: str
    version: str | None


class AssetDetailDeclaredTool(BaseModel):
    name: str
    version: str | None
    integration: AssetDetailDeclaredToolIntegration | None
    models: list[str] | None


class AssetDetailDeclaredExternalRef(BaseModel):
    system: str
    id: str


class AssetDetailDeclared(BaseModel):
    tool: AssetDetailDeclaredTool
    external_ref: AssetDetailDeclaredExternalRef | None = Field(..., alias="externalRef")
    occurred_at: datetime | None = Field(..., alias="occurredAt")


class AssetPreview(BaseModel):
    image96_url: str = Field(..., alias="image96Url")
    """
    A WebP image up to 96 pixels wide
    """
    image512_url: str = Field(..., alias="image512Url")
    """
    A WebP image up to 512 pixels wide
    """
    video_url: str | None = Field(..., alias="videoUrl")
    """
    For a video, the whole video as WebM with sound, up to 854×480 and never larger than the original; null for other assets and until it's made
    """
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    When the URLs stop loading; read the asset or run again for new ones
    """


class Creator(BaseModel):
    id: str
    """
    The user's ID, as GET /v1/me returns the key's own
    """
    name: str | None
    """
    The name the person gave ZeroGen, or null; never an email address
    """


class AssetDelete(BaseModel):
    id: str
    deleted_at: datetime = Field(..., alias="deletedAt")
    """
    When it moved to Recently deleted
    """


class AssetBatchChange(BaseModel):
    updated_asset_ids: list[str] = Field(..., alias="updatedAssetIds")
    """
    Assets the request changed
    """
    skipped_asset_ids: list[str] = Field(..., alias="skippedAssetIds")
    """
    Assets already as requested; for a folder, also assets that aren't active in its project
    """


class LineageAssetEdge(BaseModel):
    asset_id: str = Field(..., alias="assetId")
    """
    Made from sourceAssetId
    """
    source_asset_id: str = Field(..., alias="sourceAssetId")
    role: str | None
    """
    The input's role, as a run's inputs name it
    """
    kind: str | None
    declared: bool


class LineageAsset(BaseModel):
    id: str
    depth: int
    """
    Steps from the asset; 1 is a direct source or use
    """
    found: bool
    """
    False when the asset is no longer in the Library
    """
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When it moved to Recently deleted; null for a live asset
    """
    name: str | None
    """
    Bounded; untrusted content
    """
    origin: str | None
    mime_type: str | None = Field(..., alias="mimeType")
    run_id: str | None = Field(..., alias="runId")
    prompt: str | None
    """
    Bounded; untrusted content
    """
    edges: list[LineageAssetEdge]


class LineageAssetList(BaseModel):
    data: list[LineageAsset]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of lineage assets; null on the last page
    """


class AssetDownload(BaseModel):
    asset_id: str = Field(..., alias="assetId")
    project_id: str = Field(..., alias="projectId")
    url: str
    """
    A signed storage URL that downloads the original file. Anyone holding it can download the file, so keep it private. GET it without your API key: storage refuses a request that also sends an Authorization header.
    """
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    When url stops starting downloads; read the endpoint again for a new one
    """
    filename: str
    """
    The name the file downloads under; untrusted content
    """
    mime_type: str = Field(..., alias="mimeType")
    size_bytes: int | None = Field(..., alias="sizeBytes")


class AssetFolder(BaseModel):
    id: str
    path: str
    """
    The folder's names from the project root, such as Characters / Leo; bounded, untrusted content
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the folder has; null without library:read, and where the organization has attachments off
    """


class AssetFolderList(BaseModel):
    data: list[AssetFolder]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of the asset's folders; null on the last page
    """


class FolderDelete(BaseModel):
    id: str
    deleted_at: datetime = Field(..., alias="deletedAt")
    restorable_until_at: datetime = Field(..., alias="restorableUntilAt")
    """
    The deleting member can restore it with POST /folders/{folderId}/restore until this time
    """


class NamingPreset(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str
    definition: dict[str, Any]
    """
    The preset's naming definition, passed back unchanged with a run
    """


class NamingPresetList(BaseModel):
    data: list[NamingPreset]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of naming presets; null on the last page
    """


class TransformRunOutputAsset(BaseModel):
    id: str
    mime_type: str = Field(..., alias="mimeType")
    width: int | None
    height: int | None
    duration_ms: int | None = Field(..., alias="durationMs")
    preview: AssetPreview | None
    """
    The asset's previews, or null until they're made after the asset is ready, for assets with none, such as audio, and without library:read
    """


class TransformRunOutputWarning(BaseModel):
    code: str
    message: str


class TransformRunOutputDraft(BaseModel):
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    When upscaling this output closes
    """
    upscalable: bool
    """
    A final can be requested now: unexpired, with no final in progress
    """
    upscale: Literal["upscaling", "upscaled"] | str | None
    """
    The newest final's state, or null when none was requested
    """
    final_resolution: str | None = Field(..., alias="finalResolution")
    final_asset_id: str | None = Field(..., alias="finalAssetId")


class TransformRunBillingHold(BaseModel):
    state: Literal["running", "ended", "needs_attention"] | str
    """
    running: the run has not ended; ended: it ended and the hold is still pending; needs_attention: it has stayed pending 30 minutes after ending, or 24 hours after admission with no end recorded (endedAt then stays null), so ZeroGen is looking into it
    """
    ended_at: datetime | None = Field(..., alias="endedAt")
    """
    When the run ended; null while it runs or when no end was recorded
    """


class TransformRunBilling(BaseModel):
    mode: Literal["platform", "byok", "test"] | str
    state: Literal["held", "charged", "released"] | str | None
    """
    held: an amount is reserved and nothing is charged yet; charged: chargedMicroUsd is the final charge; released: the hold ended with no charge; null: billing never admitted the run, so nothing was held or charged
    """
    hold: TransformRunBillingHold | None
    """
    While held, where the run stands; null in any other state. It reports facts, not what settlement will do
    """
    quoted_micro_usd: int | None = Field(..., alias="quotedMicroUsd")
    """
    Reserved maximum expected charge
    """
    held_micro_usd: int | None = Field(..., alias="heldMicroUsd")
    """
    While held, the amount reserved now; it is never a charge
    """
    charged_micro_usd: int | None = Field(..., alias="chargedMicroUsd")
    """
    The final charge once charged, zero once released; it can rarely exceed the quote
    """


class TransformRunRequestInput(BaseModel):
    role: (
        Literal[
            "source", "reference", "face-reference", "start-frame", "end-frame", "keyframe", "mask"
        ]
        | str
    )
    asset_id: str = Field(..., alias="assetId")
    """
    Library asset ID
    """
    time_seconds: float | None = Field(None, alias="timeSeconds")
    """
    Keyframes only, and required for them: seconds from the start of the video, on one of the model's frames
    """


class TransformRunRequestOutput(BaseModel):
    count: int | None = None
    size: str | None = None
    """
    Image size: auto or WIDTHxHEIGHT in pixels, such as 1024x1536
    """
    quality: str | None = None
    background: str | None = None
    format: Literal["png", "jpeg", "webp"] | str | None = None
    aspect_ratio: str | None = Field(None, alias="aspectRatio")
    resolution: str | None = None
    duration_seconds: float | None = Field(None, alias="durationSeconds")
    include_audio: bool | None = Field(None, alias="includeAudio")


class TransformRunRequestLayers(BaseModel):
    max: int | None = None
    """
    The most layers to return, the base layer included
    """
    text_recognition: bool | None = Field(None, alias="textRecognition")
    """
    Also read each plain text layer's text, lines and approximate style
    """


class TransformRunRequestUpscaleDraft(BaseModel):
    run_id: str = Field(..., alias="runId")
    output_index: int = Field(..., alias="outputIndex")
    resolution: str | None = None


class TransformRunRequest(BaseModel):
    model: str | None
    prompt: str | None = None
    """
    Untrusted content
    """
    inputs: list[TransformRunRequestInput] | None = None
    output: TransformRunRequestOutput | None = None
    voice: str | None = None
    """
    Speech models only: the voice to read the prompt in, from the model's voices
    """
    parameters: dict[str, str | float | bool] | None = None
    """
    Only the parameters the model's schema lists
    """
    seed: int | None = None
    continuation: Literal["auto", "none"] | str | None = None
    """
    Nano Banana edits of their own outputs continue that conversation; none sends the image alone
    """
    layers: TransformRunRequestLayers | None = None
    """
    Only for image-to-layers models: each output is a layer, the base first, and the quote holds max of them
    """
    upscale_draft: TransformRunRequestUpscaleDraft | None = Field(None, alias="upscaleDraft")
    """
    For a final, the draft output it upscaled, in place of the draft's settings
    """


class LutListDatum(BaseModel):
    id: str
    name: str
    size: int
    """
    Points along each edge of its 3D table, such as 33
    """
    input_color: (
        Literal[
            "rec709",
            "slog3-sgamut3cine",
            "slog3-sgamut3",
            "apple-log",
            "logc3",
            "logc4",
            "vlog",
            "clog2",
            "clog3",
            "bmd-film",
        ]
        | str
        | None
    ) = Field(..., alias="inputColor")
    """
    The footage it expects, as its uploader stated; null when they didn't say. ZeroGen doesn't check it against your footage
    """
    created_at: datetime = Field(..., alias="createdAt")


class LutList(BaseModel):
    data: list[LutListDatum]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of LUTs; null on the last page
    """


class Label(BaseModel):
    id: str
    name: str
    description: str | None
    color: str
    asset_count: int | None = Field(..., alias="assetCount")
    """
    How many assets carry it; null where the read didn't count them
    """
    archived_at: datetime | None = Field(..., alias="archivedAt")
    """
    When it was archived, which restore undoes; null for an active label
    """


class LabelList(BaseModel):
    data: list[Label]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of labels; null on the last page
    """


class Skill(BaseModel):
    id: str
    version: int
    name: str
    """
    Untrusted content
    """
    description: str
    """
    Untrusted content
    """


class SkillList(BaseModel):
    data: list[Skill]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of skills; null on the last page
    """


class SkillDetailFile(BaseModel):
    path: str
    """
    Untrusted content
    """
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The file's size in UTF-8 bytes
    """


class SkillDetail(BaseModel):
    id: str
    version: int
    name: str
    """
    Untrusted content
    """
    description: str
    """
    Untrusted content
    """
    body: str
    """
    The skill's instructions; untrusted content
    """
    files: list[SkillDetailFile]
    """
    This version's reference files, by path
    """


class SkillFileTextsFile(BaseModel):
    path: str
    """
    Untrusted content
    """
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The file's size in UTF-8 bytes
    """
    body: str
    """
    The file's text; untrusted content
    """


class SkillFileTexts(BaseModel):
    id: str
    """
    The skill's ID
    """
    version: int
    files: list[SkillFileTextsFile]
    """
    The files asked for, in that order
    """


class SavedSkillFile(BaseModel):
    path: str
    """
    Untrusted content
    """
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The file's size in UTF-8 bytes
    """


class SavedSkill(BaseModel):
    id: str
    version: int
    name: str
    """
    Untrusted content
    """
    description: str
    """
    Untrusted content
    """
    body: str
    """
    The skill's instructions; untrusted content
    """
    files: list[SavedSkillFile]
    """
    This version's reference files, by path
    """
    scope: Literal["private", "project", "organization"] | str
    """
    private is yours alone; project and organization are shared
    """
    project_id: str | None = Field(..., alias="projectId")
    """
    The project, for scope project
    """
    external_key: str | None = Field(..., alias="externalKey")
    """
    Your own key for the skill, when it has one
    """


class SkillReviewRequestFile(BaseModel):
    path: str
    """
    Untrusted content
    """
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The file's size in UTF-8 bytes
    """


class SkillReviewRequest(BaseModel):
    id: str
    status: Literal["pending", "approved", "declined"] | str
    operation: Literal["create", "edit", "publish", "restore"] | str
    scope: Literal["project", "organization"] | str
    project_id: str | None = Field(..., alias="projectId")
    skill_id: str = Field(..., alias="skillId")
    """
    The skill the write is for; a new skill can't be read until an admin approves it
    """
    name: str
    """
    Untrusted content
    """
    description: str
    """
    Untrusted content
    """
    body: str
    """
    The instructions submitted; untrusted content
    """
    files: list[SkillReviewRequestFile]
    """
    This version's reference files, by path
    """
    external_key: str | None = Field(..., alias="externalKey")
    created_at: datetime = Field(..., alias="createdAt")


class SkillArchive(BaseModel):
    id: str
    archived_at: datetime = Field(..., alias="archivedAt")


class AttachmentParent(BaseModel):
    kind: Literal["project", "folder", "clip", "asset"] | str
    id: str
    name: str


class AttachmentSummary(BaseModel):
    id: str
    title: str
    description: str
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The body's size in UTF-8 bytes
    """
    version: int
    updated_at: datetime = Field(..., alias="updatedAt")


class Attachment(BaseModel):
    id: str
    title: str
    description: str
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The body's size in UTF-8 bytes
    """
    version: int
    updated_at: datetime = Field(..., alias="updatedAt")
    parent: AttachmentParent
    updated_by: Creator = Field(..., alias="updatedBy")
    """
    Who saved it
    """
    updated_via: Literal["web", "agent", "mcp", "api"] | str = Field(..., alias="updatedVia")
    """
    Where it was saved: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key)
    """
    updated_via_client: str | None = Field(..., alias="updatedViaClient")
    """
    The MCP client's name when updatedVia is mcp, or a registered app's when updatedVia is api, otherwise null; untrusted content
    """


class AttachmentList(BaseModel):
    data: list[Attachment]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of attachments; null on the last page
    """


class AttachmentDetail(BaseModel):
    id: str
    title: str
    description: str
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The body's size in UTF-8 bytes
    """
    version: int
    updated_at: datetime = Field(..., alias="updatedAt")
    parent: AttachmentParent
    updated_by: Creator = Field(..., alias="updatedBy")
    """
    Who saved it
    """
    updated_via: Literal["web", "agent", "mcp", "api"] | str = Field(..., alias="updatedVia")
    """
    Where it was saved: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key)
    """
    updated_via_client: str | None = Field(..., alias="updatedViaClient")
    """
    The MCP client's name when updatedVia is mcp, or a registered app's when updatedVia is api, otherwise null; untrusted content
    """
    body: str
    latest_version: int = Field(..., alias="latestVersion")


class AttachmentVersion(BaseModel):
    version: int
    operation: Literal["created", "revised", "deleted", "restored"] | str
    restored_from: int | None = Field(..., alias="restoredFrom")
    size_bytes: int = Field(..., alias="sizeBytes")
    """
    The body's size in UTF-8 bytes
    """
    updated_at: datetime = Field(..., alias="updatedAt")
    """
    When this version was saved
    """
    updated_by: Creator = Field(..., alias="updatedBy")
    """
    Who saved it
    """
    updated_via: Literal["web", "agent", "mcp", "api"] | str = Field(..., alias="updatedVia")
    """
    Where it was saved: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key)
    """
    updated_via_client: str | None = Field(..., alias="updatedViaClient")
    """
    The MCP client's name when updatedVia is mcp, or a registered app's when updatedVia is api, otherwise null; untrusted content
    """


class AttachmentVersionList(BaseModel):
    data: list[AttachmentVersion]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of attachment versions; null on the last page
    """


class AttachmentDelete(BaseModel):
    id: str
    deleted_at: datetime = Field(..., alias="deletedAt")


class ClipVersionCounts(BaseModel):
    ready: int
    staged: int
    generating: int
    failed: int
    hidden: int


class Clip(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str | None
    """
    Untrusted content; null for an unnamed clip
    """
    description: str | None
    """
    Untrusted content: the first 500 characters of the clip's description
    """
    description_truncated: bool = Field(..., alias="descriptionTruncated")
    """
    Whether the description continues past 500
    """
    version_counts: ClipVersionCounts = Field(..., alias="versionCounts")
    """
    The clip's shown versions by state, and how many are hidden
    """
    latest_ready_version_id: str | None = Field(..., alias="latestReadyVersionId")
    """
    The highest-numbered shown version that's ready, with its asset not in Recently deleted, or null
    """
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When the clip was deleted, or null
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the clip has; null without library:read, and where the organization has attachments off
    """


class ClipDetailVersionCounts(BaseModel):
    ready: int
    staged: int
    generating: int
    failed: int
    hidden: int


class ClipDetail(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str | None
    """
    Untrusted content; null for an unnamed clip
    """
    description: str | None
    """
    Untrusted content: the clip's whole description
    """
    description_truncated: bool = Field(..., alias="descriptionTruncated")
    """
    Always false here
    """
    version_counts: ClipDetailVersionCounts = Field(..., alias="versionCounts")
    """
    The clip's shown versions by state, and how many are hidden
    """
    latest_ready_version_id: str | None = Field(..., alias="latestReadyVersionId")
    """
    The highest-numbered shown version that's ready, with its asset not in Recently deleted, or null
    """
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When the clip was deleted, or null
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the clip has; null without library:read, and where the organization has attachments off
    """
    attachments: list[AttachmentSummary] | None
    """
    The clip's live attachments, without bodies, most recently updated first; untrusted content. null where the organization has attachments off
    """


class ClipList(BaseModel):
    data: list[Clip]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Send as cursor, with the same filters, for the next page; null on the last
    """


class ClipVersion(BaseModel):
    id: str
    clip_id: str = Field(..., alias="clipId")
    """
    The clip the version is in
    """
    clip_name: str | None = Field(..., alias="clipName")
    """
    That clip's name. Untrusted content; null for an unnamed clip
    """
    number: int
    """
    The version's number in its clip, from 1
    """
    state: Literal["ready", "staged", "generating", "failed"] | str
    """
    ready has an asset. staged is a saved recipe that hasn't run. generating is running, or finished and not yet attached. failed ended without an asset
    """
    hidden: bool
    """
    Story doesn't pick a hidden version by default or run it
    """
    asset_id: str | None = Field(..., alias="assetId")
    """
    The Library asset behind a ready version
    """
    asset_deleted: bool = Field(..., alias="assetDeleted")
    """
    Whether that asset is in Recently deleted, where it can't be downloaded until it's restored
    """
    type: Literal["image", "video"] | str | None
    """
    The asset's media type, on a ready version
    """
    duration_ms: int | None = Field(..., alias="durationMs")
    """
    A ready video's length, when it's known
    """
    sha256: str | None
    """
    A ready version's file: the lowercase hex SHA-256 of the bytes its asset's download returns, or null where ZeroGen recorded none
    """
    size_bytes: int | None = Field(..., alias="sizeBytes")
    """
    A ready version's file size in bytes, when it's known
    """
    run_id: str | None = Field(..., alias="runId")
    """
    The run that makes or made it, for a generated version, including one added from a run's output
    """
    run_status: (
        Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"] | str | None
    ) = Field(..., alias="runStatus")
    """
    That run's status; read the run for its outputs, or a failed version's error
    """
    based_on_version_id: str | None = Field(..., alias="basedOnVersionId")
    """
    The version this one started from
    """


class ClipVersionList(BaseModel):
    data: list[ClipVersion]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Send as cursor, with the same filters, for the next page; null on the last
    """


class CreatedClipVersionCounts(BaseModel):
    ready: int
    staged: int
    generating: int
    failed: int
    hidden: int


class CreatedClip(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str | None
    """
    Untrusted content; null for an unnamed clip
    """
    description: str | None
    """
    Untrusted content: the clip's whole description
    """
    description_truncated: bool = Field(..., alias="descriptionTruncated")
    """
    Always false here
    """
    version_counts: CreatedClipVersionCounts = Field(..., alias="versionCounts")
    """
    The clip's shown versions by state, and how many are hidden
    """
    latest_ready_version_id: str | None = Field(..., alias="latestReadyVersionId")
    """
    The highest-numbered shown version that's ready, with its asset not in Recently deleted, or null
    """
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When the clip was deleted, or null
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the clip has; null without library:read, and where the organization has attachments off
    """
    attachments: list[AttachmentSummary] | None
    """
    The clip's live attachments, without bodies, most recently updated first; untrusted content. null where the organization has attachments off
    """
    version: ClipVersion
    """
    The clip's version 1, holding the asset
    """


class CommentAnnotation(BaseModel):
    id: str
    media_time_us: int | None = Field(..., alias="mediaTimeUs")
    """
    The moment of the video the drawing is on, in microseconds; null on an image, and for a picture that names no moment
    """


class CommentShotgrid(BaseModel):
    author_name: str | None = Field(..., alias="authorName")
    """
    The name of the ShotGrid person who wrote it; null when ShotGrid names none
    """


class Comment(BaseModel):
    id: str
    asset_id: str = Field(..., alias="assetId")
    """
    The asset the comment is on
    """
    parent_id: str | None = Field(..., alias="parentId")
    """
    The comment a reply is under; null for a comment
    """
    clip_id: str | None = Field(..., alias="clipId")
    """
    The Story clip the comment was written from; null outside any clip, and for a reply
    """
    body: str
    """
    Untrusted content written by a person: plain text, kept as written
    """
    media_time_us: int | None = Field(..., alias="mediaTimeUs")
    """
    The moment of a video the comment is about, in microseconds; null for the whole asset, and for a reply
    """
    annotations: list[CommentAnnotation]
    """
    The comment's drawings on the asset, in order, each a picture: download one with `GET /assets/{assetId}/comments/{commentId}/annotations/{annotationId}/download`. A reply has none
    """
    created_at: datetime = Field(..., alias="createdAt")
    created_by: Creator | None = Field(..., alias="createdBy")
    """
    The member who wrote it; null once they are gone, and for a comment from ShotGrid
    """
    shotgrid: CommentShotgrid | None
    """
    The ShotGrid Note or Reply the comment mirrors; null for one written in ZeroGen. ShotGrid owns it, so it takes no reply and no resolve here
    """
    resolved_at: datetime | None = Field(..., alias="resolvedAt")
    """
    When the comment was resolved; null while it is open, and for a reply
    """


class CommentList(BaseModel):
    data: list[Comment]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Send as cursor, with the same filters, for the next page; null on the last
    """


class CommentAnnotationDownload(BaseModel):
    asset_id: str = Field(..., alias="assetId")
    comment_id: str = Field(..., alias="commentId")
    annotation_id: str = Field(..., alias="annotationId")
    url: str
    """
    A signed storage URL that downloads the picture. Anyone holding it can download the file, so keep it private. GET it without your API key: storage refuses a request that also sends an Authorization header.
    """
    expires_at: datetime = Field(..., alias="expiresAt")
    """
    When url stops starting downloads, 11 hours after the response; read the endpoint again for a new one
    """
    filename: str
    """
    The name the file downloads under
    """
    mime_type: str = Field(..., alias="mimeType")


class BucketConnection(BaseModel):
    id: str
    """
    The connection's ID
    """
    name: str
    """
    The bucket, and the folder within it, that the connection opens
    """
    can_import: bool = Field(..., alias="canImport")
    """
    Whether ZeroGen can read from the bucket
    """
    can_export: bool = Field(..., alias="canExport")
    """
    Whether ZeroGen can write to the bucket
    """


class BucketConnectionList(BaseModel):
    data: list[BucketConnection]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Send as cursor, with the same filters, for the next page; null on the last
    """


class BucketEntry(BaseModel):
    kind: Literal["folder", "file"] | str
    name: str
    path: str
    """
    Relative to the connection: empty for its top folder, a folder ends in `/`, a file doesn't.
    """
    mime_type: str | None = Field(..., alias="mimeType")
    """
    The format the file imports as; null for a folder
    """
    size_bytes: int | None = Field(..., alias="sizeBytes")
    """
    Null for a folder
    """
    cannot_import: Literal["empty", "large", "unreadable"] | str | None = Field(
        ..., alias="cannotImport"
    )
    """
    Why the file can't be imported: empty; large, over 200 MB for an image or 5 GB otherwise; or unreadable, stored compressed or under a key ZeroGen doesn't hold. Null when it can be, and for a folder.
    """
    retrieval_fee: bool = Field(..., alias="retrievalFee")
    """
    Reading the file costs the bucket's owner a retrieval fee, as archived storage does
    """
    already_in_library: bool = Field(..., alias="alreadyInLibrary")
    """
    The file declares the SHA-256 of a file already in the organization's Library. A hint: an import still hashes the bytes it copies.
    """


class BucketEntryList(BaseModel):
    data: list[BucketEntry]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Send as cursor, with the same filters, for the next page; null on the last
    """


class BucketImportFile(BaseModel):
    path: str
    status: Literal["imported", "exists", "failed", "not_started"] | str
    """
    imported: a new asset; exists: the project already held these bytes, and assetId is that asset; failed: see error; not_started: the request ran out of time first, so send the path again
    """
    asset_id: str | None = Field(..., alias="assetId")
    name: str | None
    """
    The asset's name
    """
    error: str | None


class BucketImportFolder(BaseModel):
    id: str
    filed_asset_ids: list[str] = Field(..., alias="filedAssetIds")
    error: str | None
    """
    Why the assets couldn't be added; the import stands
    """


class BucketImport(BaseModel):
    project_id: str = Field(..., alias="projectId")
    files: list[BucketImportFile]
    """
    One outcome for each path, in the order sent
    """
    folder: BucketImportFolder | None
    """
    The folder the assets were added to, when folderId was sent and a file imported
    """


class BucketExport(BaseModel):
    status: Literal["exported", "exists"] | str
    """
    The asset's file. exported: a new file; exists: a file was already at that path, and it was left as it is
    """
    path: str
    """
    The file's path. Relative to the connection: empty for its top folder, a folder ends in `/`, a file doesn't.
    """
    sidecar: Literal["exported", "exists", "failed"] | str | None
    """
    The metadata file beside a generation, when its project writes metadata sidecars; null otherwise
    """
    sidecar_error: str | None = Field(..., alias="sidecarError")


class ErrorDetails(BaseModel):
    model_config = ConfigDict(
        extra="allow",
    )
    __annotations__ = {
        "__pydantic_extra__": Dict[str, Any],
    }
    reason: str | None = None
    """
    The cause. Stable for rate_limited (request_limit, running_cap, platform_capacity, url_import_limit) and permission_denied (scope_required, role_required, not_creator, feature_not_enabled, early_access, test_key_sandbox, browser_request); for a run or output error, for diagnosis only
    """


class Error(BaseModel):
    code: str
    message: str
    param: str | None
    """
    The request field at fault, or null
    """
    retryable: bool
    details: ErrorDetails | None
    """
    More facts about the error, or null; each code says which it carries
    """


class ErrorResponse(BaseModel):
    error: Error


class Me(BaseModel):
    api_key: MeApiKey | None = Field(..., alias="apiKey")
    """
    The calling API key; null when an app's access token calls
    """
    app: MeApp | None
    """
    The app whose access token calls, acting for its signed-in person; null for an API key
    """
    organization: MeOrganization
    """
    The organization this request acts in
    """
    organizations: list[MeOrganization]
    """
    Every organization this credential can act in: an API key's own, or those the person selected when signing in to the app. Name one in the ZeroGen-Organization header.
    """
    user: Creator
    """
    The person the credential acts as: the key's owner or the app's signed-in person
    """
    sandbox: MeSandbox | None
    """
    Test keys and apps only: the project every request is confined to
    """


class RunOutputAsset(BaseModel):
    id: str
    mime_type: str = Field(..., alias="mimeType")
    width: int | None
    height: int | None
    duration_ms: int | None = Field(..., alias="durationMs")
    preview: AssetPreview | None
    """
    The asset's previews, or null until they're made after the asset is ready, for assets with none, such as audio, and without library:read
    """


class RunOutput(BaseModel):
    index: int
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | str
    asset: RunOutputAsset | None
    error: Error | None
    warnings: list[RunOutputWarning]
    """
    What the provider ignored, such as an unused reference; [] for nothing
    """
    draft: RunOutputDraft | None
    """
    For a 480p Draft output, when it can be upscaled to a final with the same seed; null for any other output
    """


class Run(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    """
    The project that holds the outputs
    """
    kind: Literal["generation", "transform", "upload"] | str
    model: str | None
    model_version: str | None = Field(..., alias="modelVersion")
    status: Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"] | str
    """
    queued and running mean the run hasn't ended. On every other status, check each output: a cancelled or failed run can still hold succeeded outputs, which are kept and charged
    """
    outputs: list[RunOutput]
    error: Error | None
    billing: RunBilling
    created_by: Creator | None = Field(..., alias="createdBy")
    """
    Who made it; null when ZeroGen recorded no one
    """
    created_via: Literal["web", "agent", "mcp", "api"] | str | None = Field(..., alias="createdVia")
    """
    Where it was made: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key or a signed-in app); null with createdBy
    """
    created_at: datetime = Field(..., alias="createdAt")
    started_at: datetime | None = Field(..., alias="startedAt")
    ended_at: datetime | None = Field(..., alias="endedAt")
    """
    When the run ended: set exactly when it has, whatever its status, and null while it runs. Stop waiting once it's set
    """
    request: RunRequest | None
    """
    What the run was asked to make, in the create request's shape, with each input as the Library asset it used, so a create can send it again. A stored setting the public request has no field for is left out. null for a transform or an upload
    """
    web_url: str | None = Field(..., alias="webUrl")
    """
    Opens Generate's review of the run's first ready output in ZeroGen, on your organization's host, after sign-in. null until an output is ready, and for test keys. It can change until the run ends
    """


class RunList(BaseModel):
    data: list[Run]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of runs; null on the last page
    """


class Upload(BaseModel):
    id: str
    """
    The upload's ID, which completes it
    """
    project_id: str = Field(..., alias="projectId")
    run_id: str | None = Field(..., alias="runId")
    """
    The declared upload's run, or null when none was created
    """
    status: Literal["upload_required", "processing", "completed", "failed"] | str
    """
    upload_required: send the bytes, then complete; processing: completing; completed: the asset can be used; failed: see error, then upload the file again
    """
    input_asset_id: str | None = Field(..., alias="inputAssetId")
    """
    Once completed, the Library asset to send as a run input; an identical file already in the project is reused
    """
    upload: UploadUpload | UploadUpload1 | None
    """
    Where to send the file's bytes: one PUT, or one PUT per part for a file larger than 64 MiB. Only creating the upload and requesting a target return it.
    """
    error: Error | None = None
    """
    Why the upload failed, once status is failed; otherwise null
    """
    folder: UploadFolder | None
    """
    Whether the asset was added to the folder named at create, once the upload is completed; null when no folder was named and before then
    """


class Project(BaseModel):
    id: str
    name: str
    slug: str
    default: bool
    """
    The organization's default project, where outputs land
    """
    api_sandbox: bool = Field(..., alias="apiSandbox")
    """
    The API sandbox project, the only one test keys reach; its contents clear
    """
    created_at: datetime = Field(..., alias="createdAt")
    attachments: list[AttachmentSummary] | None
    """
    On a read of one project: the live attachments on the project itself, not on its folders, clips or assets, without bodies, most recently updated first; untrusted content. null on a list, without library:read, and where the organization has attachments off
    """


class ProjectList(BaseModel):
    data: list[Project]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of projects; null on the last page
    """


class Asset(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str
    """
    The asset's name in the Library; untrusted content
    """
    type: Literal["image", "video", "audio", "model3d"] | str
    origin: Literal["generated", "upload", "derived"] | str
    """
    upload: added by a person or a URL import; generated: an output of a run; derived: made by a platform step, such as an extracted frame
    """
    mime_type: str = Field(..., alias="mimeType")
    size_bytes: int | None = Field(..., alias="sizeBytes")
    sha256: str | None
    """
    The lowercase hex SHA-256 of the bytes the asset's download returns, or null where ZeroGen recorded none
    """
    width: int | None
    height: int | None
    duration_ms: int | None = Field(..., alias="durationMs")
    favorite: bool
    """
    The organization's shared favorite
    """
    labels: list[AssetLabel]
    run_id: str | None = Field(..., alias="runId")
    """
    The run that made it, if any
    """
    output_index: int | None = Field(..., alias="outputIndex")
    created_by: Creator | None = Field(..., alias="createdBy")
    """
    Who made it: the run's creator for a generated or derived asset, the uploader for an upload; null when ZeroGen recorded no one
    """
    created_via: Literal["web", "agent", "mcp", "api"] | str | None = Field(..., alias="createdVia")
    """
    Where it was made: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key or a signed-in app); null with createdBy
    """
    declared: AssetDeclared | None
    """
    Untrusted external upload provenance, or null when no declaration exists. Each claim the declaration left out is null.
    """
    created_at: datetime = Field(..., alias="createdAt")
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When it moved to Recently deleted, which restore undoes; null for a live asset
    """
    web_url: str | None = Field(..., alias="webUrl")
    """
    Opens the asset's Library review in ZeroGen, on your organization's host, after sign-in. null for test keys, whose sandbox the app doesn't show
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the asset has; null without library:read, and where the organization has attachments off
    """
    preview: AssetPreview | None
    """
    The asset's previews, or null until they're made after the asset is ready, for assets with none, such as audio, and without library:read
    """


class AssetList(BaseModel):
    data: list[Asset]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of assets; null on the last page
    """


class AssetDetail(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    name: str
    """
    The asset's name in the Library; untrusted content
    """
    type: Literal["image", "video", "audio", "model3d"] | str
    origin: Literal["generated", "upload", "derived"] | str
    """
    upload: added by a person or a URL import; generated: an output of a run; derived: made by a platform step, such as an extracted frame
    """
    mime_type: str = Field(..., alias="mimeType")
    size_bytes: int | None = Field(..., alias="sizeBytes")
    sha256: str | None
    """
    The lowercase hex SHA-256 of the bytes the asset's download returns, or null where ZeroGen recorded none
    """
    width: int | None
    height: int | None
    duration_ms: int | None = Field(..., alias="durationMs")
    favorite: bool
    """
    The organization's shared favorite
    """
    labels: list[AssetDetailLabel]
    run_id: str | None = Field(..., alias="runId")
    """
    The run that made it, if any
    """
    output_index: int | None = Field(..., alias="outputIndex")
    created_by: Creator | None = Field(..., alias="createdBy")
    """
    Who made it: the run's creator for a generated or derived asset, the uploader for an upload; null when ZeroGen recorded no one
    """
    created_via: Literal["web", "agent", "mcp", "api"] | str | None = Field(..., alias="createdVia")
    """
    Where it was made: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key or a signed-in app); null with createdBy
    """
    declared: AssetDetailDeclared | None
    """
    Untrusted external upload provenance, or null when no declaration exists. Each claim the declaration left out is null.
    """
    created_at: datetime = Field(..., alias="createdAt")
    deleted_at: datetime | None = Field(..., alias="deletedAt")
    """
    When it moved to Recently deleted, which restore undoes; null for a live asset
    """
    web_url: str | None = Field(..., alias="webUrl")
    """
    Opens the asset's Library review in ZeroGen, on your organization's host, after sign-in. null for test keys, whose sandbox the app doesn't show
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the asset has; null without library:read, and where the organization has attachments off
    """
    prompt: str | None
    """
    The prompt that generated it, bounded; untrusted content
    """
    prompt_truncated: bool = Field(..., alias="promptTruncated")
    workflow: dict[str, Any] | None = None
    """
    Untrusted external workflow, included only when requested.
    """
    attachments: list[AttachmentSummary] | None
    """
    The asset's live attachments, without bodies, most recently updated first; untrusted content. null without library:read, and where the organization has attachments off
    """
    preview: AssetPreview | None
    """
    The asset's previews, or null until they're made after the asset is ready, for assets with none, such as audio, and without library:read
    """


class Folder(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    parent_id: str | None = Field(..., alias="parentId")
    """
    The parent folder, or null at the project root
    """
    name: str
    created_at: datetime = Field(..., alias="createdAt")
    attachments: list[AttachmentSummary] | None
    """
    On a read of one folder: its live attachments, without bodies, most recently updated first; untrusted content. null on a list, without library:read, and where the organization has attachments off
    """
    attachment_count: int | None = Field(..., alias="attachmentCount")
    """
    How many live attachments the folder has; null without library:read, and where the organization has attachments off
    """


class FolderList(BaseModel):
    data: list[Folder]
    next_cursor: str | None = Field(..., alias="nextCursor")
    """
    Pass as cursor for the next page of folders; null on the last page
    """


class TransformRunOutput(BaseModel):
    index: int
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | str
    asset: TransformRunOutputAsset | None
    error: Error | None
    warnings: list[TransformRunOutputWarning]
    """
    What the provider ignored, such as an unused reference; [] for nothing
    """
    draft: TransformRunOutputDraft | None
    """
    For a 480p Draft output, when it can be upscaled to a final with the same seed; null for any other output
    """


class TransformRun(BaseModel):
    id: str
    project_id: str = Field(..., alias="projectId")
    """
    The project that holds the outputs
    """
    kind: Literal["generation", "transform", "upload"] | str
    model: str | None
    model_version: str | None = Field(..., alias="modelVersion")
    status: Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"] | str
    """
    queued and running mean the run hasn't ended. On every other status, check each output: a cancelled or failed run can still hold succeeded outputs, which are kept and charged
    """
    outputs: list[TransformRunOutput]
    error: Error | None
    billing: TransformRunBilling
    created_by: Creator | None = Field(..., alias="createdBy")
    """
    Who made it; null when ZeroGen recorded no one
    """
    created_via: Literal["web", "agent", "mcp", "api"] | str | None = Field(..., alias="createdVia")
    """
    Where it was made: web (the ZeroGen app), agent (ZeroGen's Agent), mcp (an MCP client) or api (an API key or a signed-in app); null with createdBy
    """
    created_at: datetime = Field(..., alias="createdAt")
    started_at: datetime | None = Field(..., alias="startedAt")
    ended_at: datetime | None = Field(..., alias="endedAt")
    """
    When the run ended: set exactly when it has, whatever its status, and null while it runs. Stop waiting once it's set
    """
    request: TransformRunRequest | None
    """
    What the run was asked to make, in the create request's shape, with each input as the Library asset it used, so a create can send it again. A stored setting the public request has no field for is left out. null for a transform or an upload
    """
    web_url: str | None = Field(..., alias="webUrl")
    """
    Opens Generate's review of the run's first ready output in ZeroGen, on your organization's host, after sign-in. null until an output is ready, and for test keys. It can change until the run ends
    """
    reused: bool
    """
    True when this is your earlier run of the same recipe on this asset for the same destination, finished or in progress, so no new work started
    """
