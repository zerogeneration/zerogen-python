# Agent guidance for zerogen-python

`zerogen`, the Python client for the [ZeroGen API](https://docs.zerogen.com).
The API's [OpenAPI document](https://api.zerogen.com/v1/openapi.json) is the
contract; this library adds retries, idempotency, waiting, pagination,
uploads and downloads on top of the types generated from it.

## Rules

- `src/zerogen/types/` is generated: never edit it by hand. After the API
  changes, run `uv run scripts/generate.py --fetch`, which fetches the
  published document into `openapi.json` and regenerates the types, then
  update the methods in `src/zerogen/resources` to match. To build against a
  document that isn't published yet, put it in `openapi.json` and run
  `uv run scripts/generate.py`.
- The generator makes only the types; the methods are hand-written.
  `tests/test_spec.py` checks every method against `openapi.json` (method,
  path, query parameters, `Prefer: wait`, body and response types, `Literal`
  values) and fails until each operation has a method that matches it.
- Request bodies are TypedDicts with the API's own field names, sent as
  given. Responses are pydantic models that leave out the document's
  constraints and accept enum values and fields they don't know yet, so an
  older client keeps working when the API grows. Keep it that way. A wait ends
  on a run's `endedAt`, never on a list of statuses.
- Some generated names number a schema's variants, such as
  `TransformAssetRequestRecipe1`. Document the hand-written aliases instead
  (`TransformRecipe` and its forms, `Lut`). A test checks that each alias still
  names its variant after a regeneration.
- `ZeroGen` and `AsyncZeroGen` have the same methods. Change both. The
  `make_client` fixture runs a test once with each.
- Every `POST`, `PATCH` and `DELETE` sends an `Idempotency-Key` that the call's
  retries reuse.
  Retries follow the error's `retryable` and `Retry-After`; keep it that way.
- Signed storage URLs, for uploads and downloads, go through the client's
  `_storage` method, which sends only the headers storage needs (never the API
  key, a sign-in's token, or any caller or client headers), follows no redirect,
  and keeps the URL's signed query out of httpx's request log. A storage error
  quotes only the S3 error's `Code` and `Message`, since the rest of its body
  can echo the signature. A signed URL is a credential, so never put one in an
  error message or a log.
- `uploads.upload` and `resume` must leave no work running when they stop: an
  async part runs in the upload's task group, and a sync part runs in a worker
  the upload joins before it returns or raises. Until
  zerogeneration/platform#1581 is in production, uploads also work with the API
  before it, which completes at once, sends no `error`, and answers 404 for a
  new target, which ends the upload; `NOT_YET_SENT` in `scripts/generate.py`
  keeps that field optional. Remove it once #1581 is live.
- Tests use a scripted httpx transport (`tests/fakes.py`) and never call the
  API.
- The library supports Python 3.10 and later. Before you commit, run
  `uv run scripts/check.py` (Ruff's linter and formatter, pyright, pytest).
- Keep the dependency floors low, `pydantic>=2.11` above all, which
  `validate_by_name` needs. The ComfyUI pack installs this library into
  ComfyUI's own environment, which pins `pydantic~=2.0`, so a higher floor
  upgrades a package that every ComfyUI install and its other packs share.
- The `CI` workflow runs on every pull request and push to `main`. It runs
  `scripts/check.py` and `uv build` on Python 3.10 and 3.14, and the tests on
  Python 3.10 with the lowest dependency versions `pyproject.toml` allows
  (`--resolution lowest-direct`). That run disables pytest's typeguard plugin,
  which `datamodel-code-generator` brings in through `inflect` and which fails
  to load beside the lowest `typing-extensions`. A fourth job installs the
  package on Python 3.13 beside the pydantic, anyio and `typing-extensions`
  that ComfyUI 0.43.0's portable build ships, as ComfyUI-Manager would, and
  runs the tests against it.

## Releases

Maintainers publish releases:

1. Bump `version` in `pyproject.toml` and `__version__` in
   `src/zerogen/_version.py`, run `uv lock`, and add a `CHANGELOG.md` entry.
   Merge the change.
2. Publish a GitHub release whose tag is `v` plus the version, such as
   `v0.2.0`. The `Release` workflow checks the tag, runs the checks, builds the
   package, and publishes it to PyPI through trusted publishing. pip installs
   a pre-release, such as `0.6.0rc1`, only when asked for it; mark its GitHub
   release as a pre-release.
