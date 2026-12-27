# Patch notes: asking when and how something changed

The **Updates** page has four games in API mode. Slay the Spire 2 keeps its card and relic timeline. Warhammer III also offers Workshop comparisons using the published catalog. Factorio and Stardew Valley use the same configurable importer, search and release checks. The shared multilingual encoder can reuse identical passage vectors. Each request selects one game's release archive and community index.

## Game profiles

On an existing installation with PostgreSQL running, build the API and scheduled worker together. The existing Compose service name is retained for installed systems.

```powershell
docker compose --profile warhammer up -d --no-deps --build backend warhammer-sync
docker compose logs --tail 40 warhammer-sync
```

The worker imports the two new games on first start, then checks Steam announcements every six hours and community material daily. Each game's jobs have independent checkpoints and retries. Slay the Spire 2 retains its separate import command. For a one-off refresh with the worker stopped, use `docker compose exec backend python -m app.scripts.sync_knowledge --app-id 427520` or substitute `413150`.

| Game | Try in official announcements | Wiki and guides |
| --- | --- | --- |
| [Factorio](http://localhost:5173/#player/patches?appId=427520) | What changed in the pipe GUI in 2.1.25? | [Factorio Wiki](https://wiki.factorio.com/) contributors, [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/). The importer checks revision IDs, removes markup, excludes history sections and splits articles into cited passages. Bilingual editorial notes link to the corresponding revision. |
| [Stardew Valley](http://localhost:5173/#player/patches?appId=413150) | What changed for legendary fish pond roe in 1.6.15? | Selected [Stardew Valley Wiki](https://stardewvalleywiki.com/) articles from a licensed offline release, with revision links, Chinese aliases and bilingual notes. |

Add a game with a compatible Steam feed by extending [knowledge-games.json](../catalog/patch-notes/knowledge-games.json) and adding a [source list](../catalog/patch-notes/knowledge/) named for its numeric Steam app ID. Include the allowed HTTPS domains, release title expression (version in capture group 1), beta expression, English terms with Chinese aliases and bilingual examples. A source list provides Wiki entries and guides, with optional revision-pinned MediaWiki import for sites using the supported format and license. Verify new title patterns and example questions against the actual feed before enabling a profile.

The API accepts `appId` in the query string for status and in the JSON body for search, reading, claim checks and summaries. Omitting it keeps the original defaults. New games use the existing local DeepSeek settings. Only retrieved passages enter the summary prompt. The server attaches the selected source and original excerpt. A later stable release mentioning the subject triggers a review hint. A version match alone cannot validate the advice.

### 新游戏接入与离线验收

[灯谷示例](examples/knowledge/knowledge-games.json)使用虚构的应用 ID、公告和文章，可在没有 Steam、数据库和模型的环境中检查。示例放在文档目录，线上菜单和定时同步不会加载它。先安装现有后端依赖，在仓库根目录运行以下命令。

```powershell
Set-Location backend
./.venv/Scripts/python.exe -m app.scripts.check_knowledge
./.venv/Scripts/python.exe -m app.scripts.check_knowledge --catalog ../docs/examples/knowledge --app-id 900001 --title "Lantern Valley 1.2.3 Update" --title "Lantern Valley 1.2.4 Beta" --title "Lantern Valley 1.2.4 Preview"
./.venv/Scripts/python.exe -m unittest tests.test_knowledge_catalog tests.test_knowledge_onboarding
```

预期依次识别为 `main 1.2.3`、`beta 1.2.4` 和 `ignored`。检查失败时命令返回非零状态。标题预览只展示现有解析器的判断，请用真实公告确认分支和版本。测试另外验证中英文检索、离线索引写入和游戏间隔离。

1. 复制[示例目录](examples/knowledge/)到独立的草稿目录，先替换 `knowledge-games.json` 中的 Steam App ID、中英文名和允许访问的域名。每款游戏填一项。公告规则的第一个捕获组提取两段或三段数字版本号，`betaPattern` 用于区分测试版。每个术语的别名只能指向一个英文词条。为公告、Wiki、攻略各写至少一组中英文例题。
2. 参照[示例来源](examples/knowledge/knowledge/900001.json)编写 `knowledge/<appId>.json`。条目标识使用小写字母、数字和短横线。Wiki 和攻略必须都有材料。整理笔记用自己的话写，附 HTTPS 来源、核对日期和关键词。每段先写中文并以中文标点收尾，再空一格写英文，英文以大写字母或数字开头。来源支持修订链接时，使用带数字 `oldid` 的链接。
3. 首次接入可只提供笔记。在线 MediaWiki 接入参考[异星工厂配置](../catalog/patch-notes/knowledge/427520.json)。当前导入器只支持约定的页面结构、接口路径和 CC BY-NC-SA 3.0 授权。星露谷物语的 `snapshot` 使用专用镜像，不能直接用于其他游戏。离线检查只验证配置，联网导入时再核对站点授权和修订。
4. 将 `--catalog` 指向草稿目录，带上真实的正式版、测试版和非版本公告标题进行预览。通过后把游戏条目追加到[正式注册表](../catalog/patch-notes/knowledge-games.json)，把来源文件放入[正式来源目录](../catalog/patch-notes/knowledge/)，再次运行不带参数的全目录检查。重复 ID、专用游戏保留 ID、来源冲突和缺失的必填字段都会报错。
5. 在仓库根目录按上面的 Compose 命令重建后端与同步服务，并重新构建前端或重启开发服务。同步完成后打开 `#player/patches?appId=<appId>&kind=wiki`。核对当前版本、两种语言的例题、原文和来源链接，再问一道资料没有涵盖的问题验证拒答。接入新游戏不会自动获得战锤的工坊对比功能。

### Wiki synchronization

The local import on 2026-12-25 contained 365 sources and 2,834 passages.

| Game | Imported pages | Bilingual notes | Wiki / guides including notes | Indexed passages |
| --- | ---: | ---: | ---: | ---: |
| Factorio | 103 | 24 | 102 / 25 | 1,083 |
| Stardew Valley | 215 | 23 | 147 / 91 | 1,751 |

- Factorio checks the license and current revision in batches of 25. Each changed page is fetched by revision. A failed page can keep its previous version with a cache warning. Network failures or throttling stop further requests for this run.
- Stardew Valley follows the mirror's [release manifest](https://github.com/cristinakity/offline-stardew-valley-wiki/blob/master/content-lock.json) daily. The upstream site required interactive verification. The tested [release](https://github.com/cristinakity/offline-stardew-valley-wiki/releases/tag/v2.0.0) contains a **2026-08-11** snapshot. Verified means checked against this snapshot. Changes on the live site can take longer to arrive. The first download is about 675 MB. The worker uses the Debian `zstd` executable to stream a SHA-256-verified archive and reads only selected English articles. It checks each revision link, date and license. An unchanged publication reuses indexed articles.
- For a predownloaded Stardew archive, place the publisher's `content-lock.json` and the corresponding `wiki-content-*.tar.zst` together in `/models/wiki-cache/413150/` inside the shared volume. If the public manifest cannot be checked on first use, offline entries are labeled cached. A previous successful index takes precedence. The UI reports unavailable pages separately from notes and shows the snapshot date.
- Both imports keep plain-text excerpts, titles, edit dates, contributor credits and links to the underlying revisions. See [Official Factorio Wiki attribution](https://wiki.factorio.com/Factorio:Copyrights), [Stardew content terms](https://github.com/cristinakity/offline-stardew-valley-wiki/blob/master/CONTENT-LICENSE.md) and [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/). Respect attribution, noncommercial use and share-alike terms when reusing the material. The archives, extracted articles, vectors and raw response logs stay outside Git.

### Local reranking and multi-passage answers

The Factorio and Stardew Valley profiles share the same retrieval and generation path. The local CPU cross-encoder uses the [multilingual mMARCO MiniLM model](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1) under Apache 2.0. The installer pins revision `1427fd652930e4ba29e8149678df786c240d8825` and checks SHA-256 for its [8-bit ONNX weights](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1/tree/1427fd652930e4ba29e8149678df786c240d8825/onnx) and tokenizer. The two files total about 136 MB. Run from the repository root after the initial setup.

```powershell
docker compose build backend
docker compose run --rm --no-deps backend python -m app.services.patch_notes.reranker
docker compose up -d --no-deps --force-recreate backend
```

Search runs offline and never initiates a download. With missing, damaged or unusable weights, it retains hybrid ranking and reports the reranker as inactive. The reranker scores the first 20 passages as question and passage pairs. The final order combines those logits with hybrid scores to retain name and unit constraints. Only the search cards collapse repeated articles. The answer path can select up to five eligible passages, including different sections of one article. Older Warhammer Workshop comparisons follow the original path.

With local DeepSeek enabled, try asking about the power supply and coverage of a radar in [Factorio](http://localhost:5173/#player/patches?appId=427520&kind=wiki) or the purchase price and maturity time of a pig in [Stardew Valley](http://localhost:5173/#player/patches?appId=413150&kind=wiki). A short answer can still come from a single excerpt. For multi-passage answers, each claim selects a numbered sentence. The server binds the original text, revision URL and article identity. It checks numbers, selected units, explicit properties, negation and competing item names before publishing. Invalid claims can cause abstention. For specific questions with a local model enabled, a second call to the same model compares only the chosen claims, titles and quotes with the actual question. An unsupported premise, an incomplete answer or a failed check withholds the answer. Bare article lookups and extracts without a configured model skip this call. These checks are heuristic and do not prove entailment.

#### V8 evaluation

The [new development set](../tests/fixtures/knowledge-dev-v8.json) has 40 single-passage cases, eight two-passage questions and eight unsupported questions. The [independent set](../tests/fixtures/knowledge-holdout-v8.json) has 40 single-passage questions and ten distractors, evenly split between English and Chinese. Target articles for the two new sets were partitioned by slug before authoring. The 94 older cases are regression data. The independent set was sealed before tuning and used after the retrieval, prompts, guards and scoring code were frozen. Its LF SHA-256 is `599541ec4a50cf376d6cbb8fbb2220c0ac88b019039c7fdca28cf4ea0cf1836f`.

The ablation compares keyword ranking, multilingual cosine ranking, their hybrid with article and property signals, and the same hybrid plus the cross-encoder. All variants share the corpus, query expansions, language and source kind. A retrieval hit requires the exact reviewed paragraph hash. For two-passage cases both hashes must appear. The final RAG evaluation requires matching fresh sources, quotes and target facts in the corresponding claims. Single-source extracts are included and counted separately from model responses. Service failures abort evaluation. The old and development cases do not estimate performance on unseen questions.

| Local passage ranking on the 40 answerable blind cases | Top 1 | Top 3 | Top 5 | Mean search, ms |
| --- | ---: | ---: | ---: | ---: |
| Keyword | 17 | 28 | 32 | 0.84 |
| Vector | 25 | 31 | 32 | 10.05 |
| Hybrid | 23 | 32 | 37 | 25.28 |
| Hybrid with local reranking | 31 | 40 | 40 | 367.65 |

On the 158 single-passage cases in the 200-question suite, the reranker improved exact top-one hits from 123 to 143. On the eight two-passage development cases, both targets occurred in the first five results on 5/8 for hybrid search and 6/8 with reranking. These timings were measured locally, excluding generation. They are not throughput measurements.

The first blind run exposed a refusal regression. We retained those candidate replies and tested a separate verification pass using development and older regression cases. We then froze verification and replayed the same candidates with their original citations and no answer labels. The paired results isolate filtering. Only the first run on those 50 questions was blind. A second independently authored audit of 24 new questions on different target articles was held out for a fresh end-to-end check. Its SHA-256 is `33654301459d74e588cbbb5d6fbd1f74aae9a88dc195ad63da0eb305a9b4e150`. That local audit is outside the published 200.

| Question set and pipeline | Answerable with matching evidence and facts | Correct refusals |
| --- | ---: | ---: |
| 50 blind, V7 API | 19/40 | 6/10 |
| 50 blind, V8 before separate verification | 29/40 | 1/10 |
| 50 reused, V8 paired verification | 26/40 | 10/10 |
| 24 extra, V7 API | 4/12 | 7/12 |
| 24 extra, V8 fresh end-to-end | 8/12 | 12/12 |

On the 50 reused questions, verification withheld three previously matching answers while fixing nine incorrect non-refusals. Mean time after retrieval rose from 1.68 to 2.85 seconds, adding the measured verification call to the original generation. On the separate audit, 8 of 12 supported questions received a response. All eight used local `deepseek-r1:14b` and met the rubric. Four answerable questions were refused. The audit averaged 398 ms for reranked retrieval and 2.67 s for answering after retrieval.

The metric checks reviewed paragraphs and fact patterns, not semantic equivalence. An alternative valid article or translation can miss, and matching the patterns alone cannot guarantee factual correctness. For example, B03 returned a bilingual note with the requested distance instead of the exact target paragraph. No labels were relaxed. V7 searched deduplicated articles. V8 retrieval results above count passages before deduplication.

Across all 200 cases after verification, 122/158 single-passage questions met the rubric (63 older, 33 development and 26 paired blind cases). Five of eight two-passage questions met both targets, and all 34 unsupported requests were refused. The system answered 138 questions, including 120 local model answers and 18 direct extracts. The two-passage questions belong to development, so the independent results do not establish generalization to new compound questions. Two local connection failures interrupted the older regression replay. We checked the saved prefixes and continued from the interrupted cases, counting neither failure as a refusal. The profile API now reports provider failure as HTTP 503 for retry. This error handling change did not alter successful generations, rankings, prompts or scoring.

Run with the backend image built, local models available and PostgreSQL running. To cover all 200 cases, repeat `--fixture` for `knowledge-questions.json`, `knowledge-wiki-questions.json`, `knowledge-dev-v7.json`, `knowledge-holdout-v7.json` and `knowledge-dev-v8.json` in addition to the independent set below. Omit `--answers` to measure retrieval alone. Use a new filename per run.

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_rag",
    "--fixture", "../tests/fixtures/knowledge-holdout-v8.json")
docker @run --answers --save /eval/independent.jsonl
docker @run --score /eval/independent.jsonl
```

Keep raw logs local. They contain Wiki excerpts. For the generation-only baseline and paired replay, see the V7 measurements below.

### V14 跨文章回答与条件核验

复用原有的检索、重排器、最多八段上下文与本地 DeepSeek R1 14B。整题回答不完整或未通过核验时，较长的跨文章证据现在也支持英文分问补答。两个对象共用一个问题时，分开选取各自的原句。每个子问根据对象、数值、单位与条件重排，保留语义排名第一的原句。中文问题询问英文资料里的物品时，可以附上经原句核对的英文名称。双语笔记里的泛用搜索词不再直接当作物品名称。

同一句话可能同时列出初始值和升级后的数值。对于明确排除后续升级的问法，分步生成只看适用部分，用户仍能查看完整原句。对明确写出接收设备的速率问题，检查引用是否属于该设备。还增加了能量单位、独占条件和额外产量的检查。跨文章核验同时看到整题、子问和逐句引文，区分合计和单个数值。仍需通过事实支持与问题完整性两项核验。

#### 旧题回归

使用 V13 留存的 58 题记录对照 V14 的同题重跑，覆盖 V12、V13 题集。这些旧题参与过开发。关键词和向量排名均逐题相同，混合排名 55/58 相同，重排与回答上下文 56/58 相同（V12-15、V13-07 有差异）。两版的 42 道正例都有 36 道上下文齐全。V14 在第 19 题遇到一次本地模型调用失败，从该题续跑，核对题集摘要与顺序后合并记录，未丢题或重复计分。

| 旧题 | V13 | V14 |
| --- | ---: | ---: |
| 异星工厂，证据齐全时的达标候选 | 10/20 | 14/20 |
| 异星工厂，最终达标 | 8/26 | 14/26 |
| 星露谷物语，最终达标 | 9/16 | 10/16 |
| 两款游戏，最终达标 | 17/42 | 24/42 |
| 证据不足时正确拒答 | 15/16 | 16/16 |

V12-05 现在能分清刚解锁时堆叠两层和升级后的四层。V12-07 与 V13-15 的比例及合计功率不再被误拒。V13-03 不再把汽轮机的耗量当成蒸汽机的耗量，但仍未答对。V13-01 的太阳能倍率和 V12-21 的铁匠铺问题从答对变成拒答。V13-09 仍会复述子问，缺少物品名。

#### 独立盲测

独立出题代理准备了 [32 道新题](../tests/fixtures/knowledge-holdout-v14.json)。《异星工厂》18 道跨文章正例（中文 13 道，英文 5 道），《星露谷物语》6 道（中文 4 道，英文 2 道），另有 8 道证据不足题。与原有 334 题对比，题文、目标段落哈希和文章组合均未重复。48 篇目标文章中有 8 篇首次作为考题目标。

在查看题文前冻结生成与评分代码。首次载入时发现 V14-24 两篇本地笔记缺段落序号，按封存哈希补入两个 `passage` 字段，均为第 1 段。删去这两个字段可逐字节还原原题集（LF SHA-256 `c5650e6d4e3ec394a3c8b4d4f3ee6146d24ef82716bc5b2a4982e1da7519944e`）。正式文件 LF SHA-256 为 `7413d69a056e66d299a8f2cb16796c0de66be2625f002c5757ea9d302377918c`。逐段校验了 48 条目标原文中的事实与哈希。未用新题调参或修改评分。

先跑 V14，再跑 V13（`79f5f83`）。两版共用单并发本地 DeepSeek R1 14B（`ea35dfe18182`）、评分脚本和索引（《异星工厂》`c10af342b309`，《星露谷物语》`47b68a723f36`）。沿用 [V11 的分阶段评测口径](#评测口径)，最终达标要求两项事实和指定段落的原句引用都通过评分。正例拒答计为未达标。

| 跨文章正例 | 版本 | 前八段齐全 | 上下文齐全 | 候选达标 | 最终达标 | 实际回答 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 异星工厂 | V13 | 17/18 | 17/18 | 5/18 | 5/18 | 10/18 |
| 异星工厂 | V14 | 17/18 | 17/18 | 9/18 | 9/18 | 14/18 |
| 星露谷物语 | V13 | 5/6 | 5/6 | 3/6 | 3/6 | 4/6 |
| 星露谷物语 | V14 | 5/6 | 5/6 | 4/6 | 3/6 | 4/6 |
| 两款游戏 | V13 | 22/24 | 22/24 | 8/24 | 8/24 | 14/24 |
| 两款游戏 | V14 | 22/24 | 22/24 | 13/24 | 12/24 | 18/24 |

两版各 32 题一次跑完，四路检索排名和回答上下文逐题一致。Ollama 在两版盲测中各记录了一次 2052 词元输入被截到 2048 的告警，长输入仍可能丢失信息。《异星工厂》在证据齐全的 17 题中从 5 道提升到 9 道，未生成达标候选的从 12 道降到 8 道。计入检索缺失题后，中文从 3/13 提升到 7/13，英文均为 2/5。V14-01 和 V14-13 从拒答变为能同时给出两项事实。V14-05 退步，算术运算器如何合并两条输入线的部分没有答出来。V14-03 把基础抽油量当成装插件后的产量，V14-10 把单次科技包用量当成总量。V14-28 的两个事实都已生成，但核验拒答。

两版都正确拒答 7/8。《异星工厂》均为 5/5。《星露谷物语》V14-32 不再把原箱子的容量当成新增槽位，V14-30 却把时间换算表里的 60 分钟当成翡翠复制时长。平均回答耗时从 9.02 秒增至 9.63 秒，不含检索。计时受本机负载影响，V14 盲测期间还运行了项目测试。

#### 匿名语义复核

预先安排了独立的模型复核。将两版所有有输出的 34 份回答随机打乱，隐藏版本、题号、预设答案和评分，仅凭问题、答案、标题和逐条原句判断两个子问是否都回答完整且有依据。正例拒答仍计为未通过。复核只补充说明固定评分的局限，不修改原成绩。

复核结果为《异星工厂》6/18 到 8/18，《星露谷物语》均为 2/6，合计 8/24 到 10/24。《异星工厂》两版各有 10 道和 14 道实际回答，按复核通过数除以实际回答数计算，已回答部分的正确比例从 6/10 降到 8/14。新版本答对更多，也多给出了两条未获支持的答案。样本较小，不能把本轮差值直接当作线上收益。

- V14-02 的旧回答引用储罐页给出的 5820 千瓦，等价于汽轮机页里的 5.82 兆瓦。V14-12 的旧回答也能在另一段找到 30°C 的依据。这两题旧回答通过语义复核，换到指定段落后才通过固定评分。
- V14-18 引文没有明确代词指向哪种机械臂。V14-27 两版都引用了两种奖励，却未写明对象，按提问顺序读会把两者对调。这两题虽通过固定评分，复核均不通过。
- V14-14 两版都把 Aquilo 拼成 Aquil。评审按所问的直达行星数量判为通过。这也说明复核是另一种判断，不能替代人工验收。

#### 在本机复测 V14

在有可用索引、重排器及本地 DeepSeek 的环境中，从仓库根目录执行以下命令。第一次会调用模型，第二次只检查保留的记录并重新计分。每次新运行都需给出一个未使用的日志文件名。原文、候选与日志留在本地。已公开的题目只能用于后续回归。

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_stages",
    "--fixture", "../tests/fixtures/knowledge-holdout-v14.json")
docker @run --save /eval/v14-cross.jsonl
docker @run --score /eval/v14-cross.jsonl
```

### V13 跨文章检索与对象归属

检索仍然只向回答阶段传入最多八段资料。中文复合问题现在从整题和各子问的向量排名中补足候选，允许没有中文关键词的英文原文入选。背景条件较长时，另用最后一个分句查找与子问关键词相符的段落。保留整题最靠前的五至六段，给分问和已有明确匹配留出位置。多个对象共用一个谓语时，如果关键词首选仍在重排池里但落到第八名之后，允许它进入本页。搜索和回答使用同一文章顺序。

中文分步补答时，如果前四句只来自一篇文章，且有其他来源可选，就保留前三句，加入另一篇排名最高的句子。第一步也检查明确点名的对象。单独的数值不能只靠“每天”这样的共同词关联到双语笔记。对于带编号的相近物品，在选句和检查陈述时都要核对用途属于哪个编号。询问具体时刻时，“提前打烊”一类回答不能单独过关。原文、段落和链接继续随答案返回。

#### 旧题回归

复用了 [V11 的分阶段评测口径](#评测口径)与原有评分程序。以 V12 发布时保存的 76 题回归记录和 28 题盲测记录为对照，逐题核对了两个版本的关键词和向量原始排名。104 道旧题中，54 道跨文章题的前八段双证据齐全数从 43 道增至 50 道。18 道同篇题仍全部齐全，32 道证据不足题不计入覆盖率。原先齐全的题目没有退步。

另用本地 DeepSeek R1 14B 重跑 V12 的 28 道旧题。20 道跨文章正例中，双证据齐全从 12 道增至 19 道，核验后达标从 6 道增至 9 道。其中《异星工厂》从 1/10 到 3/10，《星露谷物语》从 5/10 到 6/10。8 道证据不足题均正确拒答。V12-01 找到了石炉和货运车厢的两段证据，V12-02 能同时回答硫酸和组装机等级，V12-24 不再把杨桃的生长时间套给小牛。V12-06 不再混用两种编号原料的用途，但仍拒答，按未达标计。这些题参与过开发，单独列出。

#### 独立盲测

独立出题代理在未查看本轮实现、检索和模型输出的情况下封存了 [30 道新题](../tests/fixtures/knowledge-holdout-v13.json)。与仓库前 304 道知识库题比对，题文、目标段落哈希和文章组合都没有重复。正例覆盖 44 篇不同文章，其中 14 篇从未作为旧题目标，其余 30 篇沿用了文章但取了新段落。逐段核对了哈希及能够独立命中事实的原句。题集 LF SHA-256 为 `4252a5feccb16a7537ef47cca21319bdd6394cd83c4d5296e0f951d159e8ed68`。

《异星工厂》有 16 道跨文章正例（中文 12 道，英文 4 道），《星露谷物语》有 6 道（中文 4 道，英文 2 道）。另有 8 道只能答出一部分的干扰题。冻结后先独立测量检索，V13 比 V12 多找齐 V13-09 一题，原先齐全的 17 题都保留。未根据新题调整实现和评分。

#### 正式 14B 对照

先运行 V13，再运行 V12（`3283a67`）。评测前等待其他 GPU 任务释放显存。运行期间的知识库例行同步触发了索引一致性检查，所以正式回归从头重跑，未混入早期超时重试的记录。两版正式盲测使用相同的 DeepSeek R1 14B（模型摘要前缀 `ea35dfe18182`）、评分脚本和索引（《异星工厂》`c10af342b309`，《星露谷物语》`47b68a723f36`）。每版 30 题一次运行完成。同步前后的两轮检索逐题核对，实际送入回答流程的前八段顺序一致。

| 跨文章正例 | 版本 | 前八段齐全 | 上下文齐全 | 候选达标 | 最终达标 | 实际回答 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 异星工厂 | V12 | 11/16 | 11/16 | 6/16 | 5/16 | 8/16 |
| 异星工厂 | V13 | 12/16 | 12/16 | 6/16 | 5/16 | 7/16 |
| 星露谷物语 | V12 | 6/6 | 6/6 | 4/6 | 3/6 | 4/6 |
| 星露谷物语 | V13 | 6/6 | 6/6 | 3/6 | 3/6 | 5/6 |
| 两款游戏 | V12 | 17/22 | 17/22 | 10/22 | 8/22 | 12/22 |
| 两款游戏 | V13 | 18/22 | 18/22 | 9/22 | 8/22 | 12/22 |

固定评分下，中文仍是 5/16，英文仍是 3/6。两版都正确拒答 7/8，V13-30 仍把普通产量当作技能带来的额外产量。两版平均回答耗时分别为 4.99 秒和 5.02 秒，不含检索。

《异星工厂》有 4 题没找齐证据，6 题证据齐全但没有达标候选，1 题候选达标却被核验拒绝（V13-15）。V13-01 现在能区分两颗星球上太阳能板的发电倍率。V13-06 不再混用不同星球的产物，V13-09 补到了另一篇资料，这两题都从错答变为拒答。V13-11 仍没说清污染云必须触及什么。《星露谷物语》V13-25 从拒答变为错答，将春秋的钓鱼地点用在了夏天。

#### 匿名语义复核

这是看到总分后追加的分析。把两版有输出的 26 份回答随机打乱，隐藏版本、题号、标签与自动评分，交给一个独立模型评审代理，仅凭问题、答案和对应原句判断两问是否完整、对象及条件是否匹配。正例中未作答仍算未通过。复核结果为《异星工厂》4/16 到 6/16，两款游戏合计 7/22 到 9/22。没有修改原评分或题库。

- V13-10 的“生产型科技包”与英文原文相符，固定表达式只接受“生产科技包”等写法，因而 V13 从达标变为未达标。复核认为旧版“下一步该生产科学包”有歧义，按未通过处理。仅这一项的解释就会影响增幅。
- V13-24 的“不出圈”得到原文支持，但两版都未命中预设措辞。V13-26 则相反，两版引文均带春夏条件，无法直接确认题目所问的温室环境，故复核未通过。

这次检索覆盖有所改善，固定评分下的盲测准确率未提高。样本小，单次模型复核也有主观性，不能据此断言回答准确率已稳定提升。

#### 在本机复测 V13

在有可用索引、重排器及本地 DeepSeek 的环境中，从仓库根目录执行以下命令。第一次会调用模型，第二次只检查保留的记录并重新计分。每次新运行都需给出一个未使用的日志文件名。原文、候选与日志留在本地。已公开的题目只能用于后续回归。

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_stages",
    "--fixture", "../tests/fixtures/knowledge-holdout-v13.json")
docker @run --save /eval/v13-cross.jsonl
docker @run --score /eval/v13-cross.jsonl
```

### V12 中文跨语言生成与多步问答

中文复合问题现在按子问补充检索。在原有混合检索之外，优先补入同时获得向量和关键词检索支持的段落，减少中文别名把其他文章挤出前八段的情况。首轮仍然联合生成并核验。

当首轮没有通过且问题可拆分时，补答会按顺序处理子问。每一步在候选超过四句且本地重排可用时，用现有多语言重排器筛到四句，避免用中文词面匹配排除英文证据。模型只回答当前步骤，先前的答案用于消解指代，不能作为事实依据。每个步骤独立选择原文编号，保留原句和来源链接。对明确点名单个对象的后续子问，检查引用是否指向该对象。另检查数量答复是否给出具体值、颜色是否有对应依据。最后按完整问题做联合核验。如果某一步缺依据或未通过检查，则不发布部分结论。这个过程仍在本地运行，复用 DeepSeek R1 14B、知识库和重排器。

#### 数据与评分

[原始评分器](../backend/app/scripts/evaluate_rag.py)保持不变。[分阶段评测](../backend/app/scripts/evaluate_stages.py)增加了 `stagesByLanguage`，以题目的语言分组。检索要求两篇指定文章的指定段落均进入前八，生成要求至少一次候选中的两条陈述与引文都命中目标事实，核验后达标以实际返回给玩家的内容计分。分母包括被拒答的有依据题。另统计证据不足题的正确拒答。详见 [V11 评测口径](#评测口径)。

开发集是 V10 与 V11 的 76 道旧题，基线为 V11 发布时保存的两次完整运行，按原题序和各自校验值重新计分。V11-11 仍按旧题库的拒答标签计分。复核发现这道题存在标注歧义，知识库的另一段确实说明了地图边界的颜色，但 V11 原回答引用的那句话没有说明颜色。因此旧题拒答率不能直接等同于事实准确率。

[独立题集](../tests/fixtures/knowledge-holdout-v12.json)由独立出题代理在未查看 V12 实现、检索结果或模型回答时封存。《异星工厂》和《星露谷物语》各 14 题。20 道跨文章题包含 15 道中文题和 5 道英文题，其中 13 道中文题的两段目标原文都是英文。另有 8 道只能找到部分依据的干扰题。与仓库中原有的 276 道知识库题（200 道早期题、52 道 V10 题和 24 道 V11 题）相比，题文、目标段落和文章组合都未重复。40 篇目标文章中有 25 篇全新，另 15 篇《异星工厂》文章取了未用过的段落。题集 LF SHA-256 为 `ab6b4e7c8141e0e885ea5dcf64d3382097f99980d66dab192cc231e2bb872e2f`。

#### 开发集复测

| 题型 | 版本 | 前八段齐全 | 上下文齐全 | 候选达标 | 最终达标 | 实际回答 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 跨文章 | V11 | 29/34 | 29/34 | 18/34 | 17/34 | 20/34 |
| 跨文章 | V12 | 31/34 | 31/34 | 23/34 | 22/34 | 26/34 |
| 同篇 | V11 | 18/18 | 18/18 | 14/18 | 14/18 | 16/18 |
| 同篇 | V12 | 18/18 | 18/18 | 15/18 | 15/18 | 17/18 |

开发集的中文跨文章题从 7/17 升到 12/17，英文维持 10/17。拒答题从 23/24 变为 24/24。V11-07 现在能分别依据两篇原文回答机器供暖和蒸汽机结冰后的通行问题。R10-09 仍找不到可靠的绿洲商店打烊时间，拒答计为未达标。V11-14 混淆约会和求婚条件，V11-16 忽略采花顺序，两道英文题仍未解决。

#### 独立盲测

冻结代码后先测 V12，再以 V11 发布镜像（`2a4057a`）搭配相同评测脚本复跑。两次使用同一个本地模型和相同的两份索引，逐题对比的关键词和向量基线排名一致。已按哈希核对 40 段目标原文。模型看不到目标标签，盲测后未改实现或评分规则。

| 跨文章题 | 前八段齐全 | 上下文齐全 | 候选达标 | 最终达标 | 实际回答 | 答出且达标占实际回答 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| V11 | 11/20 | 11/20 | 4/20 | 4/20 | 7/20 | 4/7 |
| V12 | 12/20 | 12/20 | 7/20 | 6/20 | 10/20 | 6/10 |

| 题目分组 | V11 | V12 |
| --- | ---: | ---: |
| 中文跨文章 | 2/15 | 4/15 |
| 其中两段原文均为英文 | 1/13 | 3/13 |
| 英文跨文章 | 2/5 | 2/5 |
| 多步题 | 3/14 | 5/14 |
| 其中中文多步题 | 2/12 | 4/12 |
| 《异星工厂》跨文章 | 1/10 | 1/10 |
| 《星露谷物语》跨文章 | 3/10 | 5/10 |
| 证据不足时正确拒答 | 7/8 | 8/8 |

分组有重叠。两段英文原文组为中文正例中除 V12-02、15 外的 13 题。多步组由出题代理预先标记，包含依赖前置条件或前后步骤的场景，题号为 V12-01、02、06、07、08、09、10、15、16、17、18、19、20、24。多步组两版均有 9/14 题检索齐全，候选达标从 3/14 到 6/14。

两道新增达标题都来自《星露谷物语》。V12-16 首轮只回答如何取得头骨钥匙，补答结合第二篇资料说明下矿越深越容易找到铱矿石。V12-18 首轮误选了建造畜棚的总价，补答分别引用升级所需的两天和购买山羊的 4,000 金。原先达标的四题都保留了。V12-25 不再猜测鹦鹉标注核桃位置的费用。样本小，两道增量不足以证明对不同游戏都有稳定提升。

V12 有 8 题没有检索齐两段目标资料，5 题有资料但没有达标候选，1 题候选达标却未通过核验（V12-07 的两组比例）。实际作答中仍有四题未达标。V12-02 漏答所需的酸，V12-06 将原句中铀-235 的用途套给铀-238，V12-23 只说周五提前打烊，V12-24 把杨桃生长时间错用作小牛成熟时间。引文可追溯仍不足以保证对象正确或完整回答了所有子问。

| 28 题平均耗时（秒） | 重排检索 | 生成及选句 | 核验 | 回答合计（不含检索） |
| --- | ---: | ---: | ---: | ---: |
| V11 | 0.51 | 2.75 | 1.42 | 4.17 |
| V12 | 0.52 | 3.44 | 1.37 | 4.81 |

#### 在本机复测 V12

在有可用索引、重排器及本地 DeepSeek 的环境中，从仓库根目录执行以下命令。第一次会调用模型，第二次只检查保留的记录并重新计分。每次新运行都需给出一个未使用的日志文件名。原文、候选与日志留在本地。已公开的题目只能用于后续回归。

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_stages",
    "--fixture", "../tests/fixtures/knowledge-holdout-v12.json")
docker @run --save /eval/v12-cross.jsonl
docker @run --score /eval/v12-cross.jsonl
```

### V11 跨文章问答与分阶段评测

复合问题可以在同一游戏、同一资料分类内引用不同文章。系统识别中英文子问和共用同一个属性的比较问题，保留完整问题重排后的前六段，再交替补入各子问的混合检索结果。第二问可以隐含另一篇文章的主题。回答阶段保留当页最多八个有效段落，继续排除过期资料。

生成先区分对象和属性。后续子问没有提到新对象时，先保留主条目的多个段落，若证据不足，允许从当页其他文章补答。显式比较多个对象时，优先并列各篇排名最高的候选段落。补答仍需单独核验。相同的答案值会保留各自的对象和出处。核验按对象比对陈述和引文，检查动作方向与特殊日期，避免把充电时间当放电时间，或把节日营业时间当作日常营业时间。

#### 评测口径

[分阶段评测脚本](../backend/app/scripts/evaluate_stages.py)在离线运行中记录原检索和回答流程，复用[原始评分规则](../backend/app/scripts/evaluate_rag.py)。比较的是有两个指定段落、两个不同文章标识的题。每次尝试的候选和核验结果分开记录，每道题只计一次。

1. **检索**检查两个指定段落的文章标识和内容哈希是否都在可用的前八段中。“上下文”进一步检查生成器的候选池是否保留了它们。模型单次提示词可以只使用池中部分句子。
2. **生成**统计至少一次候选通过原句、数字等静态检查，且两项事实、对应陈述和引文均符合固定评分规则的题数。选句和静态检查损失计入这一步。
3. **核验**统计最终获准返回并达标的题数。区分核验拒绝和未送核验的重复或超时补答。指定段落和关键词是近似指标，达标不能排除全部语义错误。拒答题要求正文、来源和引文全部为空。模型故障中止该题，不能计作拒答。

开发集使用 V10 的三组共 52 题，包括 18 道跨文章题、18 道同篇题和 16 道拒答题。独立出题者在未接触 V11 实现、检索排名及回答的情况下封存了[24 道新题](../tests/fixtures/knowledge-holdout-v11.json)，其中 16 道跨文章题，8 道证据不足题（6 道只能回答一部分）。《异星工厂》和《星露谷物语》各 12 题，中英各半。32 篇正例目标文章互不重复，与此前 276 题的目标文章和段落均无重叠。题集 LF SHA-256 为 `79a8653a38815a25650e0310d08992abaaca451f277db06bd65b131fd44928c4`。

发布版冻结后先跑 V11，再用 V10 镜像和同一评测脚本作对照。两版使用相同的本地 DeepSeek R1 14B 和知识库快照，模型输入不含题目标签。以下按每组全部有依据题计分，拒答计为未达标。

| 题组 | 版本 | 前八段检索齐全 | 上下文齐全 | 至少一次生成达标 | 核验后达标 | 实际作答 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 开发集跨篇 | V10 | 14/18 | 11/18 | 5/18 | 5/18 | 5/18 |
| 开发集跨篇 | V11 | 15/18 | 15/18 | 13/18 | 12/18 | 12/18 |
| 开发集同篇 | V10 | 18/18 | 17/18 | 13/18 | 13/18 | 16/18 |
| 开发集同篇 | V11 | 18/18 | 18/18 | 14/18 | 14/18 | 16/18 |
| 独立盲测跨篇 | V10 | 13/16 | 9/16 | 5/16 | 4/16 | 8/16 |
| 独立盲测跨篇 | V11 | 14/16 | 14/16 | 5/16 | 5/16 | 8/16 |

开发集的 16 道拒答题两版全部正确拒答。V11 跨篇未达标的 6 道中，3 道检索未齐，2 道未生成达标候选，1 道已有达标候选却被核验拦截（V10-04）。原先选错充电方向和特殊营业时间的两个开发案例（R10-04、R10-09）现在拒答，仍算未命中。V10 开发集因本地显存竞争中断，校验已完成记录的题号和题集哈希后，在同权重的本地实例上从首个未完成题续跑。开发集耗时不宜直接比较。

独立盲测中，V11 的 16 道有依据题有 2 道检索未齐、9 道保留了双证据却未生成达标候选。达标候选被核验拦下的题数从 1 降到 0。两版各有 8 道实际作答，达标比例从 4/8 变为 5/8。按全部有依据题计算，从 25% 提高到 31.25%。检索和上下文改善没有转化为更多达标候选，主要损失仍在选句和生成环节。

按同题配对看，V11-02、04、18 新达标，V11-07、19 从达标转为拒答。英文从 1/8 升到 4/8，中文从 3/8 降到 1/8。样本较小，净增一题不足以证明两种语言都能稳定提升。题集未用于改动实现或评分规则。

独立盲测中两版都正确拒答 7/8。V11-11 的引文没有说明地图边界颜色，两版仍然给出了颜色。V11 有依据题中另有三份回答未达标，V11-03 漏掉惩罚数值，V11-14 把求婚与开始约会的条件混淆，V11-16 忽略了采花先后顺序。通过核验仍可能出现这些错误。

| 24 题平均耗时（秒） | 重排检索 | 生成 | 核验 | 检索后总耗时 |
| --- | ---: | ---: | ---: | ---: |
| V10 | 0.61 | 2.89 | 2.21 | 5.10 |
| V11 | 0.55 | 2.74 | 1.96 | 4.70 |

耗时按全部 24 题统计，包含拒答及重试。检索只计生产使用的重排路径，生成和核验分别累计各次尝试。实际耗时受显存和负载影响。

#### 在本机复测

在有可用索引、重排器及本地 DeepSeek 的环境中，从仓库根目录执行以下命令。第一次会调用模型，第二次只检查保留的记录并重新计分。每次新运行都需给出一个未使用的日志文件名。原文、候选与日志留在本地。已公开的题目只能用于后续回归。

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_stages",
    "--fixture", "../tests/fixtures/knowledge-holdout-v11.json")
docker @run --save /eval/v11-cross.jsonl
docker @run --score /eval/v11-cross.jsonl
```

### V10 多段落回答与误拒答复测

检索保留完整问题的前六段，并对有明确边界的子问补充检索。第二个主题即使在第一轮排名靠后，也有机会进入八段候选。生成时先看完整问题。核验时允许多个引用合起来回答不同部分，同时要求每项陈述都能从自己的原文推出。对翻译、同义词、代词和简短直接回答采用同一标准。

如果复合问题首轮没有通过且还有未引用的证据，系统最多再选择一次原句。能对齐关键词时为各子问筛选候选句，跨语言没有字面匹配时保留上下文。补答必须重新通过核验。模型故障返回可重试错误。检索、生成、核验仅使用本地模型。

#### 评测方法

沿用 V8 的 [评分脚本](../backend/app/scripts/evaluate_rag.py)。每道双段落题需要两处指定段落的来源标识、文本哈希和原句，且对应陈述及引文都必须命中目标事实。拒答需要正文、引文和来源均为空。指标按全部有依据题计算，拒答也计为未命中。其他正确来源或同义转述有可能未达标。

[第一组 24 道新题](../tests/fixtures/knowledge-holdout-v10.json)含 16 道双段落题、8 道干扰题。题目和目标文章与旧 224 题分开，LF SHA-256 为 `85a31a2f41ae32718e8694ed126dbeee487c048294d2bfd8b4110ecaf58a8c15`。首轮独立测完后发现购买价和转卖价可能混淆，跨文章的简短回答也可能缺少对应物品名。修订版在选句和答复阶段区分买卖方向，并用来源标题标明不同条目的短答案。保留第一次计分结果，不用修复后的复测覆盖它。

[第二组 16 道新题](../tests/fixtures/knowledge-audit-v10.json)使用前 248 题均未涉及的目标文章。12 道双段落题各有 6 道同篇题和跨篇题，另有 4 道干扰题。LF SHA-256 为 `145003048db448fb260c0cacefae0521d411521153310fbcf0fe64d260c3c554`。第二组有一道无依据题把普通的增值误解为产量翻倍。发布版进一步校验中英文倍率表达，也修正了比较类问题中不相关的 Wiki 可能挤掉首位整理笔记的问题。

[发布前 12 道未见题](../tests/fixtures/knowledge-release-v10.json)与此前 264 题的题目、目标文章和段落无重叠，包含 8 道双段落题和 4 道干扰题。LF SHA-256 为 `01bb237957b705fd9691da6b4825a76a05b6260428c619354080e3aa07f40e0d`。三个题集均由独立出题者在看不到搜索和回答输出的情况下编写，每组中英文各半，两款游戏各半。封存题目并冻结对应版本后，先跑候选版本再跑 V9 镜像，使用相同的本地知识库、DeepSeek R1 14B 和评分脚本。题目标签不进入推理输入。

| 评测集 | 版本 | 同一文章两段达标 | 跨文章两段达标 | 有依据题实际作答 | 正确拒答 |
| --- | --- | ---: | ---: | ---: | ---: |
| 首轮 24 题 | V9 | 3/8 | 1/8 | 6/16 | 8/8 |
| 首轮 24 题 | V10 首版 | 5/8 | 3/8 | 10/16 | 8/8 |
| 第二组 16 题 | V9 | 3/6 | 0/6 | 4/12 | 4/4 |
| 第二组 16 题 | V10 修订版 | 4/6 | 1/6 | 6/12 | 3/4 |
| 发布前 12 题 | V9 | 1/4 | 0/4 | 2/8 | 4/4 |
| 发布前 12 题 | V10 发布版 | 3/4 | 0/4 | 4/8 | 4/4 |

发布前 12 题是最终代码的独立盲测。8 道有依据题中，双段落达标数由 1 增至 3，拒答从 6 道降到 4 道。两版都在 R10-01 中只答了平台边缘，遗漏南侧这一条件。V10 的 4 道跨文章题全部拒答，其中 R10-03、R10-04 各有一个目标段落没有进入前八，R10-09、R10-10 在前八段中已有两处指定证据，仍未输出答案。两版均正确拒答了 4 道干扰题。样本较小，提升集中在同篇问题，不能据此推断所有跨文章问题的准确率。此次模型由 CPU 和 GPU 共同运行，12 题检索后的平均回答耗时从 15.96 秒增至 21.39 秒。

前两组测完后参与了修订，因此三个阶段的成绩分开报告。V10-17 的购买价、V10-18 的原料对应关系和 A10-15 的无依据翻倍说法，分别在修复后单题复测通过。旧题库的 8 道多段落开发题从 5 道达标提升到 8 道，包含同篇 6 道、跨篇 2 道。本轮未重跑旧题库全部 200 题。

旧题另外用来检查误拒。在 V8 保存的 200 题候选答案中，有 12 份本已满足证据和关键事实标准，随后被 V9 沿用的核验规则拒绝。只替换核验步骤、保持候选及引用不变，开发实验中有 10 份恢复通过，另有两份仍然拒答。这是针对已知问题的配对分析。未把它计入独立盲测，也没有调整评分表达式。比如首轮 V10-13 的“采集等级4”没有匹配原先规定的“4级”，因此未计达标。

在已有后端和模型的本机环境中，从仓库根目录用以下命令复测最终题集。把 `knowledge-release-v10.json` 换成 `knowledge-holdout-v10.json` 或 `knowledge-audit-v10.json` 可跑前两组题，此时应作为回归测试。每次使用新的输出文件，原文日志保留在本地。

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
docker compose run --rm --no-deps -T -v "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro" -v "${PWD}/backend/.models/evaluation:/eval" backend python -m app.scripts.evaluate_rag --fixture ../tests/fixtures/knowledge-release-v10.json --answers --save /eval/v10-release.jsonl
```

### Community answer evaluation

The V6 and V7 benchmarks below describe earlier releases. Search combined keyword and multilingual vector ranks. Complete item names and evidence for the requested property help separate similar passages. A short matching excerpt can answer a factual question directly. Other requests in those releases used local DeepSeek on the leading eligible passage, with server-side checks on sentence identity, numbers and units. A well-matched bilingual note can also serve as a fallback. The UI labels extracts and generated answers separately. Stale or outdated leading evidence does not produce an answer.

On the host, from `backend` with the Python environment active and the local API running, use a **new** output filename for each run.

```powershell
python -m app.scripts.evaluate_knowledge --save .models/notes-v6.jsonl
python -m app.scripts.evaluate_knowledge --score .models/notes-v6.jsonl
python -m app.scripts.evaluate_knowledge --fixture ../tests/fixtures/knowledge-wiki-questions.json --save .models/wiki-v6.jsonl
```

With local `deepseek-r1:14b`, the [36 fixed cases](../tests/fixtures/knowledge-questions.json) cover 28 answerable bilingual questions and 8 unsupported requests. The first two rows use identical V5 indexes with 23 notes. The [10 additional Wiki questions](../tests/fixtures/knowledge-wiki-questions.json) test newly imported texts. Their [reviewed paragraph hashes](../tests/fixtures/knowledge-wiki-passages.json) pin the target passages without publishing article text. If the source changes, review mismatches before comparing scores.

| Run | Target at rank 1 | Target in top 3 | Correct facts with citation | Unsupported left empty |
| --- | ---: | ---: | ---: | ---: |
| V5 (`6c2764c`), original indexes | 26/28 | 26/28 | 13/28 | 8/8 |
| V6, original indexes | 28/28 | 28/28 | 28/28 | 8/8 |
| V6, expanded indexes | 28/28 | 28/28 | 28/28 | 8/8 |
| Additional Wiki questions, first expanded trial | 5/10 | 6/10 | 3/10 | — |
| Additional Wiki questions, final expanded trial | 9/10 | 9/10 | 9/10 | — |

Scoring requires the expected fresh article and paragraph, a verbatim quote inside that paragraph and all specified facts in both quote and answer. Empty responses count only for unsupported questions. Transport errors abort the run. On the expanded indexes 25 of the 28 original correct answers were extracts, 3 were generated. Of the 9 additional correct answers, 3 were extracts and 6 were generated. W09 retrieved a passage about tree stumps instead of the entrance to the Secret Woods and returned no answer. These are small development sets used to tune retrieval. Pattern checks can miss semantic errors and cannot establish general accuracy or model-only accuracy.

### Local DeepSeek generation evaluation

The V7 suite had **94 questions**. The existing 46 cases remain regression checks. The [20 development cases](../tests/fixtures/knowledge-dev-v7.json) and the [28 blind cases](../tests/fixtures/knowledge-holdout-v7.json) use disjoint sets of target articles. The blind questions were written independently against stored sources. Retrieval, prompts and grading were frozen before opening the blind results. Treat this set as regression data for future work. Future independent measurements need fresh questions.

The generation runner calls the local sentence writer directly. Neither an automatic excerpt nor a fallback can earn points. The writer chooses a sentence and produces an answer or leaves the text empty. A server-side check binds the citation to the chosen sentence. The model sometimes reproduces it exactly. Those cases are counted separately in the output. A provider error stops the experiment.

- **Fixed evidence** isolates generation. Supply the reviewed paragraph for each supported case. Supply a real retrieved distractor for each unsupported question. Replay the same cards from the baseline file for the candidate. Fingerprints check article, question, requested language and paragraph identity. The model receives no expected answers, patterns or sentence labels identifying which sentence is correct.
- **Retrieved evidence** feeds the highest-ranked passage from each version into the same generation-only path. It measures the effect of ranking errors. The regular UI can additionally choose a short source excerpt.
- **Automatic grading** requires the expected fresh paragraph, a cited substring and all expected facts in both answer and quote. Abstention on a supported case scores zero. An unsupported case earns credit only for an empty response. This rule can reject correct alternative evidence and accept a reversal of meaning.

Runs used the same local `deepseek-r1:14b`, temperature 0, same two community indexes and V6 baseline `a177fad`. The fixed blind set SHA-256 with LF endings is `99101443c4908428df670589aceef94188132c797d141dc07d7b6726daec8b72`. All 28 fixed input fingerprints matched across versions.

| Automatic check | V6 | V7 |
| --- | ---: | ---: |
| Development, fixed evidence | 7/16 | 15/16 |
| Blind, fixed evidence | 19/24 | 24/24 |
| Of those passes, model repeated the quote verbatim | 9 | 6 |
| Blind, fixed distractors left unanswered | 4/4 | 3/4 |
| Blind, target paragraph ranked first | 20/24 | 17/24 |
| Blind, retrieved evidence | 15/24 | 17/24 |
| Blind, retrieved distractors left unanswered | 4/4 | 4/4 |

The old API regression sets scored 27/28 on bilingual facts, 8/8 on abstentions and 10/10 on Wiki facts. K06 correctly identified regular rail signals, but the answer omitted the word “exit” required by the original pattern. The regular UI uses a mix of excerpts and model outputs. W09 now cites the entrance paragraph in Secret Woods and answers that at least a Steel Axe is required. A weak vector match just above the general recall cutoff no longer overrides the lead paragraph of an explicitly named article.

#### Answer and citation review

A separate reading of each answer and its cited sentence required a correct answer, no material false addition and evidence that actually supports the requested fact. An alternative passage could qualify. The original automatic scores and all question patterns were left unchanged.

| Blind review | V6 | V7 |
| --- | ---: | ---: |
| Fixed evidence | 18/24 (75.0%) | 23/24 (95.8%) |
| Retrieved evidence | 15/24 (62.5%) | 18/24 (75.0%) |

- With fixed evidence V6 missed H05, H06, H17, H18, H22 and H24. H17 added an incorrect location. H24 cited a farm to support an answer about a mountain lake. H25 correctly gave six hours despite a Chinese classifier missing from the pattern.
- V7 missed H02 by reversing the reason for hiding settings. On the separate negative set H28 confused a purchase price with a weekly rental fee. This is a decline in abstention on fixed distractors.
- With retrieval V6 also missed H11, H15 and H20. V7 missed H02, H06, H10, H15, H18 and H20. H15 cited a condition on accumulating mastery points instead of the entrance requirement. H08 and H11 were supported by other passages. The lower first-passage hit rate is a remaining retrieval limitation. These results were recorded after the freeze and did not drive prompt changes.

#### Reproducing a run

Run the benchmark from the repository root with an initialized local API stack, a configured local model and a built backend image. Use fresh output filenames. Raw logs include Wiki excerpts and stay in the ignored model directory.

```powershell
New-Item -ItemType Directory -Force backend/.models/evaluation | Out-Null
$run = @("compose", "run", "--rm", "--no-deps", "-T",
    "-v", "${PWD}/tests/fixtures:/workspace/tests/fixtures:ro",
    "-v", "${PWD}/backend/app/scripts:/workspace/backend/app/scripts:ro",
    "-v", "${PWD}/backend/.models/evaluation:/eval",
    "backend", "python", "-m", "app.scripts.evaluate_generation",
    "--fixture", "../tests/fixtures/knowledge-holdout-v7.json")
docker @run --save /eval/fixed.jsonl
docker @run --mode retrieved --save /eval/retrieved.jsonl
docker @run --score /eval/fixed.jsonl
# After building a different candidate with the same local model
docker @run --replay /eval/fixed.jsonl --save /eval/paired.jsonl
```

The script mount allows the same evaluator to run against the previous backend image before rebuilding. Replace `holdout` with `dev` for tuning. These are small bilingual samples from two games. Do not extrapolate to other games or arbitrary queries.

## Warhammer III

On an existing installation, run the following commands from the repository root. The optional `--include-details` flag follows supported links from Steam to Creative Assembly's own release articles. Without it, the import uses Steam alone. Unavailable articles are logged and earlier copies are kept.

```powershell
docker compose up -d --build --no-deps backend
docker compose exec backend python -m app.scripts.sync_patch_notes --app-id 1142710 --include-details
```

Open [the local knowledge base](http://localhost:5173/#player/patches?appId=1142710) in API mode. Click a release on the timeline or ask a question such as “6.0.1 对溅射攻击做了什么改动？” or “Did 5.3.1 fix the Steam Tank failing to fire after melee combat?”. The search filters by version and branch before combining keyword and multilingual vector matches. A [bilingual glossary](../catalog/patch-notes/warhammer-3.json) expands faction, unit and mechanic names. Identical passage hashes can be shared across games. Updating one game retains passages referenced by the other.

The official [Steam announcements](https://store.steampowered.com/news/app/1142710) include summaries as well as full hotfix notes. Some early releases have only highlights. When an entry comes from a linked article its citation leads to that article. A version number on a beta post alone does not establish that a change shipped. The system checks for explicit rollout wording and matching text before marking an individual change as carried over. The notes cannot establish whether an entire guide, build or mod works today.

### Community sources

After the first official import, start the dedicated worker on a running installation.

```powershell
docker compose --profile warhammer up -d --build warhammer-sync
docker compose logs --tail 40 warhammer-sync
```

The worker checks Steam every six hours, revisits linked developer articles from the last 90 days and refreshes community sources daily. The page shows the latest stable release **on file**, independent of the player's installed game. Expand the sync status to see the last successful run and next check in local time. Missed jobs run when the worker resumes. The scheduler stores its state in the model volume and retries a failed job after an hour. Official and community imports run independently. When updating the application, rebuild both `backend` and `warhammer-sync` so they use the same code and catalogs.

For a manual refresh, stop the worker with `docker compose stop warhammer-sync`, run the official import above and `docker compose --profile warhammer run --rm --no-deps warhammer-sync python -m app.scripts.sync_warhammer_sources`, then start the worker again. A cold import takes several minutes. The next import checks Wiki revision IDs in batches and reuses unchanged text and vectors. The worker uses the cached multilingual model with two encoding threads, without hosted AI calls.

* [Wiki](http://localhost:5173/#player/patches?appId=1142710&kind=wiki) searches selected [Total War: WARHAMMER Wiki](https://totalwarwarhammer.fandom.com/) pages. Entries link to the revision used. The text is split by section and passage, with contributor attribution under [CC BY-NC-SA](https://www.fandom.com/licensing). Observe the noncommercial and share-alike terms for reuse.
* [Guide bodies](http://localhost:5173/#player/patches?appId=1142710&kind=guide&body=1) include Strategy pages and sections from the Wiki, plus selected campaign and multiplayer chapters for nine Warhammer III factions. The [2d4chan contributors](https://2d4chan.org/wiki/2d4chan:Copyrights) license their work under [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/). The importer removes markup, skips unrelated passages and splits selected chapters into sections. Each card links to the source revision. Expand a multi-passage entry to read the indexed text in order, eight passages at a time.
* [All guides](http://localhost:5173/#player/patches?appId=1142710&kind=guide) also includes Steam descriptions and [editorial digests](../catalog/patch-notes/warhammer-digests.json). A Steam guide body replaces its description when available. A rate limit pauses new body requests across restarts. Cached chapters retain their original dates. The guide checker accepts one passage of up to 800 characters and an optional game version. Pasted claims stay out of the URL, the local model and the search index.
* [Mod compatibility](http://localhost:5173/#player/patches?appId=1142710&kind=mod) compares two of the [selected Workshop items](../catalog/patch-notes/warhammer-workshop.json). The [Steam metadata API](https://partner.steamgames.com/doc/webapi/ISteamRemoteStorage#GetPublishedFileDetails) provides titles, dates and descriptions. The catalog supplies author names, aliases and manually checked requirements missing from descriptions. Both directions are checked for dependencies, conflicts, required patches and explicit compatibility. A version warning indicates an older declaration or pending update. A mod's own version and its upload date cannot establish support.

The initial v3 Workshop selection covers 91 items. For example, [Legions of Nagash and SFO](http://localhost:5173/#player/patches?appId=1142710&kind=mod&mod=mod%3A3293001739&other=mod%3A2792731173) have a listed adaptation. The catalog links patches for specific pairs. Check the author instructions before choosing among alternatives. An unavailable cached item cannot confirm compatibility. No mods are downloaded or activated.

Workshop comparisons use public catalog entries, including named requirements, support statements and related patches. The application does not inspect the installed game, local packs or launch configuration.

### Guide refresh on Docker Desktop

The worker mounts `backend/.models/warhammer-public` read-only. If the container cannot reach 2d4chan over HTTPS, the Windows host can publish the public MediaWiki response there. Run these commands once from the project root and restart the local frontend to enable periodic checks while it runs.

```powershell
Set-Location backend
./.venv/Scripts/python.exe -m app.scripts.refresh_warhammer_tactics
New-Item -ItemType File -Path .models/warhammer-public/sync-enabled -Force
Set-Location ..
```

The host checks every six hours and reuses successful downloads for 18 hours. The worker validates the license and article revisions again and accepts snapshots up to 26 hours old. An invalid host response falls back to direct HTTPS. If neither source succeeds the previous chapters remain available.

Steam Web requests are spaced five seconds apart. A 429 or 503 pauses that source for Retry-After or, without a valid deadline, 24 hours. The next scheduled refresh after that deadline starts at the next guide. Unchanged chapters and known image-only guides are skipped. For authorized Web API access, set the optional `GDL_STEAM_WEB_API_KEY` locally before starting the worker. The key goes only to the Steam chapter endpoint. Without a key the worker uses public pages.

During a pause the worker can import a locally saved public guide from `backend/.models/warhammer-public/steam-guides/<numeric-id>.html` (UTF-8, up to 4 MiB). Use a guide already listed in the app. The title and original Steam URL must match. Offline chapters are marked as cached with unknown date and version. The next successful online refresh replaces them. Keep saved pages private and outside version control.

The checker compares the **selected passage** with the official main branch. The [23 mechanic rules](../backend/app/services/patch_notes/freshness.py) require a recognisable claim and its corresponding official change. The [stat checker](../backend/app/services/patch_notes/battle_stats.py) reads explicit changes for 36 attributes from imported notes. It separates unit variants, campaign and multiplayer prices and checks later revisions. Try “妙影龙形态的近战攻击是60”, “Thunderbarge armour is 120” or “坐骑需要消耗技能点解锁”. Use a single unqualified statement for best results. The checker cannot verify every paraphrase, modded value or conditional bonus. A later mention of the subject may warrant review, while an old date alone cannot establish obsolescence.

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
