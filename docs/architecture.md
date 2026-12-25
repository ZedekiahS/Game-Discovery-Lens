# Game Discovery Lens Architecture

**Core scope completed on 2026-11-16; patch-note answers added in December 2026 / 核心功能于 2026-11-16 完成，2026 年 12 月新增版本情报。** This describes the implemented system, not a further-development plan. Start with the [same-page bilingual README](../README.md) for the original/modern comparison, authorship, repository layout and setup. Earlier dated verification records retain their historical scope.

Game Discovery Lens is a portfolio application demonstrating reliable search, account collections, personal game records, evidence-based profiles, and explicit AI integration. The current React/FastAPI/PostgreSQL application evolved from group coursework using Java Swing and SQL Server. The original implementation remains as project history.

## Current Application

```mermaid
flowchart TD
    App[App / LanguageProvider / usePage] --> Home[HomePage: choose a perspective]
    App --> Workspace[WorkspaceSession: player or developer]
    Workspace --> Account[AccountPanel / useAccount]
    Workspace --> Discovery[useDiscovery: browse, search and selection]
    Discovery --> Browse[Player recommendations or research overview]
    Discovery --> Search[SearchControls: explicit search and filters]
    Workspace --> Details[GameWorkspace / useGameDetails]
    Workspace --> Collections[CollectionsPanel and SaveGameMenu / useCollections]
    Workspace --> Library[PlayerLibraryPage / usePlayerLibrary]
    Workspace --> Profile[PlayerProfilePage / buildPlayerProfile]
    Workspace --> Recommendations[recommendForPlayer: ranked games and reasons]
    Library --> Recommendations
    Collections --> Recommendations
    Recommendations --> Browse
    Library --> PlayerAdapter[playerLibrary: demo or authenticated API]
    Profile --> Library
    Profile --> Collections
    PlayerAdapter --> FastAPI
    PlayerAdapter --> LocalPlayer[Browser-scoped play records and preferences]
    Account --> Users[users / HTTP transport]
    Discovery --> Catalog[catalog: select configured adapter]
    Details --> Catalog
    Collections --> Catalog
    SharedCatalog[Shared 80-game JSON catalog] --> Demo[demo: bundled games, browser storage, rules]
    SharedCatalog --> Seed[backend seed adapter]
    Seed --> Database
    Catalog --> Demo
    Catalog --> API[api: HTTP requests]
    API --> FastAPI[FastAPI routes]
    Users --> FastAPI
    FastAPI --> Database[PostgreSQL]
    FastAPI --> Vibe[Search by feel: catalog/vibe-index.json]
    FastAPI --> Reviews[Review search: local embeddings, pgvector]
    Reviews --> Database
    SyncReviews[sync_reviews: Steam reviews] --> Database
    FastAPI --> AI[Search intent: rules or optional DeepSeek]
    Workspace --> Updates[PatchNotesPage / usePatchNotes]
    Updates --> FastAPI
    FastAPI --> PatchIndex[Patch notes index: BM25 and local embeddings]
    PatchIndex --> Database
    Sync[sync_patch_notes: Steam announcements] --> Database
```

The data mode is selected at page load by `?mode=demo` / `?mode=api`, or the frontend environment when no URL override is present. Switching modes reloads the page. An API failure stays an error and never switches the adapter or writes to demo storage. The frontend demo adapter and backend seed both load `catalog/demo-catalog.json`, preventing their sample records from drifting independently.

The homepage has no catalog, account, collection, or insight effects. Entering a workspace mounts those behaviors; returning home unmounts them. Language preference, page perspective, and data mode are separate concerns. The player/developer choice does not grant account permissions.

## Frontend Responsibilities

| Module | Responsibility |
| --- | --- |
| `App.tsx` | Compose the header and chosen page; mount the account/discovery/collection session only inside a workspace and connect selected games to save controls. |
| `hooks/usePage.ts`, `components/HomePage.tsx` | Present player/developer entry choices and read native hash navigation. Keep public viewing perspective independent of account authorization. |
| `components/GameArtwork.tsx` | Render locally bundled, title-matched artwork with a neutral fallback; independent of game IDs, search, and AI interfaces. |
| `i18n/` | Own UI language preference, paired interface copy, display-only tag/error translation, and recognized catalog-content translation. Keep canonical identifiers, user drafts, and provider outputs intact. |
| `hooks/useAccount.ts` | Validate and retain the account session, perform login/register/logout, and reject stale authentication results. |
| `hooks/useDiscovery.ts` | Load/retry the catalog, coordinate search/filter results and selection, and accept only the latest search response. |
| `components/VibeWorkspace.tsx`, `lib/vibeSentence.ts` | Answer "like this game, but darker" inside Discover. Decide which sentences are such a comparison, and write the sentence behind every shortcut. |
| `services/vibeSearch.ts`, `lib/vibeSearch.ts` | Ask the API, or rank in the browser from the same published index in demo mode. |
| `hooks/useVibeAnswer.ts`, `components/ReviewResults.tsx`, `services/reviewSearch.ts` | Answer any other sentence with the reviews closest in meaning. Demo mode has stored answers for the example sentences. |
| `lib/recommendations.ts` | Return up to six games and their structured recommendation reasons from explicit preferences and deduplicated profile evidence. Retain stable rating/review/title/ID ordering for cold start. |
| `lib/researchOverview.ts`, `components/ResearchOverview.tsx` | Aggregate the full loaded catalog, provide stable research references, and expose tag drilldowns. Keep overview statistics separate from selected-game and AI insight requests. |
| `components/PatchNotesPage.tsx`, `hooks/usePatchNotes.ts`, `services/patchNotes.ts` | Answer the question in the address (`#player/patches?q=...`) from the API, or from stored answers in demo mode, and never show an earlier answer under a new question. |
| `hooks/useGameDetails.ts` | Load/retry one selected game's details and intelligence; ignore results for an earlier selection. |
| `hooks/useCollections.ts` | Own collection loading, mutations, saved games, and collection intelligence within an account/revision scope. |
| `hooks/usePlayerLibrary.ts` | Load play records/preferences, serialize mutations, confirm saves before displaying success, and discard old-account responses. |
| `components/PlayerLibraryPage.tsx` | Present searchable shelves, collection management, and the native dialog for status, affinity, and notes. |
| `components/PlayerProfilePage.tsx`, `lib/playerProfile.ts` | Present evidence-backed tag counts and preference editing; derive deduplicated interests and play history in a pure function. |
| `services/playerLibrary.ts` | Keep player-data transport separate from catalog search. API operations use bearer ownership; demo operations use separate browser namespaces and reject unreadable stored data. |
| `components/AccountPanel.tsx` | Own login and registration form drafts and present account status. |
| `components/CollectionsPanel.tsx` | Own collection create/rename drafts and present collections and their intelligence. |
| `components/SaveGameMenu.tsx` | Own the selected game's save menu and create-and-save draft. |
| `components/SearchControls.tsx`, `components/GameWorkspace.tsx` | Present search/filter controls, selected details, matching games, and intelligence. |
| `services/catalog.ts` | Select the configured adapter once and expose the existing asynchronous operations to callers. |
| `services/catalog/api.ts` | Construct API requests, adding bearer authentication for collections and saves. |
| `services/catalog/demo.ts` | Implement browser collection storage, bundled catalog access, and sample search/insight behavior. |
| `services/catalog/contract.ts` | Describe the common operations implemented by both adapters. |
| `services/http.ts`, `services/users.ts` | HTTP/error handling and token/account requests. |

Form drafts belong to their panels; persisted state belongs to the hooks. The composition keys collection panels by account and session revision, and save menus additionally by game ID. Changing that context hides the old draft/menu without discarding unrelated discovery state. `useAccountDraft` keeps edited record, preference and collection-name drafts in tab memory keyed by API/mode, owner and field. Only the original account can restore them; successful save or explicit discard clears them. Reload/close ends this memory. AccountPanel keeps a stable identity so authentication progress does not erase its inputs. The hooks independently prevent delayed requests from restoring old account or game data.

Game record drafts include their original persisted row and exact `updatedAt`. Full PUT and DELETE compare that timestamp atomically in PostgreSQL; create uses an insert-if-absent precondition. Every update, including quick PATCH, advances the timestamp using the database clock and a monotonic microsecond floor. A `409` reads the newest records without replaying the write. The editor displays newer data beside the draft; explicit merge preserves locally edited fields and takes remote values for untouched fields. A successful read matching a lost-response draft reconciles it without another write. Account-scoped storage notifications contain only an invalidation ID; visible/focused tabs also refresh, with all requests retaining the verified-session checks. Unknown-outcome writes remain locked until explicit reload.

Preference drafts similarly retain a base snapshot and choices. A clean form follows refreshed data; a dirty form retains its original version. Conflict reads refresh preferences specifically, then offer either the saved choices or the current draft for review. Keeping the draft is an explicit whole-choice replacement, not an automatic union, and still requires Save. A successful read matching an uncertain write clears dirty state without replay. Both preference groups remain subject to family validation.

`lib/discoveryLocation.ts` validates a versioned public `search` URL parameter containing the applied intent, submitted query and selected result. Searches and result selections add browser history entries; incremental filter edits replace the current search entry. Refresh/Back restores the filters over the loaded catalog without another provider call. Malformed links are ignored. Unsubmitted text and private record drafts are not encoded. The pending public Track action survives sign-in until its editor consumes it; no account write is automatically submitted.

The adapter interface keeps existing caller inputs to preserve tested behavior. Demo operations use a browser user namespace and catalog input. API collection ownership comes exclusively from the bearer token; the API adapter does not transmit a client owner ID. Both adapters return promises, including when local storage throws, so callers use the same loading/error flow.

## Personal Library and Profile

`#player/library` and `#player/profile` share the player workspace's account and catalog state with `#player`. Returning home or changing perspective ends that workspace. Player-page form state is keyed by account and session revision, so switching accounts immediately hides private drafts and invalidates pending responses. The account-scoped tab memory allows the original owner to recover a draft after reauthentication without submitting it automatically.

A `player_games` row is uniquely identified by `(user_id, game_id)`. It has a nullable play status (`want_to_play`, `playing`, `played`), affinity (`neutral`, `like`, `dislike`), a note of up to 500 characters, and an update timestamp. Collection membership is separate: removing a record does not remove collection saves, and removing a collection does not erase play history. The unique owner/game key prevents duplicate records. Quick PATCH upserts selected fields; full PUT and DELETE require the editor's original timestamp and reject stale versions.

`player_preferences` stores preferred and avoided canonical catalog choices plus an integer version for one user. Migration `0006_preference_version` preserves existing choices at version 1; a missing row reads as version 0. PUT requires `expectedVersion`: zero creates only if absent; an existing version updates atomically and increments. Missing preconditions return 422 and stale writes return 409. Both adapters carry this contract; old browser-only preferences read as version 0 until their first guarded write. Demo preference mutations use a per-account Web Lock when supported, with the same limited fallback guarantee as record writes. Each list is limited to 12, duplicates are removed, and choices must be present or derivable from current catalog tags. `catalog/tag-families.json` defines directional families consumed by TypeScript and Python: Multiplayer includes Co-op; Horror includes Survival Horror. New writes reject a preferred child excluded by an avoided parent (422); legacy combinations remain readable and avoidance takes priority. The editor removes a contradictory opposite choice when adding a selection. Broad preferred + narrower avoided remains valid. Collection `purpose` is `player`, `research`, or `unspecified`. New player/developer collections receive the corresponding purpose; pre-existing collections remain unspecified until their owner chooses. Purpose can be changed without renaming the default collection.

`buildPlayerProfile` combines liked games and personal collection membership, deduplicates by game ID, then excludes explicitly disliked games. Research/unclassified collections never provide personal-interest evidence. Avoided tags are omitted from inferred interests; preferred tags remain explicit choices rather than fabricated game evidence. Play-history counts use only Playing/Played statuses, regardless of affinity. The profile lists the games behind each tag; tags overlap, so their counts are not exclusive shares. No playtime, engagement telemetry, personality score, or AI claim is inferred.

`recommendForPlayer` derives a feed and its evidence from the same confirmed records, collection memberships, and preferences. It reuses `buildPlayerProfile` rather than storing a second inferred profile. Known research/unclassified saves do not affect personal ranking. Avoided type families and explicit dislikes are hard exclusions, as are Playing/Played games. Known liked/collected games are excluded unless they are on the want-to-play list. Wishlist candidates rank before explicit preferred types, then concrete gameplay matches, contextual matches and exploration. Singleplayer/Multiplayer alone supply no inferred gameplay evidence; explicit mode preferences still count. Contextual tags (such as Action, Exploration and Space) support secondary discovery. Evidence counts are capped and weighted by inverse square-root catalog frequency; interest evidence weighs twice as much as play history. Diversity breaks equal relevance scores rather than subtracting from relevance. Reasons follow the strongest concrete evidence and retain its source game, canonical tag and interest/history distinction.

The workspace waits for both private data stores before showing a personalized feed. A load failure shows catalog picks and a retry action, without claiming personalized reasons. An account/revision change invalidates private data immediately. Manual browse selection is associated with the current feed and account scope: still-eligible choices survive a save, while newly excluded selections fall back to the new first pick. An intentional click on a saved game can inspect it outside the recommendation list without labelling it as a recommendation. Explicit search is independent of personal exclusions. The existing search provider remains independent; ranking adds no AI calls or database migrations.

All 80 catalog records contain short English/Chinese gameplay summaries and `contentSource` links to official Steam descriptions. Curated tags distinguish such cases as first-person cleaning, rhythm/VR, building, and auto-battling from FPS. The editorial source metadata is stored in the shared catalog for auditability; it does not certify synthetic prices, ratings, review counts, revenue, or ownership.

## Search and AI

Demo search and backend rules search share expected intents and result IDs in `tests/fixtures/search-contract.json`. Search combines a literal title fragment with requested filters. An absent budget is `maxPrice: null`. The backend performs filtering and ranking in PostgreSQL; the demo uses its fixed catalog.

Product conventions are explicit: free/free-to-play/免费 imposes `maxPrice: 0`; an explicit budget overrides the cheap/便宜 default of 35, while a free condition remains zero even alongside a budget. Cheap retains price-ascending ordering. Highly/top rated/高评分 means a minimum rating of 4.4, a positive review count, and rating-descending ordering. Known full titles and quoted phrases are extracted before their words can be interpreted as conditions. After exclusions, positive type phrases are consumed longest-first before ranking; 第一人称射击 is FPS, not an ordinal plus Shooter, and 自由建造 / 生存恐怖 each represent one complete type. A separately stated type still adds a required condition. Type synonyms, Chinese/alternate game names and conversational wording come from `catalog/search-vocabulary.json`, which both parsers load; `tests/fixtures/search-natural-language.json` checks them together. Unlisted words stay a literal title, and an empty result offers the understood conditions without them. Search title ordering and numeric-sort tie breakers use Unicode code-point order (PostgreSQL UTF-8 C collation), so API results, local edits and URL restoration retain the same ordering independently of OS/database locale. For example, `Fixture Highly Rated` remains a title search rather than a rating filter.

`useDiscovery` treats searches and manual filter changes as ordered operations. A late success or failure cannot replace a newer result. The detail module additionally checks game identity before exposing intelligence, preventing one game's delayed insight from appearing under another game.

`SearchIntent.excludedTags` is additive and optional for older consumers; the API serializes an absent field as `[]`. PostgreSQL and local filtering require every positive tag and reject any excluded tag. Both parsers extract known/quoted titles first, then consume supported type exclusions before positive conditions. General horror exclusions include Horror and Survival Horror when available. Conflicting positive/negative types and unsupported negation return a clear error (HTTP 422 in API mode). A provider cannot erase or invert a recognized rules exclusion. This boundary is tested with shared bilingual fixtures and controlled provider responses, without paid calls.

Search controls display all applied conditions as removable chips. Expanded controls edit those conditions locally against the complete loaded catalog, retaining the original query as an editable draft. `conditionsEdited` explains that another submission will replace manual edits; clearing filters keeps the draft and resetting browsing clears it. An explicit include/exclude selection removes contradictory opposite family constraints while preserving valid broad-include/narrow-exclude choices. Applied conditions and selected results are persisted in public URL state; drafts remain local. No additional search endpoint or request cache is introduced. Exclusion semantics depend on the catalog's editorial tags rather than a complete game-mode ontology.

The homepage leads to `#player` or `#developer`. The selected route supplies the discovery view, while the parsed search `mode` remains a query hint and does not navigate. A keyed workspace session unmounts when returning home or changing perspective, invalidating its pending responses. Saved collections and language preference persist through their existing stores. Dirty game-record and preference editors register a navigation guard and a browser-unload warning; accepting discard permits navigation, while cancelling retains the draft. Account-scoped library navigation memory ends with the workspace. Public applied search state can restore only when a valid URL payload matches the destination perspective. No homepage choice modifies account roles or bearer-token ownership.

Without a valid matching search URL, both workspaces start in browsing with empty input and neutral search intent. The player view selects a recommendation; developer research starts with no selected game. Draft input does not change browsing; nonblank search or a filter change does. `resetBrowse` invalidates pending searches and restores each view's initial query/filter/selection state. Recommendation and research-reference ordering and overview aggregation are local reads of the full loaded catalog, without an AI request. Selected-game and collection insight loading continue through the existing hooks and providers.

The backend's optional DeepSeek search provider normalizes output into the same search contract. The prompt states the product conventions and includes catalog titles as data. After normalization, `apply_product_constraints` enforces recognized price, rating, and review conditions on the query with protected titles removed. A missing provider title constraint retains the rules parser's recognized title condition. SQLAlchemy then constructs the PostgreSQL filtering/ranking query. This boundary combines provider interpretation and application constraints; a `deepseek` result is an integration result, not an untouched model response.

Responses retain `source: rules` or `source: deepseek`. Disabled AI uses rules directly. Provider errors use rules when fallback is enabled, or return HTTP 503 when fallback is disabled. Blank search is resolved by the rules parser without a provider request. The title guard no longer adds `free` as a literal title fragment when it was recognized as a price condition.

Game and collection insight endpoints remain separate from search parsing. Current insight text is generated from metadata and aggregate statistics, not review source text. Collection intelligence requires the owning account. Game insight labels distinguish game details from DeepSeek output while the response retains the original source identifier; estimate labels remain visible. Recognized demo/rules content can be translated for display; external or unrecognized text is retained verbatim. Provider keys stay in backend configuration.

The [first live provider evaluation](verification/ai-evaluation-2026-09-15.md) exposed missing product thresholds and the title guard's handling of `free`; its reports remain unchanged. The [subsequent contract fixes and live rerun](verification/search-fixes-2026-09-16.md) record 31/31 passing nonblank integration cases against the original 24/31 baseline. An eight-query independent formulation set extends the boundary catalog; its original 7/8 report is retained alongside a separately explained correction of one authored expectation and an offline 8/8 rescore. Neither set establishes general held-out model accuracy.

The evaluation CLI uses the production resolver and SQL builder with isolated PostgreSQL schemas, separates fallbacks from provider successes, and caps explicit paid attempts. Search requests cap output at 1,024 tokens and disable thinking. The reports capture normalized, constrained intents and ordered SQL results, not raw response-quality metrics. Traceable review evidence and broader held-out evaluation are outside the portfolio scope.

## Backend and Persistence

FastAPI routes use SQLAlchemy models against PostgreSQL. Alembic migrations and the seed script provide reproducible setup. Collection and saved-game routes derive ownership from the authenticated account, reject missing/invalid sessions, and hide another account's collections. No server guest account is created by the browser demo.

Migration `0005_player_library` adds the two player tables and the collection purpose column. Run `alembic upgrade head` against the configured application database before using the new endpoints. It neither removes nor automatically classifies old collections. The migration test upgrades a real PostgreSQL schema from `0004`, retaining a pre-existing collection and saved note.

New registrations create a personal default collection in the same transaction as the account. Fresh demo browser profiles persist the same default before the first save. Existing collections and legacy saved-only browser storage keep their original or unspecified purpose; there is no bulk reclassification. Saving the currently inspected recommendation can change the feed without replacing its open details. Confirmed preference or play-record changes still invalidate an excluded selection.

`GET /api/me/games`, `PUT/PATCH/DELETE /api/me/games/{game_id}`, and `GET/PUT /api/me/preferences` derive ownership exclusively from the bearer token. Inputs reject extra owner fields; legacy query parameters cannot redirect a request to another user. The frontend never changes a failed API write into a local success. A mutation with an unconfirmed outcome retains the last confirmed state and requires a reload before further writes. Demo storage is separate and scoped by user; unreadable existing data is reported rather than overwritten.

The shared HTTP client aborts requests after 30 seconds, including response-body reads, and never automatically retries a write. Collection mutations remain locked after an uncertain result until a complete successful read reconciles the collections and saved games. Record/preference reloads retain the same account's confirmed state and mounted drafts while disabling writes. Clear/delete confirmations identify the affected collection and preserve independent play records and notes. Search intent JSON and internal rules-source labels stay out of customer search controls; precise source identifiers remain in the API contract.

Accounts use PBKDF2 password hashing and signed bearer tokens. The browser stores its token under the configured API URL and checks `/auth/me` when entering a workspace. A transient verification failure retains the stored token for retry; an invalid/expired session requires authentication again. Logout clears the browser token and current account state. It does not revoke an already issued token at the server; the token remains subject to its expiry and the active-account check.

Collection ownership is independent of the selected page perspective and never comes from a submitted user ID. Collection/save request bodies reject extra owner fields, and another user's collection returns 404. Saving the same game into the same collection is idempotent. Frontend account/revision guards keep late responses from restoring previous-account data or drafts.

The modern backend retains route/service boundaries while its search contract includes nullable literal title and price constraints. Alembic migrations describe the PostgreSQL schema; the legacy SQL Server migrations live separately in the repository root `migrations/` directory.

## Search by feel

`Like Stardew Valley, but darker` needs what players write, which the catalog does not hold. The work is split so that nothing heavy runs per request:

1. **Offline** (`tools/vibe-index`): download English Steam reviews, drop noise, embed every sentence with a local model, and reduce each game to one record. The record has a gameplay profile vector, how many reviews call it dark, cozy, hard or easy, which other games its reviews mention, what they talk about, and a few short quotes. Raw reviews stay out of the repository.
2. **Published**: `catalog/vibe-index.json` is that result, and `catalog/vibe-vocabulary.json` holds the words a query may use. Both are read-only and versioned with the code, so there is no table, migration or model at runtime.
3. **Per request**: `services/vibe_search.py` finds the reference title and the direction, then ranks every game by profile similarity with the asked direction projected out, plus the concepts they share, plus how often its own reviewers mention the reference, plus a capped gain for moving in the asked direction. A game is only "darker" when the difference in review shares exceeds sampling error, and games that are not alike enough are left out. Reasons are counts and quotes from the record; no text is generated.

`lib/vibeSearch.ts` repeats step 3 in the browser for demo mode. `tests/fixtures/vibe-search.json` holds both to the same answers. `POST /api/vibe-search` is public and stores nothing. The method, its evaluation and its known failures are in [tools/vibe-index](../tools/vibe-index/README.md).

## Review search

`POST /api/review-search` takes any sentence and returns the games whose players wrote something close to it, with those sentences. Migration `0008_review_sentences` enables pgvector and adds `review_imports` (one row per game) and `review_sentences` (a sentence, its review and a 384-dimension `halfvec`). `python -m app.scripts.sync_reviews` fills them and then builds the HNSW index, which is why the index is not part of the migration. Per request, `services/reviews/search.py` embeds the sentence on the CPU, takes the closest sentences from the index and groups them by game. Until the import has run the endpoint answers `ready: false` and the page says what to do. Search by feel uses the endpoint too when it does not know the game in a comparison. Measurements, tuning and limits are in [review search](review-search.md).

## Patch notes

`GET /api/patch-notes` reports what is covered, `POST /api/patch-notes/ask` answers a question in both languages, and `POST /api/patch-notes/summary` optionally has DeepSeek phrase that answer. All three are public and store nothing about the asker. Migration `0007_patch_notes` adds `patch_posts` (announcements as published, with earlier wordings) and `patch_vectors`; it does not touch other tables. The index is derived from those posts in memory and rebuilt when they change, so parsing rules can change without a migration. The method, evaluation and limits are in [patch notes](patch-notes.md).

## Verification Seams

Tests call the same catalog exports as application hooks; adapter internals are not a second testing interface. App tests exercise search ordering and the actual account/collection controls, while hook tests cover failure handling and account changes. Backend integration tests use isolated UUID-named PostgreSQL schemas. GitHub Actions runs backend tests with PostgreSQL, frontend tests, a production build, and Playwright browser journeys at desktop and narrow mobile dimensions.

The browser suite starts the actual Vite/FastAPI services, migrates a fresh PostgreSQL schema, and registers accounts through the visible forms. It checks saved collection/record/preference persistence, recommendation changes, account isolation, navigation guards, and confirmation focus. Its recovery case forwards a record write to the real API and waits for a successful commit before aborting the response to the browser. Subsequent reloads must recover that record without replaying the write. The test server disables AI, binds only to loopback, and never uses the application schema. Failure traces are CI artifacts with short retention, excluded from source control.

Shared search fixtures check intent and results in the frontend parser and the PostgreSQL HTTP suite. UI coverage also exercises homepage navigation, recommendation and overview entry states, bilingual rendering, and provider/source presentation. Automated provider tests use controlled responses rather than a live paid service.

The [personal-library verification](verification/player-library-2026-10-08.md) covers migration, record/preference persistence, owner isolation, stale responses, failed writes, evidence semantics, bilingual controls, and responsive browser checks. Its screenshots contain synthetic records entered only for validation.

The [personalized-recommendation verification](verification/personalized-recommendations-2026-10-15.md) records exclusions, ranking tiers, evidence provenance, immediate profile updates, selection consistency, account changes, failed-load recovery, and responsive bilingual rendering. These are behavior checks, not a claim of measured recommendation relevance.

The [2026-10-25 evaluation](verification/search-controls-recommendations-2026-10-25.md) adds 11 authored scenarios over the fixed 80-game catalog. `tests/fixtures/recommendation-scenarios.json` stores relevance labels separately from ranking code; frontend tests enforce eligibility, evidence, stable order and collection isolation. Eight scenarios also report precision@6, binary nDCG@6 and a popularity-only comparison. The script `node scripts/evaluate-recommendations.mjs` (from `frontend/`) regenerates the report. These editorial labels are neither independent user ratings nor a held-out benchmark; ranking weights and algorithm were not changed for this evaluation.

See the [API workflow and delivery](verification/api-delivery-2026-09-15.md), [collection](verification/collections-2026-09-14.md), [search](verification/search-2026-09-14.md), and [module refactor](verification/modules-2026-09-15.md) records for executed checks and limitations. The [entry](verification/entry-2026-09-15.md), [recommendation](verification/recommendations-2026-09-15.md), [research overview](verification/research-overview-2026-09-15.md), and [bilingual](verification/bilingual-2026-09-15.md) records cover the subsequent interface work.

## Quick preferences and browsing state

`PATCH /api/me/games/{game_id}` upserts only the supplied status or affinity fields. It rejects empty payloads, notes, and owner fields; bearer identity remains authoritative. Full editor saves continue to use PUT. Both paths share the unique user/game key. The client disables repeated writes, shows confirmed success only, and reconciles uncertain writes by reloading records before allowing another change. The selected game remains visible immediately after a quick preference changes recommendation eligibility so the action can be reversed.

Library view state belongs to the workspace account session: search, shelf, folder, add-games mode, sorting, selected card and scroll position survive library/profile/discovery navigation. Signing out or switching accounts resets that state. A full page reload or leaving the workspace resets navigation memory; saved records remain persistent. Latest activity uses the newest record update or collection membership date, and latest collection uses the newest membership date across folders. Missing legacy demo dates sort after known dates, with title/id tie breakers.

Collection hydration uses one folder-list request and one authenticated `GET /api/saved-games?allCollections=true` request instead of one saved-game request per folder. The server checks both folder and saved-game ownership; duplicate game memberships in different folders remain distinct. Hidden collection insight panels do not initiate insight reads. Only public game details and insights share pending/recent requests in a 60-second cache. Errors are evicted, explicit Retry bypasses the cache, and catalog reload clears it. Account-owned reads are not cached across sessions. This reduces request counts; it is not a measured end-to-end latency claim.

## Session and evidence boundaries

The browser stores one token/session-version envelope per API origin. `useAccount` establishes its user through a successful login/register response or `/auth/me`; `requestAccount` requires the captured verified user, token and version to remain current before sending and after receiving. Storage events and focus checks invalidate the old view, but request guards also work before an event arrives. Server ownership still derives only from the bearer token. A completed server write cannot be undone by cancelling a client promise; uncertain writes require a read reconciliation and an explicit user action, never automatic replay. Only authentication rejection expires a session; offline/503 verification failures retain credentials and offer retry.

The API's additive `contentSource` and `metricsKind` fields preserve the existing game contract. Since the database predates source metadata, a conservative mapping compares the ID plus exact name/summary/tags to the shared catalog before exposing a gameplay source. It separately compares name and all five numeric fields before marking metrics `demo`. Changed or unmatched data receives `null` source and `unknown` metrics; numeric values are not replaced with zeros. This requires no schema migration or reseeding. Gameplay sources cover summaries and editorial tags only. The existing `reviewIntelligence` response key remains compatible, while its content explains the absence of review text. Empty collection averages/revenue are null and rendered as unavailable.

Registration limits are email 255, display name 120, password 8–128 characters; collection name is 1–120 (whitespace-only rejected), description at most 500, search at most 500. Blank search retains its existing browse behavior. Validation failures return 4xx and preserve form input. Unique-key races return the existing collection/save or a registration/rename conflict after rollback; the backend never resolves an owner from caller-supplied IDs.

Native startup reads the repository-root `.env`, with process environment taking precedence. Compose forwards the documented authentication, administrator and AI variables at runtime. Docker build context excludes environment files, including nested ones. Sentinel-based configuration tests do not print configured values or invoke a provider. See [executed checks and limitations](verification/boundaries-trust-2026-10-24.md).

## Tag semantics and recommendation calibration

The [October 29 semantic calibration](verification/tag-semantics-recommendations-2026-10-29.md) updates ranking with a shared directional tag contract, concrete/contextual evidence tiers and equal-score diversity ties. The original labels remain unchanged; six additional frozen scenarios include independent forbidden-game checks. Raw catalog tags and source-check dates remain unchanged. Parent-family matching is covered through both the frontend parser and real PostgreSQL HTTP queries, including preferences written before the new conflict rule.

## Legacy Coursework

```text
Java Swing UI -> JDBC -> SQL Server stored procedures and tables
TypeScript population scripts -> CSV import -> SQL Server
Playwright scraper -> CSV seed data
```

The legacy application contains marketplace behavior including users, reviews, purchases, bundles, vouchers, and folders. Its SQL Server migrations and stored procedures remain historical implementation evidence. Running the modern demo does not depend on the original school database or running the Java application.

## Packaged delivery verification

`scripts/verify-delivery.py --browser` builds the real backend Docker image, verifies its import and shared JSON files, checks non-sensitive runtime configuration sentinels and absence of environment files, and creates a disposable PostgreSQL 16 container/network. It runs packaged Alembic migrations and seed, checks all 80 games through HTTP, builds the frontend and exercises registration/search/save/reload through Vite preview and the packaged API. It uses ports 8013/4193, never reads the project .env, and deletes only its own named containers/network/image. CI runs this one short artifact journey alongside the broader development-server browser suite. There is no deployment or paid provider call.

The [November 15 verification record](verification/delivery-preferences-search-2026-11-15.md) distinguishes the disproved missing-file hypothesis from reproduced preference overwrites, nested search-phrase parsing and SQL/browser ordering differences. It includes real-API Computer Use recovery, account isolation and search-reload evidence.
