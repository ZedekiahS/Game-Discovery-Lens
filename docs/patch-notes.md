# Patch notes: asking when and how something changed

The **Updates** page answers questions such as "How many times has Hyperbeam changed?" or "杂技什么时候从普通变成罕见？" about one game, Slay the Spire 2, from its official patch notes. Every answer names the version and date and links the announcement. If the notes do not say, the page says so.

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

- One game, and only what the developers wrote. A value that never changed is not in the notes.
- Loosely worded questions are the weak spot, as round 2 shows. The likely next step is a language model that interprets the question, not more rules.
- "Current values" are the last ones the notes state. An unannounced change would be missed.
- Imports are manual. Nothing polls Steam.
- Only short excerpts for the demo are in this repository. The announcements belong to Mega Crit and are downloaded by whoever runs the import.
