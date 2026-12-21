# Changelog

## Unreleased

Recoverable uploads. `uploads.upload` works both with the API that completes
an upload at once and with the one that sends large files in parts and
completes them in the background, so code that calls it keeps working.

### Migrating from 0.8

Types change, and what `uploads.complete` can return.

| 0.8 | Unreleased |
| --- | --- |
| `Upload.upload`, an `UploadUpload` with `url` | an `UploadTarget`: an `UploadSingleTarget` with `url`, or an `UploadPartsTarget`. Check `isinstance(target, UploadSingleTarget)` before reading `url` |
| `Upload.status`, `upload_required` or `completed` | it can also be `processing` or `failed` |
| `uploads.complete(upload_id)` returning a completed upload | it can return `processing`; pass `wait`, or read it with `uploads.get` |

### Changes

- `uploads.upload` sends a file larger than 64 MiB in parts, four at once by
  default, set with `part_concurrency`, reading each from the file as it goes.
  A part retries what can pass, up to `max_retries`. A part refused with `403`,
  or about to start within 30 seconds of its link's expiry, gets a new link,
  for as long as each round stores a part. When completing reports
  `missingParts`, it sends them and completes again, up to three times.
- `upload` waits while the upload processes, reading it with `Prefer: wait=60`
  for as long as the API holds it. It raises `UploadFailedError`, a
  `ZeroGenError` with the upload's `error`, when the upload fails. Its
  `status` is the HTTP status of the response that reported the failure,
  usually 200.
- `uploads.resume(upload_id, file)` finishes an upload that stopped partway,
  within 24 hours: it sends only the missing parts, completes the upload and
  waits. It never declares. `upload` takes `on_created`, which gets the upload
  as soon as it's created, to keep its ID.
- `ZeroGen`'s `upload` and `resume` take `cancel`, a `threading.Event` that
  stops every part in flight at its next mebibyte and raises
  `UploadCancelledError`. With `AsyncZeroGen`, cancelling the task stops every
  part, and computing the file's SHA-256 stops too, a chunk at a time,
  instead of running on in a thread.
- `uploads.reissue_target` signs a pending upload's target again, for only the
  parts still missing. `uploads.complete` and `uploads.get` take `wait`.
- Against an API without recoverable uploads, `complete` answers completed at
  once. A target that expires, or that storage refuses, raises a
  `ZeroGenError` saying the API can't sign a new one, with storage's status
  and code, caused by storage's error.
- A PUT to storage waits up to `timeout`, 120 seconds by default, on each
  step, where 0.8 waited without limit, so a stalled part is retried.
  Completing inside `upload` waits up to 900 seconds on each step, since an
  API without asynchronous completion completes a large file in one request.
- Uploads work with a stored sign-in and `organization` as with an API key,
  and neither credential goes to storage.
- When the API leaves an upload where `upload` can't take it further, at a
  status this version doesn't know, completed without an asset, or with targets
  that keep expiring before a part can start, it raises a `ZeroGenError`
  where 0.8 raised `RuntimeError`. Its code is `unexpected_response`,
  `retryable` is False, and its status and headers are the API's last
  response's.
- Comments carry their `annotations`, the drawings on the asset.
  `assets.download_comment_annotation` downloads one's picture,
  `assets.download_comment_annotation_to` saves it into a directory, and
  `assets.get_comment_annotation_download` reads its signed link.
- Comments carry `shotgrid`, with the author's name, when they mirror a
  ShotGrid Note. `created_by` is None on those.
- A download to a path, with `assets.download`,
  `assets.download_comment_annotation` or `runs.download_output`, replaces a
  file already there only once the whole download arrives. One that failed
  partway used to delete that file. It now needs permission to create a file in
  the path's directory.
- Types: `Upload.error`, `UploadTarget`, `UploadSingleTarget`,
  `UploadPartsTarget`, `UploadPart`, `UploadFailedError` and
  `UploadCancelledError`.

## 0.8.0

This release follows the API as of December 18. Two changes can break code
written for 0.7.0: `clips.lookup_versions` returns a page, and a finished
upload's `status` is `completed`.

- `clips.create` makes a Story clip whose version 1 holds a ready Library
  image or video from the same project. Its retries reuse one
  `Idempotency-Key`, so they never make a second clip.
- `clips.lookup_versions` also finds the versions that hold up to 100 assets,
  with `asset_id`, `project_id`, `limit` and `cursor`. It now returns a
  `Page[ClipVersion]` (`AsyncPaginator[ClipVersion]` on `AsyncZeroGen`) for
  version IDs too: `data` and `next_cursor` read as before, and iterating it
  follows `next_cursor`, but pydantic methods such as `model_dump` are gone.
  Versions carry `clip_name`.
- `clips.update` sets a clip's work `status`.
- Skills: `skills.create`, `edit`, `get_files`, `publish`, `archive` and
  `restore`. A write returns a `SkillWrite`: the saved `skill`, or with
  `status` 202 the `review` an admin approves. `SkillDetail` carries `files`.
- `uploads.upload` returns `status == "completed"`, the API's new name for a
  finished upload. It returns a `CompletedUpload`; `ReadyUpload` stays as a
  deprecated alias.
- `models.list` takes the `music` and `soundEffect` capabilities, and models
  carry the `text-to-music` and `text-to-sound-effect` operations.
- A test key reaches the API sandbox's sample Story.
- Signed download and preview URLs work for 11 hours instead of 5 minutes.

## 0.7.0

- Comments: `assets.comments`, `assets.add_comment` and
  `assets.update_comment` list an asset's comments and replies, add one, and
  resolve or reopen one. `clips.comments` lists the comments written from a
  Story clip.
- `clips.update` renames a Story clip or rewrites its description.
- `clips.lookup_versions` reads up to 100 Story versions by ID, each with its
  `clip_id`, `sha256` and `size_bytes`.
- Assets carry their file's `sha256`, or `None` where ZeroGen recorded none.
- Naming preset fields take `folderFullPath`, `folderSeparator` and
  `versionScope`.
- The types take the API's newest model operations, such as `upscale-image`
  and `upscale-video`.

## 0.6.1

- Sign in with ZeroGen works against production without a client ID:
  `zerogen login` and `login` use ZeroGen's own SDK app, live or with
  `test=True` (`--test`). An app that shows the code itself still passes its
  own `client_id`.

## 0.6.0

This release follows the API's one name for each idea, and breaks code
written for 0.5: the API took the new names without aliases, so 0.5's uploads
and run reads fail against it, and 0.6 can't read an older deployment of the
API. It also adds Sign in with ZeroGen and Story clips.

### Migrating from 0.5

Request bodies keep the API's own field names; responses use snake_case.

| 0.5 | 0.6 |
| --- | --- |
| A run input's and a declaration source's `"asset"` | `"assetId"` |
| A quote input's `asset` | `asset_id` |
| `Run.finished_at` | `ended_at` |
| `uploads.upload(file, content_type=...)` and `"contentType"` | `mime_type=...` and `"mimeType"` |
| `ReadyUpload.asset_id` and `Upload.asset_id` | `input_asset_id` |
| A declaration's role `"initial-frame"` | `"start-frame"` |
| `assets.declare` returning an `AssetDeclaration` | it returns the `Asset` |
| `assets.search(favorite=False)` sent no filter | it lists only assets that aren't favorites |
| `models.list(audio=False)` sent no filter | it lists only video models that can't generate audio |
| `assets.delete` returning `asset_id` and `project_id` | `id` |
| `LineageAsset.asset_id` and `deleted` | `id` and `deleted_at` |
| `AssetFolder.folder_id` | `id` |
| `folders.delete(folder_id, assets="trash")` | `assets="delete"` |
| `FolderDelete`'s `folder_id`, `event_id` and `undo_until` | `id`, `deleted_at` and `restorable_until_at`, 30 days later |
| `folders.restore({"eventId": ...})`, returning a `FolderRestore` | `folders.restore(folder_id)`, returning the `Folder` |
| An attachment's `attachment_id`, `bytes` and `saved_at` | `id`, `size_bytes` and `updated_at` |
| An attachment version's `saved_by` | `updated_by`, `updated_via` and `updated_via_client` |
| `attachments.create`, `revise` and `restore` returning a receipt with `outcome` | they return the `Attachment` |
| `attachments.delete` returning `outcome`, `project_id` and `version` | `id` and `deleted_at` |
| `attachments.versions` pages of `AttachmentVersions` | `AttachmentVersionList` |
| `Label.archived` | `archived_at`, None while active |
| `labels.list(include_archived=True)`, listing both kinds | `labels.list(archived=True)`, listing only archived labels |
| A bucket file's `type` and `content_type` | `kind` and `mime_type` |
| `export_asset(bucket_connection_id, {"folder": ...})` | `{"destinationPath": ...}` |

### Changes

- Sign in with ZeroGen: `zerogen login` and `zerogen logout`, and `login`,
  `logout` and `start_login` from Python, sign a person in through a browser
  with a device code. A client with no API key and no `ZEROGEN_API_KEY` uses
  the stored sign-in, and `token_store` names another store. `LoginError`
  reports a refused, expired or ended sign-in.
- The `organization` option sends `ZeroGen-Organization`, to act in another
  organization a sign-in reaches.
- `me()` returns `app` for a signed-in app, with `api_key` then None, and
  `organizations`, every organization the credential can act in.
- `pip install "zerogen[keyring]"` keeps the sign-in in the operating system's
  keychain.
- Story clips: `clips.list`, `get` and `versions` read a project's clips and
  their versions, and `clips.attach_version` adds a ready Library image or
  video as a clip's newest version, with the `story:read` and `story:edit`
  scopes.
- `assets.search` takes `deleted=True` for assets in Recently deleted, and
  each asset has `deleted_at`.
- `me().user` has the person's `name`.
- Fields the API used to leave out are now present: a run output's `warnings`
  and `draft`, a run's `hold`, an upload's `folder`, an asset's `declared`
  and `attachment_count`, a label's `asset_count`, and an error's `param` and
  `details`, as empty, zero or None.
- Types from the current API, including new models.

## 0.5.0

This release follows the API's new attachment contract, and breaks attachment
code written for 0.4. Nothing else changes for existing code. It also adds
customer buckets. Its attachment
models need the fields the API added for this release, so 0.4's
`attachments.list` and `attachments.versions` can't read the new API, and
0.5 can't read an older deployment of it.

- `attachments.create` needs a `description`: one line saying what the
  attachment holds and when to read it. Lists and `get` return it.
- An attachment's and a version's `characters` is now `bytes`, the text's size
  in UTF-8 bytes. The text holds up to 64 KiB, up from 8,000 characters.
- Attachments on assets: `attachments.create` takes `assetId`,
  `attachments.list` takes `asset_id`, and a parent's `kind` can be
  `"asset"`.
- `attachments.revise` can change the `title` and the `description` as well
  as the `body`; a field left out keeps its value.
- `projects.get`, `folders.get` and `assets.get` return the resource's own
  `attachments` as `AttachmentSummary` items, without their text. Lists of
  folders and assets carry `attachment_count`. Both appear only where
  attachments are enabled.
- Buckets: `bucket_connections.list`, `files`, `import_files` and
  `export_asset` browse the organization's connected Google Cloud Storage,
  Amazon S3 and Cloudflare R2 buckets, import files into the Library, and
  export assets to them, with the `external:import` and `external:export`
  scopes.
- `runs.create` takes `layers`, for image-to-layers models.
- A video's preview `video_url` is the whole video with sound, no longer a
  silent six-second clip.
- Types from the current API, including new models.

## 0.4.0

This release breaks compatibility with 0.3, for the API's reshaped Library and
runs. Library writes take the resource's ID alone, every list pages, and lineage
splits into sources and uses. [Migrating from 0.3](#migrating-from-03) lists
each change and what replaces it. Its models need the fields the API added for
this release, such as a run's `endedAt`, `kind` and `request`, so it can't read
an older deployment of the API.

- Waits end on the run's `ended_at`, which the API sets exactly when a run ends,
  whatever its status, so a status added later can't keep `wait_for`,
  `create_and_wait` or `transform_and_wait` waiting. `has_ended` checks
  `ended_at` too.
- Runs have `kind`, `ended_at` and `request`, what the run was asked to make in
  the create request's shape. `runs.list` lists every member's runs and takes
  `created_by`, `status`, `created_after` and `created_before`, up to 100 a page.
- `runs.get_output_download`, `runs.download_output` and
  `runs.download_output_to` download a run's output with only `runs:read`.
- `runs.quote` returns `inputs`, the assets a create would use. A quote needs
  `models:read`, not `runs:create`.
- `ZeroGenError.reason` is a `rate_limited` or `permission_denied` error's
  `details.reason`, typed as `ErrorReason`, the known reasons or any string.
- Transforms: `assets.transform` and `assets.transform_and_wait` make a free
  Derived copy of an asset from a recipe, typed as `TransformRecipe` and its
  forms `FrameRecipe`, `ImageRecipe`, `VideoRecipe` and `AudioRecipe`.
  `luts.list` lists the LUTs a recipe can name, each a `Lut`.
- `assets.delete` and `assets.restore` move an asset to Recently deleted and
  back.
- `attachments`: `list`, `get`, `create`, `revise`, `delete`, `restore` and
  `versions` for versioned text on projects, folders and Story clips.
- `projects.get`, `folders.get` and `labels.get` read one by ID, and
  `naming_presets.create` saves a preset.
- `runs.create` takes `continuation` for Nano Banana edits.
- Every `PATCH` sends an `Idempotency-Key`, as `POST` and `DELETE` do.
- An error from storage quotes only the storage error's code and message, never
  the rest of its body, which can echo the signed link.
- `uploads.upload` raises a `permission_denied` from declaring an identical file
  unless its `reason` is `not_creator`, such as a missing scope, instead of
  reporting the declaration as not recorded.

### Migrating from 0.3

| 0.3 | 0.4 |
| --- | --- |
| `assets.lineage(asset_id)`, a `Lineage` | `assets.sources(asset_id)` and `assets.uses(asset_id)`, lists of `LineageAsset`. Each item's `edges` replace `Lineage.edges`, and `more_uses` and `truncated` are gone. |
| `assets.folders(asset_id)`, an `AssetFolders` | A list of `AssetFolder`, each with `folder_id` and `path`. Iterate it, or read `.data` for one page. |
| `assets.update(project_id, asset_id, body)`, an `AssetChange` | `assets.update(asset_id, body)`, the `AssetDetail` as `assets.get` reads it. |
| `folders.create(project_id, body)` | `folders.create(body)`, with `projectId` in the body. |
| `folders.update(project_id, folder_id, body)` | `folders.update(folder_id, body)`. |
| `folders.delete(project_id, folder_id, assets=...)` | `folders.delete(folder_id, assets=...)`. |
| `folders.restore(project_id, body)` | `folders.restore(body)`. |
| `folders.add_assets`, `move_assets` and `remove_assets(project_id, folder_id, body)`, a `FolderAssetsChange` | `(folder_id, body)`, an `AssetBatchChange` with `updated_asset_ids` and `skipped_asset_ids`, and no `folder_id`. |
| `labels.add_assets` and `remove_assets(project_id, label_id, body)`, a `LabelAssetsChange` | `(label_id, body)`, an `AssetBatchChange`, for up to 100 assets in any project. `asset_ids` and `assigned` are now `updated_asset_ids` and `skipped_asset_ids`. |
| `labels.update` replaced the name, description and color, so it needed all three | It changes only the fields you send. |
| `FolderAssetsRequest` and `LabelAssetsRequest` | `AssetBatchRequest`. |
| `AssetChange`, `AssetFolders`, `AssetFoldersFolder`, `FolderAssetsChange`, `LabelAssetsChange`, `Lineage`, `LineageEdge` and `LineageTruncated` | Removed with the endpoints that returned them; see above. |
| `runs.list` listed the API key owner's runs | It lists every member's. For your own, pass `created_by=zerogen.me().user.id`. |
| `projects.list` returned every project in one page | It pages, 50 a page by default. Iterating it still reads every project; `.data` holds one page. |
| `has_ended` and waits read a run's `status` | They read `ended_at`. |
| A storage error's message quoted up to 200 characters of its body | It quotes only the storage error's code and message. |
| `uploads.upload` reported any `permission_denied` from declaring an identical file as `declaration_recorded=False` | Only one whose `reason` is `not_creator`; any other raises. |

## 0.3.0

This release breaks compatibility with 0.2: `assets.download` returns a
`Download` instead of the file's bytes, which are now its `content`. Its models
also need the fields the API has added since 0.2.1, such as `createdBy` and
`declared`, so it can't read an older deployment of the API.

- Declared provenance. `uploads.upload` takes a `declaration` of what the file
  was made from and with: `tool`, and any of `sources`, `prompt`, `workflow`,
  `externalRef` and `occurredAt`. With it, `naming` names the new asset with a
  naming preset. When the project already has the file, `upload` declares
  that asset instead, if it has no declaration and you uploaded it, and
  `declaration_recorded` says whether ZeroGen recorded yours.
- `assets.declare` declares an upload that became ready without a
  declaration, once.
- Assets have `declared`, the declaration as the uploader made it, and
  `assets.get(..., include_workflow=True)` reads its `workflow`. Lineage edges
  have `declared`, and uploads have `run_id`, the run that recorded the
  declaration sent with them.
- Downloads return the file's `filename`, `mime_type` and `size_bytes`.
  `assets.download` returns a `Download`, with the bytes in `content`, or a
  `DownloadInfo` when it streams the file into a path or file object.
- `assets.download_to` saves an asset's file in a directory, under a name made
  from its filename with no path separators or characters that Windows
  refuses. It adds a number, as in `lighthouse (1).png`, rather than overwrite
  a file, and returns a `SavedDownload` with the `path`.
- `runs.wait_for` takes `poll`, the seconds each read may wait for the run to
  end, and `on_update`, which gets the run after each read. On `ZeroGen`, it
  also takes `cancel`, a `threading.Event` that stops the wait at once by
  raising `WaitCancelledError`.
- `ZeroGen` and `AsyncZeroGen` take `user_agent`, your app's name and version,
  which the `User-Agent` header names before the library's own, as in
  `zerogen-nodes/0.1 zerogen-python/0.3.0`.
- `folders.ensure_path` returns the folder at a path such as `"SH010/anim"`,
  creating each folder on the way that isn't there yet. It reuses a folder of
  the same name under the same parent, so clients saving into one path at once
  share its folders. Pass a list of names when a name contains `/`.
- `folders.create` takes `reuseExisting`: with `True`, a folder of that name
  already under the parent is returned instead of a second one.
- `runs.create` takes `seed` for models that accept one, `labelIds` to label
  every output as it lands, and `upscaleDraft` to upscale a 480p Draft output to
  its final.
- Assets and runs have `created_by` and `created_via`, who made them and where,
  and `web_url`, which opens them in ZeroGen. `assets.search` takes `created_by`.
- `folders.delete` deletes a folder and its subfolders, with `assets` set to
  `"keep"` or `"trash"`, and `folders.restore` undoes that within an hour. A
  `DELETE` sends an `Idempotency-Key`, as a `POST` does.

## 0.2.1

- Asset previews. Each asset from `assets.search` and `assets.get`, and each
  run output's `asset`, has a `preview`: an `AssetPreview` with `image96_url`,
  `image512_url`, `video_url` and `expires_at`, or `None` until the previews
  are made. The URLs are signed: load them without your API key, and read the
  page, asset or run again after `expires_at`. 0.2.0 receives the same field
  as an untyped extra.
- When storage answers with an error whose body fails to read, the client now
  closes the response, so an `http_client` whose transport frees resources on
  close no longer leaks them.

## 0.2.0

This release breaks compatibility with 0.1.0.

- Generations are now runs, as in the API: `zerogen.generations` is now
  `zerogen.runs`, with the same methods, and calls `/v1/runs`. `Generation`,
  `GenerationList` and `CreateGenerationRequest` are now `Run`, `RunList` and
  `CreateRunRequest`, and Library assets name their run in `run_id`.
- The Library: `projects.list`; `assets.search`, `get`, `lineage`, `folders`
  and `update`; `folders.list`, `create`, `update`, `add_assets`,
  `move_assets` and `remove_assets`; `labels.list`, `create`, `update`,
  `archive`, `restore`, `add_assets` and `remove_assets`;
  `naming_presets.list`; and `skills.list` and `get`.
- Downloads: `assets.get_download` reads a signed link to an asset's original
  file, and `assets.download` fetches the file as bytes or into a path or file
  object. It reads a new link for each call and again when storage refuses an
  expired one, and never sends your API key or headers to storage.
- Speech models: `models.list` takes `capability="speech"`, and a run takes a
  `voice`.
- Requests to storage, for uploads too, now carry only the headers storage
  needs, and none of the `http_client`'s headers, cookies or auth. httpx's
  request log leaves out their signed query.
- The client no longer follows redirects, even with an `http_client` that does.
  A redirect raises a `ZeroGenError` with its status.

## 0.1.0

The first release: synchronous and asynchronous clients for every `/v1`
endpoint, typed from the API's OpenAPI document, with retries, automatic
idempotency keys, `create_and_wait`, paginated lists, and file uploads.
