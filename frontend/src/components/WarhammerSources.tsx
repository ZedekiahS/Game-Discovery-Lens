import { ArrowUpRight, BookOpen, History, Library, Puzzle, Search, Sparkles, Users } from "lucide-react";
import { useCallback, type FormEvent } from "react";
import { useSourceRequest } from "../hooks/useSourceRequest";
import { useI18n } from "../i18n";
import { patchNotesAddress, WARHAMMER_3, type KnowledgeGame } from "../services/patchNotes";
import {
  citedPassages, getSourceStatus, searchSources, SOURCE_PAGE_SIZE, sourceAddress, summarizeSources,
  type SourceCard, type SourceKind, type SourceSearch, type SourceStatus, type SourceSummary,
} from "../services/warhammerSources";
import { GuideCheck, ModComparison, Verdict } from "./WarhammerChecks";
import { BodyReader, RefreshStatus, WikiCoverage } from "./WarhammerReading";
import { ErrorNotice } from "./ui";
import "./warhammer-sources.css";

const sections = {
  wiki: { en: "Wiki", zh: "Wiki", icon: BookOpen },
  guide: { en: "Community guides", zh: "社区攻略", icon: Users },
  mod: { en: "Mod compatibility", zh: "Mod 兼容性", icon: Puzzle },
};
const warhammerChapters = [
  { zh: "商队领队", en: "Caravan Master" }, { zh: "铁雹铳手", en: "Iron Hail Gunners" },
  { zh: "基斯里夫多人战术", en: "Kislev multiplayer strategies" },
];

export function SourceNavigation({ game, kind }: { game: KnowledgeGame; kind?: SourceKind }) {
  const { t, language } = useI18n();
  return <nav className="source-tabs" aria-label={t(`${game.name} sources`, `${game.nameZh} 资料来源`)}>
    <a href={patchNotesAddress("", game.appId)} aria-current={!kind ? "page" : undefined}>
      <History size={15} aria-hidden="true" />{t("Official notes", "官方公告")}</a>
    {(["wiki", "guide", "mod"] as const).map((key) => {
      if (key === "mod" && game.appId !== WARHAMMER_3) return null;
      const Icon = sections[key].icon;
      return <a key={key} href={sourceAddress({ appId: game.appId, kind: key, query: "" })} aria-current={kind === key ? "page" : undefined}>
        <Icon size={15} aria-hidden="true" />{sections[key][language]}</a>;
    })}
  </nav>;
}

type Collection = { game: KnowledgeGame; search: SourceSearch };

export function KnowledgeSources({ game, search }: Collection) {
  const { t, language } = useI18n();
  const { appId, kind } = search;
  const load = useCallback((signal: AbortSignal) => getSourceStatus(signal, appId), [appId]);
  const { data, pending, error, run } = useSourceRequest(load);
  const intro = {
    wiki: t("Look up game mechanics and items in the Wiki and follow links to the original pages.", "查找 Wiki 收录的机制和物品，点击条目标题可查看原始页面。"),
    guide: t("Search player guides or check a specific claim against official updates.", "搜索玩家攻略，或粘贴攻略原句，对照官方公告核查版本变化。"),
    mod: t("Compare two mods using author notes and requirements. Missing evidence leaves compatibility unknown.", "对照作者说明和前置依赖，检查两个 Mod。缺少证据时无法确认兼容性。"),
  };
  return <>
    <header className="topbar">
      <div>
        <p className="eyebrow"><Library size={14} aria-hidden="true" />{t("Game knowledge base", "游戏知识库")}</p>
        <h2>{t(game.name, game.nameZh)} <span>{sections[kind][language]}</span></h2>
        <p className="audience-intro">{intro[kind]}</p>
      </div>
      {data && <dl className="patch-coverage">
        <div><dt>{t("Indexed entries", "收录条目")}</dt><dd>{data.counts[kind]}</dd></div>
        {kind === "guide" && data.guideBodies !== undefined && <div><dt>{t("Guide bodies", "攻略正文")}</dt>
          <dd>{data.guideBodies}<small>{t(`${data.guidePassages} passages`, `${data.guidePassages} 段`)}</small></dd></div>}
        {data.current && <div><dt>{t("Latest release on file", "收录的最新正式版")}</dt><dd>{data.current}<small>{data.releaseDate}</small></dd></div>}
        {data.syncedAt && <div><dt>{t("Last synced (UTC)", "资料同步日期 (UTC)")}</dt><dd>{data.syncedAt}</dd></div>}
      </dl>}
    </header>
    {data?.sync && <RefreshStatus sync={data.sync} />}
    {data?.wikiSync ? <WikiCoverage coverage={data.wikiSync} failed={data.sync?.community?.failed} />
      : data?.sync?.warnings.includes("wiki") && <p className="supporting-note" role="status">
      {t("The Wiki refresh was incomplete. Previously saved entries are marked as cached.",
        "本次 Wiki 更新不完整，沿用上次资料的条目已标明缓存。")}</p>}
    {pending ? <p role="status" className="patch-loading">{t("Loading sources…", "正在加载资料…")}</p>
      : error ? <ErrorNotice message={error} onRetry={() => run(load)} />
      : data && data.counts[kind] ? <SourceBrowser key={sourceAddress(search)} game={game} status={data} search={search} />
      : <div className="empty-state patch-import" role="status">
        <p>{t("This collection has no entries yet. Import sources and reload the page.", "该分类暂无资料。请导入后刷新页面。")}</p>
        <code>{appId ? `docker compose exec backend python -m app.scripts.sync_knowledge --app-id ${appId}`
          : "docker compose exec backend python -m app.scripts.sync_warhammer_sources"}</code>
      </div>}
  </>;
}

function SourceBrowser({ game, search, status }: Collection & { status: SourceStatus }) {
  const { appId, kind, query, mod, other, offset = 0 } = search;
  const { t, language } = useI18n();
  const load = useCallback((signal: AbortSignal) => searchSources(search, signal), [search]);
  const { data, pending, error, run } = useSourceRequest(load);
  const comparing = !!(mod && other);
  const reranking = data?.reranker ?? status.reranker?.active;
  const browse = (query: string) => sourceAddress({ appId, kind, query, bodiesOnly: search.bodiesOnly });
  const label = {
    wiki: t("Search the Wiki", "搜索 Wiki"), guide: t("Search community guides", "搜索社区攻略"), mod: t("Search mods", "搜索 Mod"),
  }[kind];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = String(new FormData(event.currentTarget).get("query")).trim();
    const address = browse(next);
    if (address === window.location.hash) void run(load);
    else window.location.hash = address;
  }
  return <>
    {kind === "mod" && <ModComparison mods={status.mods} search={search} />}
    <section className="search-panel source-tools">
      <form className="search-form" onSubmit={submit}>
        <div className="search-label-row">
          <label htmlFor="source-query">{label}</label>
          {kind !== "mod" && reranking !== undefined && <small className="source-reranker" title={status.reranker?.model}>
            {reranking ? t("Local reranking on", "本地重排已启用") : t("Local reranking off", "本地重排未启用")}
          </small>}
        </div>
        <input type="search" className="text-input" id="source-query" name="query" maxLength={300} defaultValue={query}
          placeholder={kind === "mod" ? t("Mod name or alias", "输入 Mod 名称或别名") : t("Enter a name or keyword", "输入名称或关键词")} />
        <button type="submit" className="primary-button"><Search size={16} aria-hidden="true" />{t("Search", "搜索")}</button>
      </form>
      {kind === "guide" && <div className="wh-filter">
        <a href={sourceAddress({ appId, kind, query })} aria-current={!search.bodiesOnly ? "page" : undefined}>
          {t("All guides", "全部攻略")}</a>
        <a href={sourceAddress({ appId, kind, query, bodiesOnly: true })} aria-current={search.bodiesOnly ? "page" : undefined}>
          {t("With full text", "只看正文")}</a>
        {status.sync?.warnings.includes("steam-body") && <span>{t("Some Steam guides have descriptions only.", "部分 Steam 指南暂时只有简介。")}</span>}
        {status.sync?.warnings.includes("tactics") && <span>{t("Faction guide refresh incomplete.", "部分阵营攻略更新未完成。")}</span>}
        {status.sync?.warnings.includes("tactics-host") && <span>{t("Faction guides use a recent snapshot from the host.", "阵营攻略已采用宿主机近期同步的战术站快照。")}</span>}
      </div>}
      {kind !== "mod" && <div className="search-examples">
        <span>{t("Try", "试试")}</span>
        {(game.appId === WARHAMMER_3 && search.bodiesOnly ? warhammerChapters : game.examples[kind])
          .map((example) => <a key={example.en} className="scenario-button" href={browse(example[language])}>{example[language]}</a>)}
      </div>}
      {kind === "guide" && <GuideCheck appId={appId} />}
    </section>
    {data?.results.some((card) => card.url.startsWith("https://2d4chan.org/")) &&
      <p className="supporting-note source-credit">2d4chan · {" "}
        <a className="patch-source" href="https://creativecommons.org/licenses/by-nc-sa/3.0/" target="_blank" rel="noreferrer">CC BY-NC-SA 3.0</a>
        {t(" · Selected tactics, split into passages. Check original revision dates.", " · 阵营攻略节选并分段，请留意修订日期。")}</p>}
    {!status.wikiSync && data?.results.some((card) => card.author.includes("CC BY-NC-SA 3.0") && !card.url.startsWith("https://2d4chan.org/")) &&
      <p className="supporting-note source-credit">{game.name} Wiki · {" "}
        <a className="patch-source" href="https://creativecommons.org/licenses/by-nc-sa/3.0/" target="_blank" rel="noreferrer">CC BY-NC-SA 3.0</a>
        {t(" · Wiki excerpts split into passages. Noncommercial use with attribution and share-alike.", " · Wiki 摘录已分段，须署名、非商业使用并以相同方式共享。")}</p>}
    {data?.results.some((card) => card.url.startsWith("https://totalwarwarhammer.fandom.com/")) &&
      <p className="supporting-note source-credit">Total War: WARHAMMER Wiki · {" "}
        <a className="patch-source" href="https://www.fandom.com/licensing" target="_blank" rel="noreferrer">CC BY-NC-SA</a>
        {t(" · Wiki excerpts split into passages. Noncommercial use with attribution and share-alike.", " · Wiki 摘录已分段，须署名、非商业使用并以相同方式共享。")}</p>}
    <div className="section-heading source-heading">
      <h3>{comparing ? t("Comparison", "对比结果") : query ? t(`Results for “${query}”`, `“${query}”的搜索结果`) : t("Browse entries", "浏览资料")}</h3>
      {(query || mod || offset > 0) && <a className="patch-source" href={browse("")}>{t("Browse all", "查看全部")}</a>}
      {data && data.results.length > 0 && <span role="status">{offset + 1}–{offset + data.results.length} / {data.total}</span>}
    </div>
    {pending ? <p className="patch-loading" role="status">{t("Looking through sources…", "正在检索资料…")}</p>
      : error ? <ErrorNotice message={error} onRetry={() => run(load)} />
      : data && data.results.length ? <>
        {comparing && data.patches && Object.keys(data.patches).length > 0 && <div className="wh-patches">
          <strong>{t("Related compatibility patches", "相关适配补丁")}</strong>
          {Object.entries(data.patches).map(([name, url]) => <a key={url} href={url} target="_blank" rel="noreferrer">
            {name} <ArrowUpRight size={14} aria-hidden="true" /></a>)}
          <span>{t("Check the author's instructions and game version before use.", "使用前请核对作者说明及适用版本。")}</span>
        </div>}
        {status.summaries && kind !== "mod" && query && (data.results[0].status === "outdated"
          ? <p className="patch-summary-status">{t("The top passage is outdated. Check the patch evidence below.", "首条资料已过时，已暂停生成总结。请查看下方官方补丁依据。")}</p>
          : <SourceOverview key={language} search={search} results={data.results} directAnswers={!!status.wikiSync} />)}
        <div className="source-grid">
          {data.results.map((card) => <Entry key={card.key} appId={appId} card={card} comparing={comparing} />)}
        </div>
        {data.total > SOURCE_PAGE_SIZE && <nav className="source-pages" aria-label={t("Result pages", "结果分页")}>
          {offset > 0 && <a className="ghost-button" href={sourceAddress({ ...search, offset: Math.max(0, offset - SOURCE_PAGE_SIZE) })}>{t("Previous page", "上一页")}</a>}
          {offset + SOURCE_PAGE_SIZE < data.total && <a className="ghost-button" href={sourceAddress({ ...search, offset: offset + SOURCE_PAGE_SIZE })}>{t("Next page", "下一页")}</a>}
        </nav>}
      </> : <p className="empty-state" role="status">{comparing
        ? t("No comparison found for this pair. Check the two mods you selected.", "未找到这组 Mod 的对比资料，请核对所选项目。")
        : t("No matching entries. Try another keyword or browse all entries.", "没有匹配的资料，试试其他关键词或查看全部。")}</p>}
  </>;
}

function Entry({ appId, card, comparing }: { appId?: number; card: SourceCard; comparing: boolean }) {
  const { t } = useI18n();
  const requirements = Object.entries(card.requirements);
  const digest = card.key.startsWith("digest:");
  return <article className="source-entry">
    <h4><a href={card.url} target="_blank" rel="noreferrer">{card.title} <ArrowUpRight size={15} aria-hidden="true" /></a></h4>
    <div className="source-meta">
      {digest && <strong>{t("Community digest", "社区观点摘编")}</strong>}
      {card.kind === "guide" && !!card.passageCount && <strong>{t("Guide text", "攻略正文")}</strong>}
      {card.stale && <strong>{t("Cached copy", "上次缓存")}</strong>}
      {card.author && <span>{card.author}</span>}
      {card.version && <span>{t(`Version ${card.version}`, `版本 ${card.version}`)}</span>}
      {card.updated && <span>{t(`Updated ${card.updated}`, `更新于 ${card.updated}`)}</span>}
    </div>
    {digest || card.author.startsWith("Game Discovery Lens") ? <p className="source-excerpt">{card.excerpt}</p>
      : <blockquote className="source-excerpt">{card.excerpt}</blockquote>}
    {card.kind === "mod" && <div className="source-requires">
      <strong>{t("Required mods", "前置 Mod")}</strong>
      {requirements.length ? requirements.map(([name, url]) => url
        ? <a key={name} href={url} target="_blank" rel="noreferrer">{name} <ArrowUpRight size={12} aria-hidden="true" /></a>
        : <span key={name}>{name}</span>) : <span>{t("None listed in the source", "资料中未列出")}</span>}
    </div>}
    <Verdict verdict={card} kind={card.kind} expanded={comparing} />
    {Number(card.passageCount) > 1 && <BodyReader card={card} appId={appId} />}
  </article>;
}

function SourceOverview({ search, results, directAnswers }: { search: SourceSearch; results: SourceCard[]; directAnswers: boolean }) {
  const { language, t } = useI18n();
  const { data, pending, error, run } = useSourceRequest<SourceSummary>();
  const generate = () => run((signal) => summarizeSources(search, language, signal));
  if (pending) return <p className="patch-summary-status" role="status">
    {directAnswers ? t("Checking the sources…", "正在核对资料…")
      : t("Local DeepSeek is summarizing the entries…", "本地 DeepSeek 正在整理资料，可先阅读下方原文。")}
  </p>;
  const citations = data ? citedPassages(data, search, results) : [];
  const cited = citations[0];
  if (cited && data?.text?.trim()) {
    const direct = data.method === "extractive";
    const notes = results.find((card) => card.key === cited.key)?.author.startsWith("Game Discovery Lens");
    return <aside className="patch-summary" role="status">
      <strong>{direct ? (notes ? t("From bilingual notes", "摘自双语整理") : t("Source excerpt", "原文摘录"))
        : t("Local DeepSeek summary", "本地 DeepSeek 总结")}</strong>
      <p>{direct ? cited.quote : data.text}</p>
      {citations.length > 1 ? <ol className="source-citations" aria-label={t("Supporting passages", "引用依据")}>
        {citations.map((ref) => <li key={`${ref.key}:${ref.quote}`}>
          <a href={ref.url} target="_blank" rel="noreferrer">{ref.title} <ArrowUpRight size={13} aria-hidden="true" /></a>
          <blockquote className="source-excerpt" cite={ref.url}>{ref.quote}</blockquote>
        </li>)}
      </ol> : <>
        {!direct && data.text.trim() !== cited.quote.trim() && (
          cited.key.startsWith("digest:") ? <div className="source-excerpt"><strong>{t("Community digest", "社区观点摘编")}</strong> {cited.quote}</div>
            : notes ? <p className="source-excerpt"><strong>{t("Bilingual notes", "双语整理")}</strong> {cited.quote}</p>
            : <blockquote className="source-excerpt">{cited.quote}</blockquote>
        )}
        <a href={cited.url} target="_blank" rel="noreferrer">{cited.title} <ArrowUpRight size={13} aria-hidden="true" /></a>
      </>}
    </aside>;
  }
  return <div className="patch-summary-status">
    {error ? <span role="alert">{t("The request failed. Please try again.", "请求失败，请稍后重试。")}</span>
      : data && <span role="status">{directAnswers
        ? t("No verified answer is available. Check the sources below.", "暂时没有可核实的回答，请查看下方资料。")
        : t("No summary with a matching quote is available. Read the sources below.", "暂时没有能与引文对应的总结，仍可查看下方资料。")}</span>}
    <button type="button" className="ghost-button" onClick={generate}><Sparkles size={15} aria-hidden="true" />
      {directAnswers ? (error ? t("Retry answer", "重试回答") : t("Answer from sources", "从资料中回答"))
        : error || data ? t("Retry summary", "重试总结") : t("Summarize with local DeepSeek", "用本地 DeepSeek 总结")}</button>
  </div>;
}
