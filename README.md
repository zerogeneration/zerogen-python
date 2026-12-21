# ZeroGen Python library

The official Python client for the [ZeroGen API](https://docs.zerogen.com). It
runs on Python 3.10 or later, has a synchronous and an asynchronous client, and
is built on [httpx](https://www.python-httpx.org) and
[pydantic](https://docs.pydantic.dev).

```bash
pip install zerogen
```

The ZeroGen API refuses requests from browsers, so keep your API key on your
server. Upgrading from 0.5? See [the migration notes](CHANGELOG.md#migrating-from-05).

## Usage

Create an API key in ZeroGen under **Settings → API keys**, and set it as
`ZEROGEN_API_KEY`.

```python
import os

from zerogen import ZeroGen

zerogen = ZeroGen()  # Reads ZEROGEN_API_KEY.

run = zerogen.runs.create_and_wait(
    {"model": "openai/gpt-image-2/generate", "prompt": "A lighthouse at dawn"}
)

os.makedirs("downloads", exist_ok=True)
for output in run.outputs:
    if output.asset:
        print(output.asset.id, output.asset.mime_type)
        zerogen.runs.download_output_to(run.id, output.asset.id, "downloads")
```

`create_and_wait` starts a run and returns it when it ends. A run that fails
returns too, so check its `status`, and each output's: a failed or cancelled run
can still hold succeeded outputs. Each output's asset is in your organization's
Library, in the run's project: your team can open it in ZeroGen, you can
[download it](#downloads), and you can send its ID as an input to a later run.
To start a run without waiting, use `create`, then `get` or `wait_for` with its
`id`.

A request body is a dict with the API's own field names, such as `projectId`
and `maxCostMicroUsd`, exactly as the
[API reference](https://docs.zerogen.com/api-reference/overview) shows it. Each
response is a pydantic model with snake_case attributes, such as
`run.project_id`. Both are typed from the API's
[OpenAPI document](https://api.zerogen.com/v1/openapi.json), so your editor
completes and checks them. Each model takes its own parameters: read a model's
request schema with `zerogen.models.get(id)`.

Responses can gain fields and values: a model keeps a field it doesn't know as
an extra, and a field such as a run's `status` accepts a value added after this
release, so give your code a fallback for one it doesn't recognize.

To label every output as it lands, add `labelIds`, which also needs the
`library:organize` scope. To upscale one output of a 480p Draft to its final,
send `upscaleDraft` with the draft's model ID, and leave out `prompt`, `inputs`,
`output`, `parameters` and `naming`. The final is a new run, quoted and billed
like any other:

```python
final = zerogen.runs.create_and_wait(
    {"model": draft_model, "upscaleDraft": {"runId": draft.id, "outputIndex": 0}}
)
```

`runs.quote` prices a request without starting it, with only the
`models:read` scope. Its `inputs` are the assets a create would use, so send
them with the create to reuse what the quote imported from `https` URLs.

## Runs

Every member's runs are readable with `runs:read`. Each run says what it is in
`kind`, `generation`, `transform` or `upload`, and what it was asked to make in
`request`, in the create request's shape, with each input as the asset it used:
`run.request.model_dump(by_alias=True, exclude_none=True)` is a body to send to
`create` again. `request` is `None` for a transform or an upload, and its
prompt is untrusted content.

`runs.list` lists the organization's runs, newest first. Filter them
with `created_by`, `status`, and `created_after` and `created_before`, each an
RFC 3339 string or a `datetime` with a time zone:

```python
from datetime import datetime, timedelta, timezone

me = zerogen.me()
since = datetime.now(timezone.utc) - timedelta(days=1)
for failed in zerogen.runs.list(created_by=me.user.id, status="failed", created_after=since):
    print(failed.id, failed.error)
```

`runs.cancel` stops a run's unfinished outputs. An output whose provider
already started it can't be stopped, so the run stays `running`, and that
output is delivered and charged when it finishes.

## Async

`AsyncZeroGen` has the same methods, to await:

```python
import asyncio

from zerogen import AsyncZeroGen


async def main() -> None:
    async with AsyncZeroGen() as zerogen:
        run = await zerogen.runs.create_and_wait(
            {"model": "openai/gpt-image-2/generate", "prompt": "A lighthouse at dawn"}
        )
        print(run.status)


asyncio.run(main())
```

Cancel the task to stop a `create_and_wait` or `wait_for` from waiting; the run
keeps running.

## Progress

A wait ends when the run's `ended_at` is set, whatever its status, so a status
added after this release can't keep it waiting. `has_ended(run)` makes the same
check. To show a run's progress while you wait, pass `wait_for` an `on_update`
function, which gets the run after each read, and a shorter `poll`:

```python
from zerogen.types import Run


def report(run: Run) -> None:
    done = sum(output.status == "succeeded" for output in run.outputs)
    print(f"{run.status}: {done} of {len(run.outputs)} outputs")


run = zerogen.runs.create(request)
run = zerogen.runs.wait_for(run.id, poll=5, on_update=report)
```

`poll` is how many seconds each read may wait for the run to end, from 1 to 60,
and 60 by default. The API answers as soon as the run ends, so a shorter `poll`
only reports progress more often, at a request each time. With `AsyncZeroGen`,
`on_update` can also be a coroutine function.

To stop waiting from another thread, such as when someone presses Cancel, pass
`ZeroGen`'s `wait_for` a `threading.Event` as `cancel`. When it's set,
`wait_for` raises `WaitCancelledError` at once, even partway through a read.
With `AsyncZeroGen`, cancel the task instead. Either way, the run keeps
running; to stop it, call `runs.cancel`.

## Inputs

Give a run an input by asset ID or by `https` URL. To upload a file, use
`uploads.upload`, which returns when the upload completes:

```python
upload = zerogen.uploads.upload("storyboard.png")

run = zerogen.runs.create_and_wait(
    {
        "model": "openai/gpt-image-2/edit",
        "prompt": "Turn the sky into a sunset",
        "inputs": [{"role": "source", "assetId": upload.input_asset_id}],
    }
)
```

`upload` takes a path, the file's `bytes`, or a binary file object that can
seek. It takes the media type from the filename's extension, or from
`mime_type`. It sends the file's SHA-256 digest, so a file the project
already has is reused instead of uploaded again.

## Large uploads

`upload` sends a file larger than 64 MiB in parts of 64 MiB, four at once by
default, reading each from the file as it goes rather than loading the file into
memory. Its parts go to storage without your API key or sign-in. It recovers on
its own:

- A part retries connection errors and storage errors that can pass, up to
  `max_retries`.
- When storage refuses a part with `403`, or its link is within 30 seconds of
  expiring, it asks for a new link for the parts still missing. It keeps asking
  while each round stores a part, and gives up after three rounds that store
  none.
- When completing reports missing parts, it sends them and completes again, up
  to three times.
- Once the bytes are stored, ZeroGen processes them into an asset, which takes
  about two minutes for 5 GiB. `upload` waits until the upload completes, and
  raises `UploadFailedError`, a `ZeroGenError` with the upload's `error`, if it
  fails. A failed upload can't be completed again, so upload the file again.

An upload stays open for 24 hours. To finish one after your process stops
partway, keep its ID from `on_created`, then send the rest with `resume`:

```python
upload = zerogen.uploads.upload(
    "cut.mov",
    part_concurrency=8,
    on_created=lambda created: save_upload_id(created.id),
)

# After a crash, with the same file:
upload = zerogen.uploads.resume(saved_upload_id, "cut.mov")
```

`resume` sends only the parts the upload is missing, then completes it and
waits. It doesn't declare provenance: send the declaration when you create the
upload.

To stop an upload with `AsyncZeroGen`, cancel its task: every part in flight
stops with it, and no thread is left running. With `ZeroGen`, pass a
`threading.Event` as `cancel`. When it's set, `upload` and `resume` stop each
part in flight at its next mebibyte and raise `UploadCancelledError` with the
`upload_id` to resume. Each part waits on each step of its transfer for up to
`timeout`, 120 seconds by default.

For your own flow, `uploads.create`, `reissue_target`,
`complete(upload_id, wait=...)` and `get(upload_id, wait=...)` are the API's own
steps. `reissue_target` returns a target for only the parts still missing: an
`UploadSingleTarget` or an `UploadPartsTarget` of `UploadPart` items, together
`UploadTarget`.

## Transforms

A transform makes a free Derived copy of an asset from a recipe: a frame from a
video, a trimmed, faster, reversed or silent clip, a turn, flip or crop, a LUT
grade or color correction, a smaller size, another format, or audio of a
video's sound. It needs the `runs:create` and `runs:read` scopes, because it
returns a run, whose output's asset is the copy:

```python
copy = zerogen.assets.transform_and_wait(
    video.id, {"recipe": {"trim": {"startSeconds": 2, "endSeconds": 8}, "removeAudio": True}}
)
clip = copy.outputs[0].asset
```

A recipe has one form, chosen by the source: `FrameRecipe`, `ImageRecipe`,
`VideoRecipe` or `AudioRecipe`, together `TransformRecipe`. For each step, see
[Transforms](https://docs.zerogen.com/developers/transforms). `transform` starts
one without waiting. Your earlier run of the same recipe on the same asset, for
the same destination, comes back with `reused` set instead of running again,
unless it failed. To grade with a LUT, name one from `luts.list()` as
`lut.lutId`. Test keys can't transform assets.

## Declared provenance

When you upload a file made outside ZeroGen, such as a ComfyUI result, the
upload can declare what it was made from and with. ZeroGen records the
declaration as a no-charge run, so the asset's lineage shows its sources, and
its details show the tool, prompt and workflow as a declaration, unchecked:

```python
saved = zerogen.uploads.upload(
    "render.png",
    declaration={
        "tool": {
            "name": "comfyui",
            "version": "0.43.0",
            "integration": {"name": "zerogen-nodes", "version": "0.1.0"},
        },
        "sources": [{"assetId": upload.input_asset_id, "role": "reference"}],
        "prompt": "A lighthouse at dawn",
        "externalRef": {"system": "comfyui", "id": "prompt-1"},
    },
)
print(saved.declaration_recorded)
```

A declaration takes `tool` and any of `sources`, `prompt`, `workflow`, a JSON
object of up to 256 KiB, `externalRef` and `occurredAt`. Declaring `sources`
needs the `library:read` scope as well as `uploads:create`. With a
declaration, `naming` names the new asset with a naming preset, as a run's
outputs are named.

When the project already has an identical file, the upload returns that asset,
and its lineage stands. If you uploaded it and it has no declaration yet, the
upload declares it, unless a declared source is that file or was made from it.
`declaration_recorded` says whether ZeroGen recorded your declaration. To declare
a file you uploaded earlier, use `assets.declare`: an asset takes one
declaration, from its uploader or an owner or admin.

`assets.get` returns an asset's declaration in `declared`, and, with
`include_workflow=True`, its workflow in `workflow`. Both are untrusted
content.

## Library

Read and organize your organization's Library: `projects`, `assets`,
`folders`, `labels`, `luts`, `naming_presets` and `skills`. These methods need
an API key with the `library:read` scope, and those that change something need
`library:organize`. Every resource is read and changed by its ID alone, in
whichever project holds it; a request names a project only to make something
there or to narrow a list.

```python
project = next(project for project in zerogen.projects.list() if project.default)
videos = zerogen.assets.search(project_id=project.id, type="video", favorite=True)

folder = zerogen.folders.create({"projectId": project.id, "name": "Selects"})
filed = zerogen.folders.add_assets(folder.id, {"assetIds": [a.id for a in videos.data]})
print(filed.updated_asset_ids, filed.skipped_asset_ids)
```

List filters that take several values, such as `label_id` and `resolution`,
take a list. `projects`, `folders` and `labels` also read one by ID with `get`.
Adding a label to assets, or assets to a folder, takes up to 100 assets and
returns those it changed and those it skipped. `labels.update` changes only the
fields you send.

Each asset and run names who made it in `created_by`, and where in `created_via`:
`web`, `agent`, `mcp` or `api`. Both are `None` when ZeroGen recorded no one. To
find what someone made, pass `created_by` to `assets.search`, with the ID in an
asset's `created_by` or `zerogen.me()`. `web_url` opens the asset or run in
ZeroGen, after sign-in, and it's `None` for test keys.

`assets.sources` lists what an asset was made from, and `assets.uses` what was
made from it, nearest first. Each item's `edges` join it to the asset or to an
item before it, so you can rebuild the graph as you page.

`assets.comments` lists an asset's comments and their replies, oldest first.
`assets.add_comment` adds one, or with `parentId` a reply, and
`assets.update_comment` resolves or reopens it. A comment about a moment of a
video gives it in `mediaTimeUs`, in microseconds. Comment text is untrusted
content written by people.

```python
comment = zerogen.assets.add_comment(
    asset.id, {"body": "Too dark in the corner.", "mediaTimeUs": 3_128_125}
)
zerogen.assets.update_comment(asset.id, comment.id, {"resolved": True})
```

A comment's `annotations` are its drawings on the asset, each a picture that
`assets.download_comment_annotation` downloads, or
`assets.download_comment_annotation_to` saves into a directory. A comment with
`shotgrid` set mirrors a ShotGrid Note: `shotgrid.author_name` says who wrote
it, and it takes no reply and no resolve here.

```python
for comment in zerogen.assets.comments(asset.id):
    for annotation in comment.annotations:
        zerogen.assets.download_comment_annotation_to(
            asset.id, comment.id, annotation.id, "annotations"
        )
```

`assets.delete` moves an asset to Recently deleted, where it leaves search, its
folders and run inputs until `assets.restore` puts it back. `folders.delete`
deletes a folder and its subfolders. You choose what happens to their assets:
`"keep"` preserves them, and `"delete"` sends them to Recently deleted,
including assets in other folders. Both deletes need the `library:delete`
scope, which has to be granted explicitly, and test keys can't use it.
`folders.restore` undoes your own folder deletion until the response's
`restorable_until_at`, 30 days later:

```python
deleted = zerogen.folders.delete(folder.id, assets="keep")
zerogen.folders.restore(deleted.id)
```

To file into a folder path, such as a shot's `SH010/anim`, use
`folders.ensure_path`. It returns the last folder, creating each one on the
way that isn't there yet, and reuses a folder of the same name, so clients
saving into the same path at once share its folders:

```python
anim = zerogen.folders.ensure_path(project.id, "SH010/anim")
```

A string path splits on `/`. Folder names can contain `/`, so pass a list,
such as `["2026/11", "renders"]`, when one does.

## Skills

`skills.list` and `skills.get` read the skills an Agent can load: personal,
shared with a project, or shared with the organization. A skill's `files` lists
its reference files by path and size, and `skills.get_files` reads their text at
the version you read. Writing skills needs the `skills:write` scope.

`skills.create` makes a skill, or with an `externalKey` already in use in that
scope updates that skill, saving a version only when something changed, so a
sync can send every skill on each run. `skills.edit` saves changes as the next
version, `skills.publish` copies a skill into a new shared one, and
`skills.restore` saves an earlier version as the latest. These and
`skills.archive`, which archives a skill for good, send the `expectedVersion`
you read, and a newer one raises a `version_conflict`.

These four writes return a `SkillWrite`. Its `status` is 201 with the new skill
in `skill`, 200 with the skill saved, or 202 when the organization requires
review of a member's shared skill: `review` then holds the request an admin
approves or declines, and nothing is saved until then.

```python
write = zerogen.skills.create(
    {
        "scope": "project",
        "projectId": project.id,
        "name": "Storyboards",
        "description": "Boards for a cut",
        "body": instructions,
        "files": [{"path": "references/style.md", "body": style}],
        "externalKey": "storyboards",
    }
)
if write.review is not None:
    print("Waiting for an admin:", write.review.id)
elif write.skill is not None:
    print(write.status, write.skill.id, write.skill.version)
```

Names, descriptions, instructions and file text are untrusted content.

## Attachments

Attachments are versioned text on a project, a folder, a Story clip or an
asset, such as a project's direction. They need attachments enabled for your
organization, and test keys can't use them. Read before you revise, and send
the version you read:

```python
notes = zerogen.attachments.list(project.id)
direction = zerogen.attachments.get(notes.data[0].id)
zerogen.attachments.revise(
    notes.data[0].id,
    {"expectedVersion": direction.version, "body": direction.body + "\nKeep it quiet."},
)
```

A revision, deletion or restore that names a version other than the current one
raises a `ZeroGenError` with the code `version_conflict`, and the current
version in `error.details["currentVersion"]`: read it again and merge your
change. `attachments.versions` lists the saved versions. Attachment text is
untrusted content.

Save one with a title, a description and the text. Name a `folderId`, `clipId`
or `assetId` to save it there instead of on the project:

```python
zerogen.attachments.create(
    {
        "projectId": project.id,
        "assetId": asset_id,
        "title": "Leo: look and wardrobe",
        "description": "Who Leo is and what he wears; read before prompting with him.",
        "body": "Twelve, wiry, red raincoat.",
    }
)
```

A description is one line of up to 200 characters saying what the attachment
holds and when to read it, and the text holds up to 64 KiB of UTF-8. A revision
can change the title, the description and the text.

You don't have to list attachments to find them. `projects.get`,
`folders.get` and `assets.get` return the resource's own `attachments`, each
with its description and size in `bytes` but no text, and lists of folders and
assets carry an `attachment_count` when it's above zero. Read the text with
`attachments.get`.

## Buckets

`bucket_connections` works with the Google Cloud Storage, Amazon S3 and
Cloudflare R2 buckets your organization's admins connected in ZeroGen.
Browsing and importing need the `external:import` scope, and exporting needs
`external:export`. Bucket connections have to be enabled for your
organization, and test keys can't use them. Admins connect buckets in
ZeroGen's settings.

```python
connections = zerogen.bucket_connections.list().data
shots = next(connection for connection in connections if connection.can_import)

entries = zerogen.bucket_connections.files(shots.id, path="SH010/").data
paths = [e.path for e in entries if e.kind == "file" and e.cannot_import is None][:10]

result = zerogen.bucket_connections.import_files(
    shots.id, {"projectId": project.id, "paths": paths}
)
for file in result.files:
    print(file.path, file.status, file.asset_id)
```

An import copies up to 10 files and reports each path's `status`:
`"imported"`, `"exists"` when the project already holds those bytes,
`"failed"`, or `"not_started"` when the request ran out of time, so send those
paths again. `export_asset(bucket_connection_id, {"assetId": ...,
"destinationPath": ...})` writes one asset into a folder of the bucket. It never overwrites or deletes: a
file already at that path comes back as `"exists"`. Neither costs anything in
ZeroGen, but reading or writing a bucket can cost its owner a transfer or
retrieval fee.

## Story clips

`clips` reads a project's Story clips and their versions, creates a clip from a
Library image or video, and attaches one as a clip's newest version. Reads need
the `story:read` scope, and reading a clip or its versions also needs
`library:read`; creating and attaching need `story:edit`. Story has to be
enabled for your organization. A test key reaches only the API sandbox's
sample Story. Every 7 days, ZeroGen replaces the sample and removes the clips
test keys created.

```python
for clip in zerogen.clips.list(project.id):
    versions = zerogen.clips.versions(clip.id).data
    ready = next((v for v in versions if v.state == "ready"), None)
    if ready is not None:
        print(clip.name, "is at version", ready.number)

zerogen.clips.attach_version(clip.id, {"assetId": upload.input_asset_id})
```

Attaching an asset doesn't pick it to play anywhere. An asset already among
the clip's versions returns that version.

`clips.create` makes a clip whose version 1 holds a ready image or video from
the same project, both at once, so a refused file makes no clip. The call's
retries reuse its `Idempotency-Key`; pass your own `idempotency_key` and a
retry after a crash answers the same clip and version instead of making a
second clip.

```python
created = zerogen.clips.create(
    {"projectId": project.id, "name": "SH010 Market, dawn", "assetId": asset.id},
    idempotency_key=f"sh010-{asset.id}",
)
print(created.id, created.version.id, created.version.number)
```

`clips.update` renames a clip, rewrites its description or sets its `status`
(`"to_do"`, `"in_progress"`, `"done"`, `"on_hold"` or `"omitted"`), keeping its
versions and their files. A clip linked to a ShotGrid Shot takes its status
from ShotGrid, so setting it there raises a `ZeroGenError`. `clips.comments`
lists the comments written from a clip across all its versions; add one with
`assets.add_comment` and the clip's `clipId`.

`clips.lookup_versions` reads up to 100 versions by ID, from any clip, each
with its `clip_id` and `clip_name`. A ready version's `sha256` and `size_bytes`
describe the file its asset's download returns, as an asset's own `sha256`
does, so a plugin can check a local copy before downloading it again. A missing
row means the version is gone.

```python
found = {v.id: v for v in zerogen.clips.lookup_versions(version_ids).data}
```

With `asset_id` instead, it finds the versions that hold up to 100 assets,
oldest first, in pages of `limit`, so a plugin can tell which clips already
hold the files it matched; `project_id` narrows either lookup to one project.
It returns a page like every list method, so iterate it for every page:

```python
for version in zerogen.clips.lookup_versions(asset_id=asset_ids, project_id=project.id):
    print(version.asset_id, "is in", version.clip_name, "as version", version.number)
```

## Downloads

To download an asset's original file, use `assets.download`. It returns the
file's bytes in `content`, with its `filename`, `mime_type` and `size_bytes`.
Given a path or a binary file object, it streams the file there instead, and
returns the rest. `assets.download_to` saves the file in a directory, which
must exist, and returns its `path`:

```python
image = zerogen.assets.download(asset_id)
print(image.mime_type, len(image.content))

zerogen.assets.download(asset_id, "lighthouse.png")

saved = zerogen.assets.download_to(asset_id, "downloads")
print(saved.path)
```

These need the `library:read` scope. To download a run's output with only
`runs:read`, use `runs.download_output` and `runs.download_output_to` in the
same way, with the run's ID and the output's `asset.id`.

The `filename` is untrusted content, so don't use it as a path yourself.
`download_to` makes a name from it with no path separators or characters that
Windows refuses. When a file in the directory already has that name, it adds a
number, as in `lighthouse (1).png`, rather than overwrite the file.

A download to a path writes a temporary file in the same directory, and moves it
to the path once the whole file arrives. If the download fails, a file already
at the path stays as it was. A file it replaces passes on its permissions,
except on Windows, where the new file gets the directory's.

Each call reads a new signed link and sends it to storage without your API key
or sign-in.
When storage refuses a link as expired, it reads a new one and tries once more.
An error from storage quotes only its code and message, never the rest of its
response, which can echo the link. To hand the link to something else, read it
with `assets.get_download` or `runs.get_output_download`: it's valid for 11
hours, and anyone holding it can download the file, so keep it private.

## Previews

To show assets without downloading their originals, use their `preview`. Each
asset from `assets.search` and `assets.get` has one, and so does each run
output's `asset`.

```python
page = zerogen.assets.search(project_id=project.id, limit=50)
tiles = [
    {
        "id": asset.id,
        "image": asset.preview.image512_url if asset.preview else None,
        "clip": asset.preview.video_url if asset.preview else None,
    }
    for asset in page.data
]
```

`image96_url` and `image512_url` are WebP images up to 96 and 512 pixels wide.
`video_url` is the whole video as WebM with sound, up to 854×480 and never
larger than the original; it's `None` for other assets and until it's made. `preview` itself is `None` until
the images are made, which can take up to about 15 minutes after a run, and for
assets with none, such as audio.

The URLs are signed storage URLs, so load them without your API key: a browser
can load one as an `<img>` element's `src`. They work until `expires_at`, 11
hours later, and anyone holding them can load the previews until then, so
keep them out of logs. After `expires_at`, read the page again for new ones:
one `assets.search` call refreshes every tile on it, where `assets.get` would
take a request for each. For a single asset or a run, read it again.

## Lists

Every list method returns one page, and iterating the page reads every item on
every page after it:

```python
for model in zerogen.models.list(capability="video"):
    print(model.id)

page = zerogen.runs.list(limit=20)
print(page.data, page.next_cursor)
```

With `AsyncZeroGen`, iterate a list with `async for`, or await it for one page.

## Errors

A request the API refuses raises a `ZeroGenError`. Branch on its `code`, which
is stable; its `message` is for people. A `rate_limited` or
`permission_denied` error also says why in `reason`, such as `running_cap` or
`scope_required`, and `details` holds the error's other facts:

```python
from zerogen import ZeroGenError

try:
    zerogen.runs.create({"model": "openai/gpt-image-2/generate", "prompt": ""})
except ZeroGenError as error:
    print(error.status, error.code, error.reason, error.param, error.request_id)
    if error.reason == "scope_required":
        print("The key needs", (error.details or {}).get("scope"))
    raise
```

The API can add codes and reasons, so handle one you don't know as you would
the error without it, by its `retryable` and `status`. A request that gets no
response, because the connection failed or the request timed out, raises a
`ZeroGenConnectionError`. For every code and reason, see
[Errors](https://docs.zerogen.com/developers/errors).

## Retries and idempotency

The client retries connection errors and errors the API marks `retryable`,
twice by default, with backoff. For `429` responses, it waits for
`Retry-After`, unless that's more than a minute.

Every `POST`, `PATCH` and `DELETE` sends an `Idempotency-Key`, and a call's
retries reuse it, so a retried create never starts a second run. To retry
safely across calls or processes, pass your own key:

```python
zerogen.runs.create(request, idempotency_key=job.id)
```

## Options

```python
import os

zerogen = ZeroGen(
    api_key=os.environ["ZEROGEN_API_KEY"],
    max_retries=2,
    timeout=120,  # Seconds per attempt. Waits on a run add their wait.
)
```

| Option | Default | Description |
| --- | --- | --- |
| `api_key` | `ZEROGEN_API_KEY`, then the stored sign-in | The API key. |
| `token_store` | None | A sign-in's store, to act as its person instead of with a key. See [Sign in with ZeroGen](#sign-in-with-zerogen). |
| `organization` | The key's organization, or the one picked at sign-in | The organization to act in, an ID from `me().organizations`. |
| `base_url` | `ZEROGEN_BASE_URL`, then `https://api.zerogen.com/v1` | The API's base URL. |
| `max_retries` | `2` | Retries for each request. |
| `timeout` | `120` | Seconds httpx waits on each step of an attempt. A request that waits on a run gets its wait added. |
| `default_headers` | None | Headers to send with every request. |
| `user_agent` | None | Your app's name and version, such as `zerogen-nodes/0.1`, which the `User-Agent` header names before this library's. |
| `http_client` | A new `httpx.Client` or `httpx.AsyncClient` | The httpx client to send requests with, such as one with your proxy settings. |

Every method also takes request options as keyword arguments: `timeout`,
`max_retries`, `headers`, and `idempotency_key` for a `POST`, `PATCH` or
`DELETE`. Close a client you're done with, or use it as a context manager.

## Sign in with ZeroGen

A person can sign in through a browser instead of creating an API key. Sign-in
works where Python runs on another machine from the browser, such as a render
box or a session over SSH.

```bash
zerogen login
```

It prints a code and a link, and opens the link when this machine can show a
browser. Confirm the code in any browser, on any machine. `zerogen login --test`
signs in to test mode, and `zerogen logout` signs out on this machine. A client
uses the sign-in when it's given no API key and `ZEROGEN_API_KEY` isn't set:

```python
zerogen = ZeroGen()
me = zerogen.me()
print(me.organization.name, [org.name for org in me.organizations])
```

The sign-in acts as its person, with what they agreed to when signing in, in
the organization they picked then. To act in another organization the person
selected, pass `organization`, an ID from `me().organizations`. Generation is
charged as it is for an API key. `login()` and `logout()` do the same from
Python.

An app that shows the code itself calls `start_login`, shows `user_code` and
`verification_uri`, or opens `verification_uri_complete`, and calls `wait`:

```python
from zerogen import FileTokenStore, ZeroGen, start_login

store = FileTokenStore("user/zerogen/login.json")
device = start_login(token_store=store)
show(device.verification_uri_complete, device.user_code)
device.wait()  # Blocks until the person confirms; run it off your event loop.
zerogen = ZeroGen(token_store=store)
```

The sign-in is kept in a file that only you can read, in your user's
configuration folder. On Windows, the file takes its folder's permissions: the
default folder, in `%APPDATA%`, is private to your account, but a
`FileTokenStore` elsewhere can be read by anyone who can read its folder.
Install `zerogen[keyring]` to keep the sign-in in the operating system's
keychain instead, such as Windows Credential Manager. Never put the file in a workflow, a log or anything
you share. A client refreshes the access token before it expires, one process
at a time. When the sign-in ends, a request raises `LoginError` with
`login_ended`: sign in again. Signing out in ZeroGen's Settings ends it on
every machine.

## Test keys

A test key runs generation requests on placeholder providers and charges
nothing. Its runs can rehearse failures with the `test` field, and it reaches
only the API sandbox project. It can't transform, delete or restore assets, or
use attachments. For details, see
[Test keys](https://docs.zerogen.com/test-keys).

## License

MIT
