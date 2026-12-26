# Patch notes: asking when and how something changed

The **Updates** page switches between [Warhammer III](#warhammer-iii) and Slay the Spire 2. Each game has a separate parser and in-memory index. Both use the same multilingual encoder, PostgreSQL tables and source links. The information reflects the imported announcements. Imports are manual.

## Warhammer III

On an existing installation, run the following commands from the repository root. The optional `--include-details` flag follows supported links from Steam to Creative Assembly's own release articles. Without it, the import uses Steam alone. Unavailable articles are logged and earlier copies are kept.

```powershell
docker compose up -d --build --no-deps backend
docker compose exec backend python -m app.scripts.sync_patch_notes --app-id 1142710 --include-details
```

Open [the local knowledge base](http://localhost:5173/#player/patches?appId=1142710) in API mode. Click a release on the timeline or ask a question such as “6.0.1 对溅射攻击做了什么改动？” or “Did 5.3.1 fix the Steam Tank failing to fire after melee combat?”. The search filters by version and branch before combining keyword and multilingual vector matches. A [bilingual glossary](../catalog/patch-notes/warhammer-3.json) expands faction, unit and mechanic names. Identical passage hashes can be shared across games. Updating one game retains passages referenced by the other.

The official [Steam announcements](https://store.steampowered.com/news/app/1142710) include summaries as well as full hotfix notes. Some early releases have only highlights. When an entry comes from a linked article its citation leads to that article. A version number on a beta post alone does not establish that a change shipped. The system checks for explicit rollout wording and matching text before marking an individual change as carried over. The notes cannot establish whether an entire guide, build or mod works today.

### Community sources

After importing the official archive, run `docker compose exec backend python -m app.scripts.sync_warhammer_sources`. Re-run both imports to refresh the two collections. The page shows the most recent stable release on file and the community sync date separately. It does not inspect the player's installed game. A failed download leaves the previous community snapshot in place.

* [Wiki](http://localhost:5173/#player/patches?appId=1142710&kind=wiki) searches selected [Total War: WARHAMMER Wiki](https://totalwarwarhammer.fandom.com/) pages. Entries link to the revision used. The text is split by section and passage, with contributor attribution under [CC BY-NC-SA](https://www.fandom.com/licensing). Observe the noncommercial and share-alike terms for reuse.
* [Community guides](http://localhost:5173/#player/patches?appId=1142710&kind=guide) includes player-written Strategy pages and sections, Steam guide **descriptions** and [short editorial digests](../catalog/patch-notes/warhammer-digests.json) linking to player discussions and guides. Digests are paraphrases. The guide checker accepts one passage of up to 800 characters and an optional game version such as 1.1.0. Pasted claims stay out of the URL, the local model and the search index.
* [Mod compatibility](http://localhost:5173/#player/patches?appId=1142710&kind=mod) compares two of the [selected Workshop items](../catalog/patch-notes/warhammer-workshop.json). The [Steam metadata API](https://partner.steamgames.com/doc/webapi/ISteamRemoteStorage#GetPublishedFileDetails) provides titles, dates and descriptions. The catalog supplies author names, aliases and manually checked requirements missing from descriptions. Both directions are checked for dependencies, conflicts, required patches and explicit compatibility. A version warning indicates an older declaration or pending update. A mod's own version and its upload date cannot establish support. No game files, load orders, saves or comments are inspected.

The checker compares the **selected passage** with the official main branch. Ten initial [mechanic rules](../backend/app/services/patch_notes/freshness.py) require both a recognisable claim and the corresponding official change on file. For example, try “坐骑需要消耗技能点解锁” or “Each Age of Reckoning lasts 10 turns.” More generally, later changes to a named subject are flagged for review. An exact version label only confirms what the author declared. An old date alone, missing evidence or an unsupported paraphrase cannot establish obsolescence. Always check the linked wording for exceptions.

Community text and optional vectors share an atomic snapshot in the model volume. The importer reuses the installed multilingual model, with keyword search available without it. Wiki and guide searches can request a local DeepSeek summary. The server resolves the chosen sentence against the retrieved passage and checks its numbers. An outdated top result, missing local model or failed validation leaves the source cards available without generated text. Community sources never enter official answers.

### Local generation

Run Ollama on the host with `deepseek-r1:14b` installed. On Docker Desktop add the following to the root `.env`, then recreate the backend with the first command above. The existing review model can stay on 7B. The endpoint and placeholder key are shared with the review client. A backend running directly on the host uses `http://127.0.0.1:11434/v1`.

```dotenv
GDL_WARHAMMER_RAG=true
GDL_WARHAMMER_MODEL=deepseek-r1:14b
DEEPSEEK_BASE_URL=http://host.docker.internal:11434/v1
DEEPSEEK_API_KEY=ollama
```

Retrieval works with the switch off. When enabled, a second request sends the question and up to two retrieved excerpts to the local model after returning the database connection. The model selects a sentence and explains it in the interface language. The server checks the sentence against the cited entry, checks numerals against the passage and supplies the version, branch and link. A matching quote cannot guarantee a faithful interpretation. The page keeps the original evidence and allows a separate retry when generation fails.

### Fixed evaluation

Run `python -m app.scripts.evaluate_warhammer --show-misses` from `backend` after importing both sources. For the packaged backend, which excludes test data, pipe the UTF-8 fixture into `docker compose exec -T backend python -m app.scripts.evaluate_warhammer --fixture -`. The [100 questions](../tests/fixtures/warhammer-questions.json) were written by Codex from official announcements, with 90 evidence questions and 10 unsupported ones. The endpoint tests also check isolation, citations and refusal. No live generation is scored here.

| Evidence retrieval | First result | First five | All required sources within five |
| --- | ---: | ---: | ---: |
| Keywords | 71/90 | 89/90 | 89/90 |
| Vectors | 60/90 | 80/90 | 80/90 |
| Hybrid | 77/90 | 90/90 | 90/90 |

These are development scores after glossary and ranking changes, on 102 Steam releases and 16 linked articles with 8,678 indexed entries through 2026-12-18. The primary result had the requested version and branch on 87/90 questions. All 10 unsupported questions were refused. Before tuning, using Steam alone, hybrid retrieval found 67/90 in the first five and refused 5/10 unsupported questions. The sources also changed between runs. The results do not measure performance on unseen player questions or the accuracy of generated prose.

## Slay the Spire 2

The original archive answers questions such as "How many times has Hyperbeam changed?" or "杂技什么时候从普通变成罕见？" from its official notes. Every answer names the version and date and links the announcement. If the notes do not say, the page says so.

![The three changes of Hyperbeam, from beta to main branch, with its values now](screenshots/patch-notes-zh.png)

Slay the Spire 2 was chosen because its notes usually state old and new values, changes reach a beta branch before the main one, and cards are often changed back and forth. Players also ask in Chinese about posts that are mostly in English.

## From an announcement to an answer

1. **Import** (`python -m app.scripts.sync_patch_notes`): download the announcements from Steam's public news API, plus the official Chinese versions from the store. No key is needed. `patch_posts` keeps the text as published, and an edited post keeps its earlier wording. Running it again adds only what is new.
2. **Split and pair** (`parse`, `align`, `values`): one record per change, with version, branch, date, section, kind and old/new values. English and Chinese bullets are paired by structure and content, not by position, and the pairs teach the index the official Chinese names. `catalog/patch-notes/slay-the-spire-2.json` adds player slang and names that the posts never translate.
3. **Work out history** (`index`): which main update shipped a beta change, which main entries only repeat a beta one, and which values hold on each branch now.
4. **Retrieve** (`query`, `index`): a named card, relic or enemy, or a version, is looked up directly. Anything else goes through BM25 and a local multilingual embedding model (paraphrase-multilingual-MiniLM-L12-v2, about 240 MB, on the CPU), merged by reciprocal rank. The vectors are in `patch_vectors`. A few thousand rows are compared in memory, so there is no pgvector index.
5. **Answer** (`answer`): sentences are assembled from the records in both languages. No language model is involved, so a number on the page is a number from a post. Words that can be checked exactly, such as "Switch", must be in the post, or the answer is "not found".

The index is built in memory and rebuilt when the stored posts change, so an import needs no restart. Without the model everything works by keywords only, and the page says that search by meaning is off.

**Optional summary.** With the DeepSeek provider configured, `/api/patch-notes/summary` asks it to phrase the answer from the retrieved entries. Text without citations, or with a number its sources do not contain, is dropped. It is off by default and has only been tested with prepared replies, never against the live service.

**Demo mode** has stored answers for the example questions on the page and says so for any other. `python -m app.scripts.export_patch_notes_demo` writes them again from the current database.

## How often it is right

An answer counts only if both the version and the content are right. For questions the notes do not answer, only "not found" counts. **First run** is the score before anyone looked at the mistakes, and it is the number to quote. Today's scores come after fixing those mistakes, so they only show that nothing got worse.

| Question set | First run | Today | Today, keywords only |
| --- | --- | --- | --- |
| In the wording of the posts, used while building | 37/50 | 50/50 | 38/50 |
| Same style, written after the first corrections | 23/25 | 25/25 | 22/25 |
| How players talk, round 1 | 10/20 | 19/20 | 19/20 |
| How players talk, round 2 | 15/24 | 17/24 | 15/24 |
| In English | 22/25 | 23/25 | 19/25 |

All questions were written by the coding agent, not by players. The English ones were written after reading the posts, so they are easier than real ones. `tests/fixtures/patch-notes-questions.json` holds the questions and answer keys, and `python -m app.scripts.evaluate_patch_notes` reruns them.

**Does the embedding model help?** Not at ranking. Over the 114 questions with an answer, the right change came first for 79 with keywords, 47 with vectors and 69 with both; it was among the first five for 97, 74 and 95 (`--search` prints this per set). Card names and numbers are what keywords are good at. The difference shows in whole answers, 134 against 113 of 144 in the table: with the model on, a hit must also be close in meaning before it counts as an answer. The thresholds were set with the model on, which favours it.

## Known limits

- Only what the developers wrote. A value that never changed is not in the notes.
- Loosely worded questions are the weak spot, as round 2 shows. The likely next step is a language model that interprets the question, not more rules.
- "Current values" are the last ones the notes state. An unannounced change would be missed.
- Imports are manual. Nothing polls Steam.
- Only short excerpts for the demo are in this repository. The announcements belong to Mega Crit and are downloaded by whoever runs the import.
