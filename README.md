# Game Discovery Lens · 游戏棱镜

**From a Java database course project to a reliable bilingual web application.**

**从 Java 数据库课程项目，到注重可靠性的中英文 Web 应用。**

React · TypeScript · FastAPI · PostgreSQL · optional DeepSeek / 可选 DeepSeek

**Portfolio version — the core was completed on 2026-11-16; search by feel and answers about patch notes were added in December 2026.**

**作品集版本——核心功能于 2026-11-16 完成，2026 年 12 月新增“按感觉找游戏”和“版本情报”。** 本项目用于展示重构、验证与问题处理能力，不继续扩展为正式商业产品。

[CI / 自动检查](https://github.com/ZedekiahS/Game-Discovery-Lens/actions) · [Case study / 工程案例](docs/case-study.md) · [Architecture / 架构](docs/architecture.md) · [Final verification / 收尾验证](docs/verification/portfolio-freeze-2026-11-16.md)

## Read in your language / 选择阅读语言

[中文](#gdl-zh) · [English](#gdl-en)

Click a language heading below to expand or collapse it **on this page**. English is open initially.

点击下方语言标题即可在**本页展开或收起**，无需打开另一个语言文件。英文默认展开；两种语言可以同时展开。

<a name="gdl-zh"></a>
<details>
<summary><strong>中文 — 项目背景、重构过程、仓库结构与运行方式</strong></summary>

## 这是什么项目

游戏棱镜是一个中英文游戏发现作品集应用，包含 80 款样例游戏。玩家可以发现游戏、搜索、建立收藏夹、记录想玩／在玩／已玩、表达喜好并保存笔记；玩家画像和首页推荐依据这些明确记录生成。开发者视角提供目录概览和作品对照。两个入口是浏览视角，不会授予不同的账号权限。

这不是实时商店或市场研究服务。目录价格、评分、评价数、拥有量和营收是已标识的合成演示值；玩法摘要和编辑标签另有来源与核对日期。应用内的中文／English 按钮可以直接切换界面语言并保留当前页面状态，与这里的 README 折叠阅读是两件事。

## 原来怎么做，后来怎么改

项目起点是 **Java Swing + SQL Server 的小组课程作业**，包含玩家／开发者界面、游戏数据、购买、评论、礼包和代金券等数据库业务。后续曾以 ArcadeIQ 整理为作品集，现名 Game Discovery Lens；历史资料中的 GameSniper、GameRate 和 ArcadeIQ 名称保留其当时语境。

现代版沿用游戏领域和部分业务概念，重新实现了浏览器前端、HTTP API 与 PostgreSQL 数据模型。它独立运行，既不是简单改名，也不是将旧 Java 代码逐行自动翻译成网页。旧功能没有全部迁入现代版。

| 方面 | 原课程实现（保留的历史代码） | 现代作品集实现 |
| --- | --- | --- |
| 页面与调用 | Java Swing 窗口，经 JDBC 调用数据库和存储过程 | React/TypeScript 页面，经服务适配器调用 FastAPI；另有不依赖后端的浏览器体验模式 |
| 数据库 | SQL Server 表、视图、SQL 迁移和存储过程 | PostgreSQL、SQLAlchemy 与 Alembic 迁移；不是旧学校数据库的在线搬迁 |
| 产品范围 | 游戏数据库／市场交易类课程业务 | 聚焦发现、搜索、个人收藏、游玩记录、笔记、偏好与研究参考 |
| 私人数据边界 | 桌面服务连接数据库，业务逻辑分布在 Java 与 SQL 中 | 后端从 bearer token 确定 owner；旧账号响应、跨标签会话和私人草稿分别隔离 |
| 搜索与推荐 | Java 界面和数据库查询 | 中英文有限规则搜索、可编辑条件、URL 恢复；推荐由明确记录推导；可选模型只解释查询 |
| 保存与并发 | 原有课程业务及数据库过程 | 记录／偏好条件写入，拒绝陈旧覆盖；保留草稿，未知写入结果先读取核对，不自动重放 |
| 交付验证 | 历史启动脚本、导入工具和课程资料 | 单元/UI 测试、隔离 PostgreSQL 集成测试、真实 API 浏览器流程、Docker 构建产物验证与 Computer Use |

**实际改造顺序：**整理并保留旧实现 → 建立现代 Web 页面与 API → 补账号所有权、收藏与个人记录 → 统一搜索、标签语义和来源说明 → 完善状态恢复、并发保护与缓存 → 验证真实构建产物 → 修复注册点击问题并完成文档收尾。各阶段的错误、修正和证据保留在 [工程案例](docs/case-study.md)、[迁移状态](docs/migration-plan.md) 与 `docs/verification/`，不是每个阶段都只做了“重命名”。

## 按感觉找游戏

在玩家的搜索框里输入“像泰拉瑞亚，但更阴暗”，会得到最多 5 款游戏，每款附上与参考游戏的共同点、提到“阴暗”的评论比例，以及玩家评论原话。支持更阴暗、更温馨、更难、更简单，中英文都可以；体验模式同样能用。

数据是离线算好的：`tools/vibe-index/` 从 Steam 官方接口取 500 款游戏的 187,792 条英文评论，用本地模型转成向量，再压缩成随代码发布的 `catalog/vibe-index.json`。查询时不联网，也不调用大模型。做法、评测成绩和已知问题见 [说明](tools/vibe-index/README.md)。

**任意一句话也能搜。** 例如“和朋友一起联机，被怪物吓得大叫”：按意思和 973,617 句玩家评论比较，列出最接近的 5 款游戏和玩家原话，中文可以直接搜英文评论。句子存在 PostgreSQL 里，用 pgvector 的 HNSW 索引查找，一次约 5 到 11 毫秒，逐句比较要约 500 毫秒。在一台 4 核机器上压测，优化前每秒 60 次请求就会让接口彻底卡死，优化后每秒 200 次仍有 95% 在 0.25 秒内答完。没参与调参的 24 句里，前 5 款符合要求的比例是英文 73%、中文 65%（随便挑是 6%）。体验模式只存了几句示例；要用自己的话搜，先启动后端，再导入评论（需要联网，不需要密钥，全部导入约占 2 GB 磁盘）：

```powershell
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.sync_reviews --games 60
```

去掉 `--games 60` 就是全部 500 款，可以随时中断再继续。做法、索引对比、压测过程和已知问题见 [整句搜评论](docs/review-search.md)。

可以单独开启 [DeepSeek 评论推荐理由](docs/review-search.md#optional-deepseek-recommendations)，在本机用 Ollama 运行，也可以接入云端 API。页面先显示检索到的游戏和评论，再补充带编号引用的中英文推荐理由。生成失败时仍可查看玩家原话。上面的性能数据只衡量检索。

## 作者范围与 AI 的作用

原课程部分是**小组成果**，归属原项目团队。作品集展示重点是维护者在其后的个人重构阶段主导需求、范围取舍、技术方案与验收，使用 Codex 等 AI 编码工具辅助分析、实现、测试、排错和文档，并通过可重复检查与交互复核核对结果。维护者对工程决策、变更复核、验证及最终交付负责；现代实现包含 AI 辅助编写的代码与测试。

**AI 辅助开发**与**程序中的 AI 功能**不同：前者是上述开发方法；后者是可选 DeepSeek 搜索解释器，将自然语言转成受约束的查询条件，再由应用执行数据库查询。模型不直接执行 SQL、不修改私人记录，也不是所有推荐和洞察的来源。规则回退有明确来源标识。没有密钥也能体验并运行自动测试。

## 仓库怎么读

| 路径 | 用途 |
| --- | --- |
| `frontend/` | 当前 React/TypeScript 应用、UI、领域 hooks、API/demo 适配器及浏览器测试 |
| `backend/` | 当前 FastAPI、认证与业务接口、SQLAlchemy 模型、测试；**`backend/alembic/` 是现代数据库迁移** |
| `catalog/` | 前后端共用的 80 款样例目录、标签族约定、“按感觉找游戏”的评论索引，以及版本情报的译名表 |
| `tools/vibe-index/` | 生成评论索引的离线脚本和评测；应用运行时不需要 |
| `tools/review-search/` | 整句搜评论的质量评测、索引对比和压测脚本 |
| `tests/fixtures/` | 跨语言搜索合同、推荐诊断场景和版本情报题库；不是实际玩家行为数据 |
| `scripts/`、`.github/workflows/` | 启动与交付验证脚本、四项 CI 检查 |
| `docs/` | 架构、工程案例、运行指南、验证记录和截图 |
| `UI/`、根目录 `migrations/`、`Views/` | **旧 Java Swing / SQL Server 历史实现**；不是现代应用运行依赖 |
| `PopulationScripts/`、`WebScrape/`、`data/` | 旧数据导入、抓取工具及数据文件；现代目录不在启动时联网抓取 |
| `demo/` | 较早的静态原型；当前体验入口是 `frontend/` 的 `?mode=demo` |
| `ER.vsdx` | 旧数据库设计资料，不代表现代 PostgreSQL 的完整模型 |

现代 API 路径：浏览器页面 → hooks/服务适配器 → FastAPI → PostgreSQL。画像／推荐是基于已确认数据的纯函数；应用没有微服务或任务队列。“按感觉找游戏”比较离线算好的游戏向量，版本情报的向量存在普通数据表里；两者都在内存中比较。用任意一句话搜评论时要比较约 97 万句，所以存进 PostgreSQL，用 pgvector 的 HNSW 索引查找。详见 [架构说明](docs/architecture.md)。

## 版本情报：某个改动是哪次更新做的

打开「版本情报」可在四款游戏的知识库之间切换。[《全面战争：战锤 3》](docs/patch-notes.md#warhammer-iii) 支持按兵种、机制、版本号和测试分支查公告，例如“6.0.1 对溅射攻击做了什么改动？”。已有数据库启动后，运行 `docker compose exec backend python -m app.scripts.sync_patch_notes --app-id 1142710 --include-details` 导入 Steam 和开发商官网资料。可选用本地 DeepSeek-R1 生成带引用的回答。旧版本记录仅能说明当时的改动。

已有数据库和公告后，运行 `docker compose --profile warhammer up -d --build warhammer-sync` 启用[自动同步](docs/patch-notes.md#community-sources)。服务运行期间每 6 小时检查官方版本，每天更新 Wiki、社区攻略和工坊资料。可筛选攻略正文、逐段阅读，或粘贴“妙影龙形态的近战攻击是60”核对正式补丁。Mod 对比附作者说明、前置依赖和已收录的适配补丁链接。

[《异星工厂》](http://localhost:5173/#player/patches?appId=427520)和[《星露谷物语》](http://localhost:5173/#player/patches?appId=413150)共用[多游戏知识库](docs/patch-notes.md#game-profiles)。新增游戏可从[配置示例和离线验收步骤](docs/patch-notes.md#新游戏接入与离线验收)开始。例如，查「2.1.28 蓝图修复了什么？」或在 Wiki 问「优质洒水器能浇几格？」。异星工厂按页面修订号同步，星露谷按公开离线快照更新。两款游戏均标明资料来源、缓存状态和双语整理，并区分原文摘录与本地 DeepSeek 回答。见 [V14 跨文章回答与条件核验](docs/patch-notes.md#v14-跨文章回答与条件核验)、[V13 跨文章检索与对象归属](docs/patch-notes.md#v13-跨文章检索与对象归属)、[V12 中文跨语言生成与多步问答盲测](docs/patch-notes.md#v12-中文跨语言生成与多步问答)、[V11 跨文章问答与分阶段盲测](docs/patch-notes.md#v11-跨文章问答与分阶段评测)、[V10 多段落问答、误拒答分析与新题盲测](docs/patch-notes.md#v10-多段落回答与误拒答复测)，以及[本地重排与 200 题消融评测](docs/patch-notes.md#local-reranking-and-multi-passage-answers)。可用[固定题库](docs/patch-notes.md#community-answer-evaluation)复测，另有[本地 DeepSeek 独立生成评测](docs/patch-notes.md#local-deepseek-generation-evaluation)。战锤 3 的 [Mod 对比](http://localhost:5173/#player/patches?appId=1142710&kind=mod)仅依据知识库资料。另见[战术站同步和离线攻略导入](docs/patch-notes.md#guide-refresh-on-docker-desktop)。

玩家页面里的“版本情报”回答《杀戮尖塔 2》的版本改动，例如“超能光束一共改过几次”。做法是检索增强问答（RAG）：把 Steam 官方公告拆成一条条改动，中英文对齐，用关键词加本地多语言向量模型一起检索，再用查到的原文组成回答。每个回答都写明版本、日期并附公告链接，公告没写就直接说查不到。默认不调用大模型。

体验模式可以直接看示例问题的回答。要自由提问，先按下面的步骤启动后端，再导入公告（需要联网，首次会下载约 240 MB 的向量模型，不需要密钥）：

```powershell
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.sync_patch_notes
```

游戏出新补丁后再运行一次第二条命令即可。首次盲测成绩：公告措辞的问题 37/50 和 23/25，玩家口语问法 10/20 和 15/24，英文问题 22/25。口语问法是目前的弱项。做法、评测和限制见 [版本情报说明](docs/patch-notes.md)。

## 怎样运行

**最快体验：**安装 Node.js 24（版本见 `.nvmrc`），从仓库根目录运行：

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

打开 [浏览器体验模式](http://127.0.0.1:5173/?mode=demo)。无需 Java、数据库或 AI 密钥。收藏、记录和偏好只保存在当前浏览器，不是服务端账号数据。

**真实账号与持久化：**保持前端运行，在另一个终端回到仓库根目录。安装并启动 Docker 后：

```powershell
docker compose up -d --build postgres backend
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.seed
```

这些是新本地环境的初始化步骤。打开 [API 模式](http://127.0.0.1:5173/?mode=api)，注册或登录后保存到 PostgreSQL。Compose 只启动这里指定的 PostgreSQL 和后端；前端独立运行，SQL Server 是可选历史复现。不要用默认本地口令公开部署。

已有安装更新时先备份需要保留的数据，执行迁移并刷新旧页面；迁移 `0006` 保留偏好。不要为了升级重新导入 seed：seed 是样例目录初始化／更新工具，不是迁移用户数据的方法。原生 Python 启动和配置细节见 [后端指南](backend/README.md)；前端生产构建、API 地址与语言规则见 [前端指南](frontend/README.md)。后端配置放根目录 `.env`，前端配置放 `frontend/.env.local`；AI 密钥只能放后端，不能放 `VITE_*`。

## 可靠性证据与范围

账号所有权、版本冲突、跨标签切换、慢响应、断网和已提交但丢失响应都有对应验证。测试使用隔离 schema 或一次性数据库，不清空主库；CI 包括后端、前端测试与构建、真实 API 浏览器流程，以及实际 Docker 镜像＋前端产物流程。完整命令在本页末尾 [Verification](#verification)。最终结果见 [收尾记录](docs/verification/portfolio-freeze-2026-11-16.md)；前一轮的 [123/310/38 项及构建产物证据](docs/verification/delivery-preferences-search-2026-11-15.md)保留原时间，不冒充本轮新跑的数量。

“按感觉找游戏”和版本情报之外，核心功能保持 2026-11-16 的范围，没有计划做推荐质量、公开评论、支付、SSO、市场数据采集或生产运营。保留这些限制：80 款样例目录；有限语言解析；评论原文只用于“按感觉找游戏”和整句搜评论，目录简介和洞察不使用；推荐评测是固定编写的诊断场景，不是真实用户准确率；私人草稿仅在当前标签页内存中恢复，关闭／重载页面后不会持久保留；移动验证使用浏览器窄视口，不等于实体手机覆盖。旧版本的未来工作段落是历史背景，不是当前待办。

</details>

<a name="gdl-en"></a>
<details open>
<summary><strong>English — background, refactoring, repository layout and setup</strong></summary>

## What this project demonstrates

Game Discovery Lens is a bilingual game-discovery portfolio application with an 80-game sample catalog. Players can search, collect games, record Want to play / Playing / Played, express preferences and keep notes. Taste profiles and homepage recommendations derive from those explicit records. The developer perspective provides catalog summaries and comparison references. Perspectives do not grant account permissions.

This is not a live store or market-research service. Prices, ratings, review counts, ownership and revenue are labelled synthetic values. Gameplay summaries and editorial tags have separate sources/check dates. The app's Chinese/English control changes its interface in place while retaining page state; the README uses the language disclosures above.

## Before and after

The starting point was **group coursework using Java Swing and SQL Server**, with player/developer windows, game data and database workflows for purchases, reviews, bundles and vouchers. It was later presented as ArcadeIQ and renamed Game Discovery Lens. Historical GameSniper, GameRate and ArcadeIQ names retain their original context.

The modern version carries forward the game domain and selected business concepts, with a new browser frontend, HTTP API and PostgreSQL model. It runs independently of the school database. This was a scoped reimplementation and refactor, not just a rename or a line-by-line automatic Java conversion; not every legacy feature was carried over.

| Area | Retained coursework implementation | Modern portfolio implementation |
| --- | --- | --- |
| UI and calls | Java Swing windows; JDBC calls to the database/stored procedures | React/TypeScript pages and service adapters calling FastAPI; an independent browser-only mode |
| Storage | SQL Server tables, views, SQL migrations and stored procedures | PostgreSQL, SQLAlchemy and Alembic; no live transfer of the school database |
| Scope | Game database and marketplace coursework workflows | Discovery, search, collections, play records, notes, preferences and research references |
| Private data | Desktop services connect to the DB; business logic spans Java and SQL | Server-side bearer ownership, verified sessions, stale-response guards and account-scoped drafts |
| Search and recommendations | Java forms and database queries | Bounded bilingual parsing, editable filters and URL restoration; evidence-based recommendations; optional model interpretation |
| Saves and concurrency | Original database procedures and coursework behavior | Conditional record/preference writes reject stale edits; drafts survive conflicts; uncertain writes require a read, not automatic replay |
| Delivery evidence | Historical setup scripts, import tools and course materials | Unit/UI tests, isolated PostgreSQL integration, real-API browser journeys, Docker artifact checks and Computer Use |

**Sequence of work:** preserve and organize the legacy implementation → establish the web UI/API → enforce ownership and add collections/personal records → align search, tag semantics and provenance → strengthen recovery, concurrency and caching → verify real build artifacts → fix account-form clicks and finish documentation. The [case study](docs/case-study.md), [migration status](docs/migration-plan.md) and `docs/verification/` retain the decisions, failures and corrections.

## Search by feel

Type “Like Terraria, but darker” in the player search box to get up to five games. Each one shows what it shares with the reference, how many of its reviews call it dark, and what players wrote. Darker, cozier, harder and easier work in English and Chinese, in the browser-only mode too.

The data is prepared offline. `tools/vibe-index/` reads 187,792 English reviews of 500 games from Steam's official API, embeds them with a local model, and reduces them to `catalog/vibe-index.json`, which ships with the code. A query needs no network and no language model. The method, its evaluation and its known failures are in [tools/vibe-index](tools/vibe-index/README.md).

**Any other sentence works too**, such as "Cleaning the dirt off bit by bit is oddly satisfying". It is compared by meaning with 973,617 sentences from player reviews, and the five closest games come with the players' own words. A Chinese sentence finds English reviews. The sentences live in PostgreSQL behind a pgvector HNSW index: a median of 5 to 11 ms, against about 500 ms for comparing every one. In a load test on one 4-core machine, 60 requests a second first stopped the API for good; now 200 a second are answered with 95% inside 0.25 seconds. On 24 sentences that no setting was chosen on, 73% of the first five games fit in English and 65% in Chinese (6% for a random game). Demo mode has a few stored examples. To search with your own words, start the backend and import the reviews (needs internet access, no key, and about 2 GB of disk for all of them):

```powershell
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.sync_reviews --games 60
```

Leave out `--games 60` for all 500 games; the import can be stopped and continued. See [method, index comparison, load test and known failures](docs/review-search.md).

[DeepSeek recommendations](docs/review-search.md#optional-deepseek-recommendations) can run locally with Ollama or use the hosted API. Games and quotes appear first, followed by a reason in Chinese or English with numbered citations. The original quotes remain visible if generation fails. The timings above cover retrieval only.

## Authorship and AI assistance

The original coursework is a **group effort**, with credit remaining with the original team. The portfolio focuses on the maintainer's subsequent individual modernization: directing requirements, scope, technical choices and acceptance, with Codex and other AI coding assistance for analysis, implementation, testing, debugging and documentation. Repeatable checks and interaction reviews support the results. The maintainer is responsible for engineering decisions, change review, verification and the final delivered result; the modern implementation includes AI-assisted code and tests.

**AI-assisted development** is separate from **runtime AI**. The optional DeepSeek provider interprets a query into a constrained search intent; application code executes the database query. The model does not execute SQL, mutate private records or generate every recommendation/insight. Fallback sources are identified. The demo and automated tests need no paid model or API key. Profiles/recommendations use deterministic rules; current insights use catalog metadata, not source review text.

## Repository guide

| Path | Responsibility |
| --- | --- |
| `frontend/` | Current React/TypeScript application, UI, domain hooks, API/demo adapters and browser tests |
| `backend/` | Current FastAPI, authentication/business routes, SQLAlchemy and tests; **`backend/alembic/` contains modern migrations** |
| `catalog/` | Shared 80-game sample catalog, tag-family contract, the review index behind search by feel and the glossary for patch notes |
| `tools/vibe-index/` | Offline scripts that build and evaluate the review index; not needed at runtime |
| `tools/review-search/` | Quality evaluation, index comparison and load test of searching reviews with any sentence |
| `tests/fixtures/` | Cross-language search contracts, authored recommendation diagnostics and patch-note questions, not real player activity |
| `scripts/`, `.github/workflows/` | Setup/artifact checks and four CI jobs |
| `docs/` | Architecture, case study, setup, verification records and screenshots |
| `UI/`, root `migrations/`, `Views/` | **Legacy Java Swing / SQL Server history**, not modern runtime dependencies |
| `PopulationScripts/`, `WebScrape/`, `data/` | Legacy ingestion/scraping tools and data; modern startup does not scrape online sources |
| `demo/` | Earlier static prototype; the current demo runs from `frontend/` with `?mode=demo` |
| `ER.vsdx` | Historical database design, not the complete modern PostgreSQL model |

Modern API flow: pages → hooks/service adapters → FastAPI → PostgreSQL. Profiles/recommendations are pure functions of confirmed data. There are no microservices or task queues. Search by feel compares game vectors computed offline, and the Updates page keeps its vectors in an ordinary table. Both are compared in memory. Searching reviews with any sentence covers about 970,000 sentences, so those live in PostgreSQL behind a pgvector HNSW index. See [architecture](docs/architecture.md).

## Updates: which patch changed this?

Switch games on the Updates page to open the [Total War: WARHAMMER III knowledge base](docs/patch-notes.md#warhammer-iii). Ask about a unit, mechanic, patch or beta. Run `docker compose exec backend python -m app.scripts.sync_patch_notes --app-id 1142710 --include-details` on a running installation to load Steam announcements and linked publisher notes. Local DeepSeek-R1 can summarise the cited evidence.

After the initial import, run `docker compose --profile warhammer up -d --build warhammer-sync` to check official versions every six hours and refresh [Wiki entries, guide bodies and Workshop information](docs/patch-notes.md#community-sources) daily. Read passages in order or check a claim against the latest imported stable release. Mod comparisons include author statements, dependencies and related patch links.

[Factorio](http://localhost:5173/#player/patches?appId=427520) and [Stardew Valley](http://localhost:5173/#player/patches?appId=413150) use the same [game profile format](docs/patch-notes.md#game-profiles) for release questions, Wiki search and cited guides. Try the [sample catalog and offline checks](docs/patch-notes.md#新游戏接入与离线验收) before registering another game. Factorio tracks individual Wiki revisions and Stardew Valley follows a licensed Wiki snapshot. Both show coverage, separate excerpts from local DeepSeek answers, and have a [fixed evaluation](docs/patch-notes.md#community-answer-evaluation). See [V14 cross-article answers and condition checks](docs/patch-notes.md#v14-跨文章回答与条件核验), [V13 cross-article retrieval and fact attribution](docs/patch-notes.md#v13-跨文章检索与对象归属), [V12 Chinese answers from multilingual sources and multi-step evaluation](docs/patch-notes.md#v12-中文跨语言生成与多步问答), [V11 cross-article answers and stage evaluation](docs/patch-notes.md#v11-跨文章问答与分阶段评测), [V10 multi-passage verification and independent testing](docs/patch-notes.md#v10-多段落回答与误拒答复测) and [local reranking, multi-passage answers and the 200-question evaluation](docs/patch-notes.md#local-reranking-and-multi-passage-answers). A [separate local DeepSeek benchmark](docs/patch-notes.md#local-deepseek-generation-evaluation) compares generation on identical and retrieved passages. Warhammer III Mod comparisons use the indexed Workshop catalog. See [guide refresh on Docker Desktop](docs/patch-notes.md#guide-refresh-on-docker-desktop) for Steam backoff, offline copies and host sync.

The **Updates** page in the player view answers questions about changes in Slay the Spire 2, such as "How many times has Hyperbeam changed?". It is retrieval-augmented question answering (RAG): official Steam announcements are split into single changes, paired between English and Chinese, and searched by keywords together with a local multilingual embedding model. Answers are assembled from the text found, name the version and date, and link the announcement. If the notes do not say, the page says so. No language model is called by default.

Demo mode shows answers to the example questions. To ask anything else, start the backend as described below and import the notes (needs internet access, downloads an embedding model of about 240 MB the first time, no key required):

```powershell
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.sync_patch_notes
```

Run the second command again after a new patch. First-run scores, before any mistakes were looked at: 37/50 and 23/25 for questions in the wording of the notes, 10/20 and 15/24 for the way players talk, 22/25 in English. Loosely worded questions are the weak spot. See [how it works, evaluation and limits](docs/patch-notes.md).

## Run the demo

Install Node.js 24 (pinned in `.nvmrc`). From the repository root:

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Open [browser-only mode](http://127.0.0.1:5173/?mode=demo). No Java, database or AI key is required. Collections, records and preferences stay in this browser, separate from server accounts.

## Run with the API

Keep the frontend running. With Docker installed and running, use a second terminal at the repository root:

```powershell
docker compose up -d --build postgres backend
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.scripts.seed
```

These initialize a new local environment. Open [API mode](http://127.0.0.1:5173/?mode=api) and register/sign in to persist data in PostgreSQL. Only the named PostgreSQL/backend services start; the frontend runs separately and SQL Server is optional legacy reproduction. Local default credentials are not suitable for public hosting.

For an existing installation, back up data you need, run migrations and reload older browser clients. Migration `0006` preserves preferences. Do not rerun seed just to upgrade: seed initializes/updates sample catalog data; it is not a user-data migration. See the [backend guide](backend/README.md) for native Python setup and configuration, and the [frontend guide](frontend/README.md) for production builds, API URLs and language behavior. Root `.env` configures the backend; `frontend/.env.local` configures the frontend. Provider keys belong only on the backend, never in `VITE_*`.

## Reliability and scope

Ownership, version conflicts, cross-tab sessions, delayed responses, offline saves and lost responses have corresponding checks. Tests use isolated schemas/disposable databases, not application-table cleanup. CI runs backend tests, frontend tests/build, real-API browser journeys and a packaged Docker/built-frontend journey. Commands appear under [Verification](#verification). The [final record](docs/verification/portfolio-freeze-2026-11-16.md) reports this revision's results; the previous [123/310/38 checks and artifact evidence](docs/verification/delivery-preferences-search-2026-11-15.md) retain their original date.

Apart from search by feel and the Updates page, the core keeps its scope of 2026-11-16. There is no active roadmap for recommendation expansion, public comments, payments, SSO, market-data collection or production operations. Accepted limits include the fixed catalog, bounded language parsing, player reviews that only feed search by feel and review search, authored recommendation diagnostics rather than user accuracy, and tab-memory-only unsaved drafts that do not survive page close/reload. Mobile checks use browser viewports, not physical devices. Older documents' future-work passages are historical context, not current commitments.

</details>

## Screenshots / 界面预览

| Player / 玩家 | Library / 游戏库 |
| --- | --- |
| ![Player discovery in English](docs/screenshots/personalized-recommendations-en.png) | ![Personal library in Chinese](docs/screenshots/player-library-zh.png) |

Screenshots contain sample catalog values and manually entered validation activity. / 截图中的指标与个人记录用于演示验证，不是真实市场或玩家活动。 [Artwork sources / 图片来源](docs/verification/game-artwork-sources.md)

## Verification

**Frontend / 前端** — run from `frontend/` / 在此前端目录执行：

```powershell
npm test
npm run build
npm audit --audit-level=low
```

**Backend / 后端** — install dependencies and run from the root with Python 3.11+ / 从根目录使用 Python 3.11+：

```powershell
python -m pip install -r backend/requirements-dev.txt
python -m unittest discover -s backend/tests -t backend
```

Set `GDL_TEST_DATABASE_URL` to an explicit disposable test database to include PostgreSQL suites; otherwise those cases skip. Use `GDL_E2E_DATABASE_URL` for `npm run test:e2e` from `frontend/`. / 使用明确的临时测试数据库设置 `GDL_TEST_DATABASE_URL`，否则数据库测试会跳过；浏览器测试从 `frontend/` 执行 `npm run test:e2e`，数据库变量为 `GDL_E2E_DATABASE_URL`。 [Setup / 具体步骤](frontend/README.md#browser-tests-with-the-real-api)

**Packaged delivery / 构建产物** — Docker running, frontend dependencies and Playwright Chromium installed / 需 Docker 已启动、前端依赖与 Playwright Chromium 已安装：

```powershell
python scripts/verify-delivery.py --browser
```

Creates/removes its own database/network/image and uses ports 8013/4193. No project `.env`, main database or paid model is used. / 创建并清理自身的一次性数据库、网络和镜像，使用 8013/4193 端口；不读取项目 `.env`，不碰主库，不调用付费模型。

## Evidence / 进一步阅读

- [Final click fix and portfolio freeze / 注册点击修复与版本收尾](docs/verification/portfolio-freeze-2026-11-16.md)
- [Docker delivery, preferences and search / 交付、偏好并发与搜索](docs/verification/delivery-preferences-search-2026-11-15.md)
- [Personal records and task continuity / 个人记录与操作连续性](docs/verification/record-continuity-2026-10-29.md)
- [Session, input and source boundaries / 会话、输入与数据来源边界](docs/verification/boundaries-trust-2026-10-24.md)
- [Recommendations and evidence / 推荐与依据](docs/verification/personalized-recommendations-2026-10-15.md)
- [Historical AI evaluation and corrected rerun / 历史 AI 评测及修正复测](docs/verification/search-fixes-2026-09-16.md)
- [Review search: index, load test and limits / 整句搜评论：索引、压测与限制](docs/review-search.md)
- [Patch notes: method, evaluation and limits / 版本情报：做法、评测与限制](docs/patch-notes.md)
- [Architecture / 架构](docs/architecture.md) · [Engineering case study / 工程案例](docs/case-study.md) · [Migration status / 迁移状态](docs/migration-plan.md)
