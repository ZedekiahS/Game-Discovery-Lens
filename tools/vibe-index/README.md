# 按感觉找游戏：评论索引的生成与评测

游戏棱镜里“像泰拉瑞亚，但更阴暗”这类搜索，用的是本目录离线生成的 `catalog/vibe-index.json`。应用运行时只读这个文件，不需要本目录的依赖。

*This folder builds and evaluates the review index behind “Like Terraria, but darker”. The app only reads its output, `catalog/vibe-index.json`; see [architecture](../../docs/architecture.md#search-by-feel).*

## 怎么做

1. **选游戏** `select_games.py`：目录里的 80 款必选，再按 40 个玩法标签轮流取评论最多的游戏，共 500 款，避免热门类型挤掉其他类型。排除以色情为主的游戏。
2. **取评论** `fetch_reviews.py`：每款取“最有帮助”的英文评论，只走 Steam 官方接口，不需要密钥。不保存评论者身份。
3. **清洗** [`clean.py`](../../backend/app/services/reviews/clean.py)：去掉太短、勾选模板、字符画、重复刷词的评论，再拆成句子。
4. **转成向量** `embed.py`：all-MiniLM-L6-v2，在 CPU 上本地运行。游戏自己的名字先换成 “this game”，否则 Darkest Dungeon 会因为名字显得阴暗。
5. **压缩成索引** `build_index.py`，每款游戏一条记录：
   - 玩法画像：评论里有大量个人故事，所以只取最像“在描述玩法”的 30% 句子求平均向量。
   - 方向：多少条评论在说阴暗、温馨、难、简单。
   - 提及：这款游戏的评论里，有多少条提到别的游戏。玩家自己就常写“像星露谷，但……”。
   - 玩法标签和几句短引文。引文是评论原句，过长时截到完整的分句，不由模型编写。

查询时的排序在 [`vibe_search.py`](../../backend/app/services/vibe_search.py)：玩法相似度（先去掉所问方向上的分量）＋共同的玩法标签＋提及比例＋方向加分。两款游戏的差距要超过抽样误差才算“更阴暗”；加分有上限，因为“一点”不等于“最阴暗”；不够相似的宁可不给，所以结果可能少于 5 款。

## 成绩

500 款游戏、187,792 条评论（约 97 万句）。标签核对用玩家给的 Steam 标签当裁判：结果既要玩法标签相近，又要在所问方向上更进一步才算对。搜索本身不使用标签。下表只统计没参与调参的那一半参考游戏，前 5 个结果的平均准确率：

| 问法 | 条数 | 随机 | 只找相似 | **相似 + 方向** | 提高（95% 区间） |
| --- | --- | --- | --- | --- | --- |
| 更阴暗 | 183 | 0.03 | 0.18 | **0.31** | 0.13（0.10 到 0.17） |
| 更温馨 | 163 | 0.04 | 0.30 | **0.36** | 0.06（0.02 到 0.09） |
| 更难 | 134 | 0.02 | 0.11 | **0.19** | 0.08（0.04 到 0.12） |
| 更简单 | 156 | 0.03 | 0.22 | **0.21** | 没有提高（−0.04 到 0.03） |
| 合计 | 636 | 0.03 | 0.20 | **0.27** | 0.07（0.05 到 0.09） |

24 条手写查询的召回率从 0.25 升到 0.43，但这些查询参与了调参，预期答案也只从最初的 66 款里选，仅供参考。完整结果见 `results/2026-12-25-500.json`；`results/2026-12-25.json` 是最初 66 款的小实验，那时还比较过“整句直接做向量检索”，它最差（0.23，只找相似是 0.33，相似加方向是 0.45）。

读这些数字时要注意：

- 标签是粗略的裁判。评论里的阴暗程度与标签的秩相关是 0.63，难度只有 0.33，所以“难”和“简单”两行最不可靠。
- 标签里没有“简单”，只能用“休闲、放松”代替。

## 已知问题

- “更简单”没有测出效果，例如“像暗黑地牢，但更简单”会给出开拓者系列。
- 剧情浓的动作游戏容易偏向剧情，例如“像哈迪斯，但更阴暗”会出现我们身边的狼。
- 只有英文评论。中文查询靠名字和词表解析，只认这 500 款游戏和 `catalog/vibe-vocabulary.json` 里的形容词。411 款有中文名，其中 147 款直接用 Steam 的，264 款是手工写的，没有逐一核对；另外 89 款只能用英文名搜索。
- 评论按“最有帮助”抓取，偏向长评和热门观点。
- 游戏名是常用词时会误认；系列名会算到其中一部头上，例如评论里的 Tomb Raider。
- 查询时逐一比较全部游戏，500 款约需 10 毫秒，不需要向量索引。用任意一句话搜索全部评论句子是另一条路，见 [整句搜评论](../../docs/review-search.md)。

## 重新生成

```bash
cd tools/vibe-index
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python fetch_reviews.py      # 可中断后继续
python embed.py              # 4 核 CPU 约 35 分钟，可中断后继续
python build_index.py        # 约 1 分钟，写入 catalog/
python evaluate.py           # 用应用自己的排序代码评测
```

换游戏名单时先运行 `select_games.py`；改排序权重前用 `evaluate.py --tune`，只看调参那一半。权重在 `backend/app/services/vibe_search.py` 和 `frontend/src/lib/vibeSearch.ts` 各有一份，`tests/fixtures/vibe-search.json` 保证两边结果相同。

测试：`python -m unittest test_text`（只用标准库，CI 会跑）和 `python -m unittest test_build`（需要 numpy）。

原始评论属于各自作者，只保存在本地 `data/`，不提交；随代码发布的只有统计数字和短引文。评论接口是 [IUserReviewsService/GetAppReviews](https://partner.steamgames.com/doc/webapi/IUserReviewsService)，旧的 `store.steampowered.com/appreviews` 已弃用。
