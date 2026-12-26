# Game Discovery Lens Frontend

React + TypeScript portfolio application with explicit fixed-data and API modes.

The core was completed on 2026-11-16; the Updates page was added in December 2026. The [bilingual root README](../README.md) describes the original coursework, modern implementation and AI assistance. Account fields validate on submit and update displayed errors as values change; blur does not insert an error between pointer press/release, so registration, login and cancel buttons respond on the first click. Real-browser regression coverage is in `e2e/account-form.spec.ts`.

## Run

From `frontend/`:

```powershell
npm ci
npm run dev
```

Open [the demo](http://localhost:5173/?mode=demo). Demo is the default when no mode is configured.

## Data Modes

| Mode | Data and saves | Accounts and AI |
| --- | --- | --- |
| `?mode=demo` | Bundled 80-game catalog; collections, play records, and preferences stay in this browser. No backend requests. | No server account is created. Search and insight panels use local sample/rule logic. |
| `?mode=api` | FastAPI catalog and PostgreSQL saves, play records, and preferences. API failures are shown and can be retried. | Register or sign in to access personal data. Search uses the backend rules or configured AI provider. |

API mode never changes a failed API request into a local save or sample-data success. Account collections and browser-demo collections are separate. Switching modes loads the page again. Invalid or expired authentication requires signing in again.

To set the default mode or a different API URL, copy `.env.example` to `.env.local` in this directory and edit it:

```env
VITE_DATA_MODE=demo
VITE_API_BASE_URL=http://localhost:8000/api
```

`?mode=demo` and `?mode=api` override `VITE_DATA_MODE`. These are application data modes, independent of Vite's development/production build modes. Restart the development server after changing environment files; rebuild to update a static bundle. This Vite project loads its environment from `frontend/`, so the repository root `.env` configures the backend, not these frontend settings. See [Vite's environment documentation](https://vite.dev/guide/env-and-mode).

Use [the backend setup instructions](../backend/README.md) before opening [API mode](http://localhost:5173/?mode=api). AI provider keys belong only in the backend environment. The existing search provider and game/collection insight interfaces are retained; the collection reliability tests do not call a paid provider.

## Search Behavior

Search combines a case-insensitive, literal title match with every requested filter using AND. For example, `Celeste Story Rich under $20.99` requires a matching title, the Story Rich tag, and a price no higher than $20.99. Decimal budgets are retained. The shared intent uses `titleQuery: null` when no title is requested and `maxPrice: null` when no price limit is requested; an empty parsed query matches the catalog without an implicit budget. In either interface, submitting blank input returns to its default browsing page without making a search request.

Unknown titles return no results. Unrecognized words remain part of the title rather than being silently discarded: `Celeste bananas` does not return Celeste. Known full titles are recognized before tag and ranking words; use quotes for ambiguous titles, such as `"First"` or `"100% Fun"`. Percent signs and underscores in titles are literal characters.

The latest submitted search or manual filter change wins. A slower response from an earlier search cannot replace newer results, filters, selection, or errors. When a result list is empty, the previous game's detail and insight panels are cleared.

## Interface Layout

Opening the application without a workspace hash shows a bilingual homepage with **Enter as player** and **Enter as developer** links. Player discovery emphasizes game fit, price, and saved favorites; developer research emphasizes review counts, estimated ownership/revenue, research sorting, and opportunity insights. Estimates are labelled and the demo uses sample values. Both experiences retain natural-language search and the existing insight providers.

Player entry begins with up to six illustrated recommendations. **For you** uses saved preferences and game records, with a concrete reason on each card and the featured game. Wishlist choices come first, then explicit preferred types, related interests/play history, and broader exploration. Avoided types, disliked games, and Playing/Played games are excluded, even if fewer than six choices remain. Known favorites are not rediscovered unless marked Want to play. Research/unclassified collections have no personal influence. Cold start retains **Recommended games**, ordered by catalog rating/review count and stable title/ID ties. No search is submitted on entry.

**Adjust my taste** opens the editable profile; returning applies confirmed changes immediately. Loading waits for both private stores; failures show general picks and a recovery action. The search box is always present in player discovery and does not take focus on entry; explicit queries and filters search the full catalog independently of personal exclusions. **Back to recommendations** clears the query/filters, ignores pending search responses, and returns to the current personalized feed. Card selection and its featured banner use the same feed; intentional clicks on saved games can still inspect an excluded title without claiming it was recommended.

A sentence that clearly compares with a game, such as `Like Terraria, but darker` or `像泰拉瑞亚，但更阴暗`, is answered from Steam reviews instead of filtering the catalog. It opens `#player/vibe?q=…` inside Discover: the reference and the four directions sit under the search box and rewrite the sentence when changed, and each pick shows what it shares, how often reviews bring up the asked mood in both games, and the players' own words. Games outside the 80-title catalog link to Steam and cannot be saved. Unread words are reported instead of silently dropped, and a misspelled title gets suggestions. The home page, the first search example and the **Like this, but** row in a game's details lead to the same address, so refresh and Back work. Developer search is unchanged.

Any other sentence can be searched in what players wrote. A catalog search without results, or one by type rather than title, ends in **Find this in what players wrote**, which opens `#player/vibe?q=…&in=reviews`: games whose reviews say something close to the sentence, with up to three of those sentences each and a mark when that player does not recommend the game. From there, new sentences stay in the reviews, a comparison goes back to the page above, and a button returns to titles, types and prices. A comparison with a game that is not covered, or with a wish that was not understood, leads there too. This needs the API and an [import](../docs/review-search.md); demo mode has stored answers in `src/data/reviewSearchDemo.json` for the examples in `src/data/reviewSearchExamples.json`.

Developer entry begins with **Research overview**: whole-catalog game/developer counts, average price (including free games), average rating, and the six most frequent tags. A game counts once for each matching type, including the shared directional tag families used by its drilldown; counts are not exclusive market shares. Empty-catalog averages display a dash. Up to six research references are ordered by review count, then rating and stable title/ID. These describe the loaded catalog, not the wider market. No game is selected or analyzed on entry. Clicking a reference loads its existing detail and insight; clicking a tag filters the full catalog. **Search catalog** opens empty input, while **Back to overview** clears search/filter/selection state and rejects late search updates. Demo provenance and ownership/revenue estimate labels remain visible.

The homepage does not load the catalog, account collections, or game insights. Native `#player`, `#player/vibe`, `#player/patches`, `#player/library`, `#player/profile`, `#developer`, and `#home` links support refresh and browser Back. The **Home** link is the way to choose another perspective; there is no inline role toggle. The player pages share the current workspace's account and catalog. The search contract's `mode` remains an interpreted query hint and cannot change the chosen page. Returning home unmounts the workspace; the applied public search remains in the URL for Back or refresh, while saved records, collections, and language preference remain stored. The selected perspective never assigns or changes the authenticated account's permissions.

Search, current results, game price/rating, and save controls are the discovery flow. A dark interface with lime action colors frames a game-specific artwork banner and result thumbnails. Mode selection belongs in the URL/environment, with no setup controls in the customer header. Save-location limitations are stated at relevant save controls. Account and collection controls sit below game insights beside the discovery results on desktop and follow the results on narrow screens.

**Updates** (`#player/patches?q=...`) answers questions about patch changes in Slay the Spire 2: a one-line conclusion, the card's changes from early to late on two lanes (beta and main branch), the values now on each branch, and developer notes when there are any. The question is in the address, so refresh, Back and shared links lead to the same answer. Demo mode has stored answers in `src/data/patchNotesDemo.json` for the examples in `src/data/patchNotesExamples.json`; the home page and the first Slay the Spire lead there too. See [patch notes](../docs/patch-notes.md).

**My games** has cover shelves for All / Want to play / Playing / Played / Liked / Not for me, a title/type/note search, note indicators and collection filtering. Clear filters stays in the current library mode; Browse games is a separate action. A native dialog edits status, affinity, and a 500-character note, or saves the game to a collection. Removing a play record preserves its collection membership. Existing collections remain visible, and the owner can classify their purpose as personal or research.

**My taste** separates distinct games of interest from actual Playing/Played records. Expand a type to see its game evidence. Personal collections and explicit likes provide interest evidence; research/unclassified collections do not. Multiple saves of one game count once; explicit dislikes and avoided tags take priority. Preferred tags are editable choices, labelled separately from evidence. These are game counts, not playtime. New accounts start with empty guidance. The homepage derives its recommendations from this same data without a separate profile cache or AI call.

Advanced filters, extra examples, and **How this search works** are collapsed initially. Applied conditions stay visible as a short summary. Game insights keep a source label and explain their catalog-metadata basis; additional signals and nonempty collection insights expand on demand. Empty collections do not show zero-value analytics. Errors and retry actions remain visible.

Artwork for the 80 sample games is bundled locally, matched by normalized exact title rather than database ID. Unknown titles and failed image loads use a neutral gamepad placeholder. Result images load lazily. Store artwork is separate from the sample prices and ratings; see [artwork sources and rights](../docs/verification/game-artwork-sources.md) and [the expansion record](../docs/verification/catalog-expansion-2026-09-16.md).

## English and Chinese

The header's **中文 / EN** controls switch the interface without reloading or changing discovery/account state. The preference is stored separately in `game-discovery-lens.ui.language`; otherwise the browser's language selects Chinese (`zh-*`) or English. If browser storage is blocked, the switch still works for the current session. Document language and title follow the selection.

Search, account/collection controls, error recovery, tag labels, sample game summaries, and recognized demo/backend-rule insights have Chinese translations. Game/developer names and user-created collection names remain unchanged. Filters, stored collection names, and API payloads retain canonical values. Prices remain USD; the Chinese interface uses `US$` to avoid implying currency conversion.

Preset queries switch language with the interface; custom input remains untouched. Both parsers support the Chinese presets, including dollar budgets with decimals, rating/review conditions, and developer analysis. Unknown residual query terms still act as literal title conditions.

External AI text for the catalog and changed or unrecognized catalog content remain verbatim, with an original-content note in the Chinese interface.

When the API enables AI recommendations, review search shows the original English quotes immediately. A second request sends the query and interface language to the backend, which uses DeepSeek to explain matches. Each explanation cites numbered quotes on that game's card. If any citation cannot be matched exactly, the card shows only the reviews. Switching languages requests new explanations while keeping the quotes and ranking. If generation fails, **Retry AI reasons** retries just that step. Demo mode never requests AI reasons.

## Module Layout

`App.tsx` composes the interface. `useDiscovery` owns catalog/search/filter selection; `useGameDetails` owns selected-game details and AI insight loading. Account and collection persistence stay in `useAccount` and `useCollections`. Their panels own local form/menu drafts, with collection drafts reset for a new account and save-menu drafts additionally reset for a new game.

`services/catalog.ts` retains the shared asynchronous caller interface and selects `catalog/api.ts` or `catalog/demo.ts` once at page load. The API adapter uses the existing HTTP/token helpers; the demo adapter contains browser storage and sample search/insight logic. Failures never switch adapters. See the [architecture guide](../docs/architecture.md) for responsibilities and the retained AI interfaces.

`usePlayerLibrary` owns play-record/preference loading and confirmed writes. Its separate `services/playerLibrary.ts` adapter shares the same data-mode and authenticated HTTP helpers; demo keys do not replace old collection keys. `lib/playerProfile.ts` derives evidence without network or AI calls. Old-account responses are ignored, private drafts reset on account changes, and uncertain writes require reload before retrying. An unreadable local record is not silently overwritten. Full edits and removals carry the editor's exact original timestamp; conflicts preserve the draft for explicit comparison/merge. Input rejection is shown separately from uncertain network outcomes. A guest Track action resumes after authentication without automatically saving.

## Verify

```powershell
npm audit --audit-level=low
npm test
npm run build
```

Tests exercise data-mode separation, API error handling, account/collection state behavior, and search response ordering. Parser tests consume the same [search contract fixtures](../tests/fixtures/search-contract.json) as the backend, checking both intents and result IDs. The production build checks TypeScript and bundles the application. GitHub Actions runs the audit (including development dependencies), tests, and build. Use Node.js 24 LTS, matching the repository's `.nvmrc`, package engine requirement, and CI.


## Browser tests with the real API

Install the backend development dependencies first. Start a local PostgreSQL test instance, then run from `frontend/`:

```powershell
npm ci
npx playwright install chromium
$env:GDL_E2E_DATABASE_URL='postgresql+psycopg://gdl_test:gdl_test@127.0.0.1:5432/gdl_test'
npm run test:e2e
```

The runner starts Vite on `127.0.0.1:4191` and FastAPI on `127.0.0.1:8011`; these ports must be free. It uses `backend/.venv` when present, otherwise `python` from PATH (`GDL_E2E_PYTHON` can provide an explicit interpreter). The API wrapper requires the test database variable, creates a random schema, runs the real Alembic migrations, and seeds the 80-game catalog plus four made-up patch announcements. It does not seed user activity, share the application schema, or call a paid AI provider. Accounts are registered through the browser with unique `example.test` addresses.

The desktop and narrow mobile projects exercise the complete account/library/profile/recommendation flow, cross-account isolation, response-loss recovery, and unsaved-draft/confirmation controls. Successful API responses are not mocked. The response-loss case lets the real database commit, then interrupts only the browser response; a reload must reconcile without another write.

GitHub Actions runs the same tests against PostgreSQL and retains traces/screenshots only for failures. Local generated reports and traces are ignored by Git. The runner uses Playwright's [web server lifecycle](https://playwright.dev/docs/test-webserver) and [CI installation](https://playwright.dev/docs/ci-intro). The API wrapper removes its schema on graceful shutdown; a forced termination (including Windows process-tree shutdown) can leave that isolated schema in the test database. Use a disposable test database, never a production database.

## Preference conflicts and stable search restoration

Preference editors retain a base snapshot/version separate from the draft. Clean forms follow new saved values; dirty forms keep both lists until the player chooses the saved version or explicitly keeps their draft. Keeping choices rebases the editor only; Save is still required and replaces both lists. The API adapter sends `expectedVersion`, the demo adapter checks the same version under a per-account Web Lock where available, and 409 refreshes the affected preferences rather than only game records. After a lost success response, reading matching saved choices reconciles the draft without another PUT. Account-scoped draft recovery remains tab-memory-only.

Type phrases are consumed longest-first before interpreting ordinals. Search result title ordering uses the same Unicode code-point ordering as PostgreSQL C collation; restored URLs and manual filter edits therefore retain API ordering. This changes only discovery/search ordering, not personal-library sorting or recommendation ranking.

The ordinary browser suite uses the development server. `python scripts/verify-delivery.py --browser` from the root additionally builds this frontend, serves `dist` on port 4193 and runs one registration/search/save/reload journey against a fresh Docker API/database on 8013. It cleans up its own containers and does not require the normal test-database environment variable.
