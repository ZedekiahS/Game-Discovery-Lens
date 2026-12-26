# Review search: any sentence against a million others

Type a sentence such as “和朋友一起联机，被怪物吓得大叫” or "Cleaning the dirt off bit by bit is oddly satisfying", and the player search returns five games whose Steam reviews say something close to it, with the players' own words. The sentence is compared by meaning, so it needs no shared words and can be Chinese while the reviews are English.

![Games found for a Chinese sentence, each with English review quotes](screenshots/review-search-zh.png)

Unlike [search by feel](../tools/vibe-index/README.md), which ranks 500 prepared game records in memory, this compares the question with **973,617 sentences** from 187,792 English reviews. That is what the vector index is for.

## How it works

1. **Import** (`python -m app.scripts.sync_reviews`): for each game, download up to 400 of its most helpful English reviews, drop noise, split the rest into sentences (at most the first eight per review) and embed them. Reviewer identities are not kept. A game's own title is replaced by "this game" before embedding, so that Darkest Dungeon does not look dark because of its name. Each game is saved in one transaction, so a stopped import continues where it was.
2. **Store**: `review_sentences` has one row per sentence with a 384-number `halfvec` (16-bit floats, half the size of `vector`). The HNSW index is built after loading.
3. **Search** (`app/services/reviews/search.py`): embed the question, take the 200 closest sentences from the index, ignore those with a similarity below 0.45, and group the rest by game. A game's score is how far its best eight sentences stand above the last one that counts, so several close sentences beat one.
4. **Show**: up to three quotes per game, one per review, without slurs and swearing. A quote is marked when its author does not recommend the game.

Retrieval runs locally. The review search endpoints do not save questions. Optional AI recommendations use the retrieved quotes as described below.

## Load the reviews

```powershell
docker compose up -d --build postgres backend
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.sync_reviews --games 60   # a quick start
docker compose exec backend python -m app.scripts.sync_reviews              # the rest, whenever you like
```

It needs internet access but no key, and downloads a model of about 120 MB once. All 500 games take 25 minutes of embedding on a 4-core server CPU with VNNI, plus the downloads, and longer on processors without it. They need 2 GB of disk. `--games 60` picks the games that other games' reviews mention most.

## Optional DeepSeek recommendations

With `GDL_REVIEW_REASONS_PROVIDER=off` (default), the page shows the original quotes alone. To generate reasons locally with Docker Desktop, run Ollama on the host with `deepseek-r1:latest` installed. Start `ollama serve` if the app is not running. Add these settings to the project root `.env` and run `docker compose up -d --build --no-deps backend`.

```dotenv
GDL_REVIEW_REASONS_PROVIDER=ollama
GDL_AI_TIMEOUT_SECONDS=26
DEEPSEEK_BASE_URL=http://host.docker.internal:11434/v1
DEEPSEEK_MODEL=deepseek-r1:latest
DEEPSEEK_API_KEY=ollama
```

The local key is a placeholder. For a backend running directly on the host, use `http://127.0.0.1:11434/v1`. To use the hosted service instead, set the provider to `deepseek`, the URL to `https://api.deepseek.com`, the model to `deepseek-flash` and the key to your private API key. This sends up to two retrieved quotes per game and their recommendation status to the provider. The search question stays on the application server. Each search can make up to five billable calls. Retrying or switching languages can generate another batch. The review switch is independent of `GDL_AI_ENABLED`, but AI features share the same endpoint, key, model and timeout.

The page shows search results first. A separate `POST /api/review-search/reasons` repeats retrieval from the query and asks DeepSeek for one sentence per game in the interface language. The server resolves citation numbers to the original text and the browser checks each source against that game's visible quotes. This verifies attribution only. Read the quotes to check the interpretation, especially for criticism or negation. Missing, invalid or late reasons never remove search results.

## Is it any good?

48 situations were written down in both languages before any result was seen, each with the Steam tags that a fitting game should have. Settings were chosen on half of them. The table is the other half, looked at once. The search never sees tags.

| First five results that fit | Chosen on | Held out |
| --- | --- | --- |
| English | 0.69 | **0.73** |
| Chinese | 0.65 | **0.65** |
| A random game | 0.08 | 0.06 |

With 24 sentences per cell, differences below about 0.1 mean little. The sentences were written by the coding agent, not by players, and tags are a rough judge: a fitting game without the tag counts as wrong. Other settings were tried on the first 158 imported games: how many sentences are taken, how many count per game, and leaving out negative reviews or negated sentences. They moved the score by less than 0.05, so the simplest ones stayed.

The model was chosen the same way, on 30,000 sentences: paraphrase-multilingual-MiniLM-L12-v2 beat multilingual-e5-small clearly in Chinese (0.49 against 0.33). An 8-bit version of it gives nearly the same vectors (cosine 0.995 on average) and the same scores, and embeds 766 sentences a second instead of about 210.

Known failures:

- **Words that also mean something else.** "下雨天窝在家里玩的治愈小游戏" (a comforting game for a rainy day) also finds Risk of Rain 2 and reviews that mention Heavy Rain.
- **Genre jargon and slang.** "像素风的银河城" (a pixel-art metroidvania) and "克苏鲁" (Lovecraftian) find nothing useful in Chinese.
- **"Not".** "Not scary" is close to "scary". The page says so and shows the quotes.
- Reviews are the most helpful ones, so popular opinions and long reviews weigh more.

## Exact comparison or index?

The 200 closest sentences for 96 questions, on 4 cores with 2 GB of `shared_buffers`. The last two columns compare with reading every row.

| | Median | 95% within | Sentences found | Same games shown |
| --- | --- | --- | --- | --- |
| Every row, one process | 520 ms | 815 ms | all | all |
| Every row, three processes (PostgreSQL's default) | 227 ms | 295 ms | all | all |
| HNSW, `ef_search` 40 | 6.1 ms | 8.8 ms | 89% | 92% |
| HNSW, `ef_search` 100 | 6.3 ms | 9.4 ms | 92% | 97% |
| **HNSW, `ef_search` 200** | **5.0 ms** | **6.8 ms** | **95%** | **98%** |
| HNSW, `ef_search` 400 | 8.2 ms | 11.0 ms | 98% | 99% |
| HNSW, `ef_search` 800 | 16.2 ms | 22.8 ms | 99% | 99% |

The search uses 200. Below the number of rows asked for, pgvector has to continue the scan to fill the list, which is slower and finds less. Above it, twice the time changes one game in a hundred. With PostgreSQL's default memory the chosen setting takes 11 ms (see step 3 below). The index is 1,082 MB and the table 921 MB.

Building the index takes 157 seconds with four worker processes and 12 minutes with one. It has to fit in `maintenance_work_mem`, and with parallel workers also in `/dev/shm`, where Docker allows 64 MB by default. The import sets the first from the number of sentences, Compose raises the second to 2 GB, and with less the build continues in one process.

## Load test

k6 sends sentences at a fixed rate, a different one each time, for 20 seconds per step, whether or not earlier ones are answered. API, PostgreSQL and k6 share one machine with 4 cores and 16 GB, so these numbers compare the steps with each other and say little about other machines. "Holds" is the highest rate tried at which nothing failed or was dropped and 95% of the answers took less than 0.25 seconds.

| Step (each includes the ones above) | Holds, per second | What happens beyond it |
| --- | --- | --- |
| First version | 40 | At 60, **the API stops answering for good**: 348 of 990 requests fail |
| 1. Requests wait for a connection on the event loop | 60 | At 80 answers take 1.4 s, none fail |
| 2. 8-bit model, one thread per question | 100 | At 120 answers take 0.7 s |
| 3. PostgreSQL `shared_buffers` from 128 MB to 2 GB | 120 | At 140 answers take 0.9 s |
| 4. Four API processes instead of one | **200** | At 220, 95% within 0.37 s; all four cores are busy |

At 60 a second the median went from 58 ms (step 1) to 19 ms (step 4).

**1. The deadlock.** FastAPI runs ordinary endpoints in 40 worker threads. At 60 requests a second, more requests wanted a connection than the 15 in the pool, and waited for one *inside* their threads until all 40 were waiting. The requests that held the connections had finished their queries, but FastAPI needs a worker thread to serialise the answer and close the session. Nobody could move until the 30-second timeout, and by then new requests had taken the freed threads. The same happened to the older `GET /api/games` at 150 a second. `get_db` now admits only as many requests as there are connections, and the others wait without a thread. At 500 a second that endpoint still only manages about 180, but every request is answered. `tests/test_database_sessions.py` reproduces the problem and checks the fix.

**2. The model.** By default onnxruntime uses every core for one question: 7 ms on the clock, but 26 ms of processor time, taken from PostgreSQL and other questions. One thread and 8-bit weights take 6 ms of both.

**3. Memory.** One search reads about 4,000 pages of 8 KB. With 128 MB of `shared_buffers` most were copied from the operating system's cache each time; with room for the index the median query takes half as long. Compose sets 1 GB, which holds 100 to 110 searches a second with one process; set `GDL_POSTGRES_SHARED_BUFFERS=2GB` for the last bit.

**4. Processes.** Beyond that, one Python process cannot use the remaining cores. `WEB_CONCURRENCY=4` starts four, at about 600 MB each. One is plenty for a single user, so it stays the default.

A cache for repeated questions was left out: every part of the answer is already fast, and a cache would have to be cleared after each import.

## Measure it again

Run from the repository root with the backend's Python, after an import.

```powershell
python tools/review-search/evaluate.py             # quality; --held-out for the other half, --show for the games
python tools/review-search/benchmark_index.py      # index against exact comparison
python tools/review-search/make_sentences.py       # sentences for the load test
docker run --rm --network host -v ./tools/review-search:/t -w /t grafana/k6 run -e RATE=100 load.js
```

`evaluate.py` and `make_sentences.py` read the files that `tools/vibe-index` downloads. The raw reviews belong to their authors and are not in the repository. `python -m app.scripts.export_review_search_demo` renews the stored answers of demo mode.
