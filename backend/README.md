# Game Discovery Lens Backend

FastAPI backend for the modern Game Discovery Lens web app.

## Run Locally

### Docker

From the repository root:

```powershell
docker compose up -d --build postgres backend
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.seed
```

Open:

```text
http://localhost:8000/docs
```

## API Preview

List the 80 seeded demo games:

```text
GET /api/games
GET /api/games/{id}
GET /api/games/{id}/insights
POST /api/search
GET /api/users               # admin bearer token required
GET /api/users/{userId}      # same user or admin bearer token required
POST /api/auth/login
POST /api/auth/register
GET /api/auth/me
GET /api/collections
POST /api/collections
PATCH /api/collections/{collectionId}
DELETE /api/collections/{collectionId}
GET /api/saved-games
GET /api/saved-games?allCollections=true
GET /api/saved-games/insights
POST /api/saved-games
DELETE /api/saved-games
DELETE /api/saved-games/{gameId}
GET /api/me/games
PUT /api/me/games/{gameId}
PATCH /api/me/games/{gameId}
DELETE /api/me/games/{gameId}
GET /api/me/preferences
PUT /api/me/preferences
GET /api/patch-notes
POST /api/patch-notes/ask
POST /api/patch-notes/summary
POST /api/review-search
POST /api/review-search/reasons
```

All collection and saved-game endpoints, including `/api/saved-games/insights`, require an active account's bearer token. Missing, invalid, expired, or inactive-account tokens return `401`. Ownership always comes from that token. Requests targeting another account's collection return `404`.

`allCollections=true` returns every owned collection membership in one read, preserving games present in multiple folders; it cannot be combined with `collectionId`. Game-record PATCH accepts one or both of `affinity` and `status`, preserving unspecified fields and notes. An explicit `status: null` clears the play status. Empty or unknown fields are rejected. PUT remains the full game-record editor operation.

Full record PUT now requires `expectedUpdatedAt`: send `null` when creating, or echo the exact `updatedAt` string returned by GET when editing. DELETE requires that timestamp as its `expectedUpdatedAt` query parameter. Do not round it through a JavaScript `Date` (PostgreSQL retains microseconds). The conditional mutation is atomic; an outdated edit/delete returns `409` without changing the row. Missing preconditions return `422`. PATCH advances the timestamp while preserving notes. No schema migration is needed; older clients must reload/update before sending full edits. Ownership still comes only from the bearer token.

Saved-game endpoints accept an optional `collectionId` query/body field. When omitted, the API uses the authenticated user's `Default Shortlist` collection. Saving the same game to the same collection again returns the existing saved item.

Concurrent duplicate saves and collection creation also return the existing row. Concurrent registrations with one email, or conflicting collection renames, return `409` after transaction rollback. Display names need not be unique: when a name has no free ASCII slug (including every Chinese name), the account ID gets a random suffix and an ID collision is retried. Registration accepts an email up to 255 characters, a nonblank display name up to 120 and a password of 8–128 characters. Collection names are nonblank and at most 120, descriptions at most 500, and search queries at most 500; invalid bodies return `400`/`422` without writes.

Game responses add optional `contentSource` (URL, `checkedOn`, scope) and `metricsKind` (`demo` or `unknown`). Bundled seed values are identified by conservative field matching without reseeding existing databases. A gameplay source does not establish numeric metric provenance. Empty collection aggregate values are `null`, not invented zeros. See [boundary verification](../docs/verification/boundaries-trust-2026-10-24.md).

Collection create/update and saved-game request bodies no longer accept `userId` (or other extra fields); these return `422`. Legacy `userId` query parameters are ignored and cannot change ownership. Example bodies:

```json
{"name": "Wishlist", "description": "Games to compare"}
```

```json
{"gameId": 2, "collectionId": 4}
```

The anonymous `POST /api/users/session` endpoint has been removed. Use `/api/auth/register` or `/api/auth/login` for API-backed saves. The frontend's fixed-data demo stores collections in the browser without creating server guest users. Existing guest records are retained; this change does not migrate or delete their data.

### Personal Game Records

Run `alembic upgrade head` before using the player library. Migration `0005_player_library` adds `player_games`, `player_preferences`, and `collections.purpose`; existing collections keep their data and receive `unspecified`. Migration `0006_preference_version` adds preference versions without replacing choices. Seed initializes/updates the sample game catalog; it is not required for a schema-only upgrade and does not migrate personal activity.

The `/api/me/*` endpoints require an active bearer token and derive the owner from it. They reject extra owner fields and cannot be redirected with a `userId` query. A record is independent of collections and unique per user/game. Full `PUT` uses the `expectedUpdatedAt` condition described above; only quick `PATCH` is an upsert of selected fields. `DELETE` requires the read timestamp, rejects a changed record and leaves collection saves intact; an already absent record succeeds without recreating it.

```json
{"status": "playing", "affinity": "like", "notes": "Try the next chapter", "expectedUpdatedAt": null}
```

This example creates a new record; editing an existing one must echo its actual timestamp. Status can be `null`, `want_to_play`, `playing`, or `played`; affinity can be `neutral`, `like`, or `dislike`. Notes are trimmed and limited to 500 characters. Preference lists contain up to 12 canonical catalog tags each, are deduplicated, and cannot overlap. Creating the first preference snapshot uses version zero:

```json
{"preferredTags": ["Puzzle"], "avoidedTags": ["Survival Horror"], "expectedVersion": 0}
```

For later preference writes, echo the `version` returned by GET as `expectedVersion`. Empty lists with the current version clear preferences; missing versions return 422 and stale versions return 409. Collection create/update accepts optional `purpose`: `player`, `research`, or `unspecified`. The default collection's purpose can change while its name remains unchanged. These fields support evidence-based frontend profiles and deterministic personalized recommendations, not measured playtime or a separate recommendation endpoint.

The seed script also creates a local admin placeholder account. Configure these values through local environment variables only:

```env
GDL_ADMIN_USER_ID=local-admin
GDL_ADMIN_EMAIL=admin@game-discovery-lens.local
GDL_ADMIN_DISPLAY_NAME=Local Admin
GDL_ADMIN_PASSWORD=change-this-local-admin-password
GDL_AUTH_SECRET=local-only-change-this-auth-secret
GDL_AUTH_TOKEN_TTL_SECONDS=43200
```

The password is hashed before storage. `/api/auth/login` returns a bearer token for the signed-in account; use deployment secrets for real environments. Choosing a player or developer page does not change the account's permissions.

Run the AI-ready search flow:

```powershell
Invoke-RestMethod `
  -Uri "http://localhost:8000/api/search" `
  -Method Post `
  -ContentType "application/json" `
  -Body '{"query":"Show highly rated story rich games under 25 dollars"}'
```

The search endpoint defaults to the local rules-based intent parser. The optional DeepSeek provider and configured rules fallback are retained and use the same normalized intent and search response contract as the frontend demo parser.

### Search Contract

`titleQuery` is nullable and matches game names case-insensitively as literal text. `maxPrice: null` means there is no price limit; a supplied decimal budget is retained. Title, tags, budget, rating, and review filters combine with AND before sorting and limiting results. For example, `Celeste Story Rich under $20.99` applies all three constraints. Blank queries leave the catalog unfiltered, and unknown titles return an empty `games` array.

Recognized conditions outside a known or quoted title follow these product conventions:

| Condition | Contract |
| --- | --- |
| `free`, `free-to-play`, `free to play`, `免费` | `maxPrice: 0`, including when an explicit budget is also present. |
| `cheap`, `deal`, `便宜` | Default `maxPrice: 35` and price-ascending order; an explicit budget replaces 35 without removing that ordering. |
| `highly rated`, `top rated`, `高评分`, `高分` | `minRating: 4.4`, `hasReviews: true`, and rating-descending order. |
| Review conditions such as `good reviews`, `most reviews`, `有评价` | A positive review count is required; the phrase alone does not imply a minimum rating. |
| `评分最高`, `评价最好` / `评价最多` / `最新` | The same ordering as `highest rated` / `most reviews` / `newest`. |
| Yuan amounts such as `100元以下` | `422`: catalog prices are in US dollars, so the amount is never read as dollars. |

Price ceilings are inclusive. Cheapest/most-expensive ranking does not imply a budget. The provider prompt includes these conventions and catalog titles. After provider normalization, code applies recognized price/rating/review constraints to the query with known/quoted titles removed, then restores a title the provider omitted when the query quotes or names a known game, or when the provider returned no condition at all. Other words that only the rules left unread do not override a provider answer. Thus the final `deepseek` intent includes application enforcement rather than being a raw model output.

Known full titles are protected before parsing tag or ranking words. Quote ambiguous titles, such as `"First"` or `"100% Fun"`; `%` and `_` are literal title characters rather than SQL wildcards. Unrecognized residual words remain part of the title, so `Celeste bananas` cannot silently become a Celeste-only search. Only listed conversational wording around a recognized title or condition is dropped (`推荐一款`, `有没有好玩的`, `i want to play`). When unread words leave no results, the page offers the matches for the understood conditions as an explicit choice.

[`catalog/search-vocabulary.json`](../catalog/search-vocabulary.json) holds the type synonyms, Chinese/alternate game names and conversational words read by both parsers. The frontend accepts results only from the latest submitted search or manual filter change, preventing late responses from restoring old results or selection.

Both parsers and the PostgreSQL HTTP tests consume [the shared search contract fixtures](../tests/fixtures/search-contract.json). The response's `source` continues to identify `rules` or `deepseek`; the title-search change does not remove the provider or the game/collection insight features.

### Optional AI Provider

Game Discovery Lens defaults to the free local rules parser. To enable the existing DeepSeek-backed parser, configure these values in your local `.env` or deployment secrets:

```env
GDL_AI_ENABLED=true
GDL_AI_PROVIDER=deepseek
GDL_AI_FALLBACK_TO_RULES=true
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_API_KEY=your-local-key
```

If the provider is disabled, missing a key, drops the connection, or returns an invalid payload, `/api/search` falls back to the local rules parser when `GDL_AI_FALLBACK_TO_RULES=true`.

### Search Provider Evaluation

The [original live evaluation](../docs/verification/ai-evaluation-2026-09-15.md) preserves the pre-fix comparison and observed gaps. The [contract-fix record](../docs/verification/search-fixes-2026-09-16.md) documents the subsequent 31/31 live integration pass on the same queries, the eight-query independent follow-up, and its separately preserved expectation correction/offline rescore. These are selected application-contract checks, not raw model accuracy. The CLI defaults to rules only and requires an explicit local `GDL_TEST_DATABASE_URL`; it creates and removes its own PostgreSQL schema.

```powershell
# From backend; no AI request unless --live is provided.
python -m app.scripts.evaluate_search --output ../docs/evaluations/rules-new.json
python -m app.scripts.evaluate_search --live --model deepseek-flash --max-calls 21 --output ../docs/evaluations/live-new.json
```

`--fixture ../tests/fixtures/search-evaluation-boundaries.json` selects the independent 16-game/10-query boundary set. Live runs are opt-in and are not part of CI. Requests have a 1,024-token output cap, thinking disabled, the configured timeout, and no evaluator retries. Existing local `.env` model overrides remain effective; `--model` changes only the evaluation run. The report records requested model and observed latency, not billing or general model accuracy.

### Patch Notes

The Updates page needs migration `0007` and an import. Run these from `backend`, or with `docker compose exec backend` in front:

```powershell
alembic upgrade head
python -m app.scripts.sync_patch_notes            # repeat after a new patch
python -m app.scripts.sync_patch_notes --no-vectors  # keyword search only, no model download
python -m app.scripts.evaluate_patch_notes        # score the question sets
python -m app.scripts.export_patch_notes_demo     # refresh the stored answers of demo mode
```

The import reads `api.steampowered.com` and `store.steampowered.com`, and downloads the embedding model from Hugging Face into `GDL_MODEL_DIR` (default `backend/.models`, a volume in Compose). If the download stalls, set `HF_HUB_DISABLE_XET=1`. Nothing is sent to a provider unless DeepSeek is enabled above; then the optional summary sends the question and the retrieved excerpts. See [method, evaluation and limits](../docs/patch-notes.md).

For [Warhammer III](../docs/patch-notes.md#warhammer-iii) use `python -m app.scripts.sync_patch_notes --app-id 1142710 --include-details`. Send `appId=1142710` in the status query or `"appId": 1142710` in the question and summary request bodies. Omitting it selects Slay the Spire 2. The Warhammer archive supports a separate local Ollama switch, independent of catalog search.

### Review Search

Searching player reviews with any sentence needs migration `0008`, which needs the pgvector extension, and an import:

```powershell
alembic upgrade head
python -m app.scripts.sync_reviews --games 60   # a quick start with well-known games
python -m app.scripts.sync_reviews              # all 500 games; continues where it stopped
```

The import reads `api.steampowered.com`, uses the same model folder as above and ends by building the index. See [method, measurements and limits](../docs/review-search.md).

To add Chinese or English reasons with numbered player quotes, configure [DeepSeek recommendations](../docs/review-search.md#optional-deepseek-recommendations). The separate generation endpoint takes `query` and `language` (`zh` or `en`). It is off by default.

### Local PostgreSQL + Python virtual environment

The backend reads environment variables from the repository root `.env` file when it exists. The default local URL is:

```powershell
$env:GDL_DATABASE_URL="postgresql+psycopg://gdl:gdl_dev_password@localhost:5432/gdl"
```

Create a virtual environment and install dependencies:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If Python 3.12 is unavailable, use Python 3.11 or newer.

Create the local database once in PostgreSQL. Migration `0008` needs [pgvector](https://github.com/pgvector/pgvector#installation) on that server; without it, stop at `alembic upgrade 0007_patch_notes`, and everything except review search works:

```powershell
psql -U postgres -d postgres -c "CREATE ROLE gdl LOGIN PASSWORD 'gdl_dev_password';"
createdb -U postgres --owner gdl gdl
```

Run migrations and seed demo data:

```powershell
alembic upgrade head
python -m app.scripts.seed
```

Start the API:

```powershell
uvicorn app.main:app --reload --port 8000
```

Open:

```text
http://localhost:8000/docs
```

## Test

Install the development dependencies and run backend tests from the repository root:

```powershell
python -m pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend/tests -t backend
```

This runs the unit and HTTP route tests without connecting to a database or calling an AI provider. To enable PostgreSQL integration tests, point them at a separate disposable database:

```powershell
$env:GDL_TEST_DATABASE_URL="postgresql+psycopg://gdl_test:gdl_test@127.0.0.1:5432/gdl_test"
python -m unittest discover -s backend/tests -t backend
```

The database needs pgvector, as in the `pgvector/pgvector:pg16` image. The integration suite accepts only a local PostgreSQL URL without query parameters. Collection tests create unique `gdl_test_<uuid>` schemas; the search suite creates an `gdl_search_test_<uuid>` schema. Tests use the real PostgreSQL models (including array fields), open a fresh database session per request, and drop only their own schemas during cleanup. The database user needs permission to create schemas. Existing application tables and data are not used.

Coverage includes login/save/reload, repeated-save idempotence, account isolation across read/write/delete/insights routes, forged owner inputs, and rejection of missing/expired/inactive sessions without data changes. Search coverage checks the shared title/filter examples and literal wildcard characters through HTTP against PostgreSQL. AI search fallback, intent parsing, and game/collection insight tests remain part of the same suite; these tests do not require a provider key.

## Preference concurrency and packaged verification

Apply `alembic upgrade head` before starting this version. Migration `0006_preference_version` adds a version without rewriting existing preferences. `GET /api/me/preferences` returns `{ preferredTags, avoidedTags, version }`; a missing row has version 0. `PUT` accepts the two lists and a required nonnegative integer `expectedVersion`, derived from that GET. A matching write returns the new snapshot/version; stale writes return 409, missing/invalid preconditions return 422. Never automatically replay an uncertain write. Bearer-token ownership remains authoritative.

From the repository root, `python scripts/verify-delivery.py --browser` checks the real backend image, packaged migrations/seed and production frontend journey using an independent disposable PostgreSQL container. It uses only test sentinels, does not read project environment files, and makes no paid model calls. Docker, frontend dependencies and Playwright Chromium are prerequisites; ports 8013 and 4193 must be free. Omitting `--browser` runs the packaged backend checks only.
