import { ArrowLeft, Gamepad2, Sparkles, Tags, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { catalogTitleForApp } from "../data/gameArtwork";
import { useReviewReasons } from "../hooks/useReviewReasons";
import { useVibeAnswer } from "../hooks/useVibeAnswer";
import { useI18n } from "../i18n";
import { comparative, featuredVibe, vibeDirections, vibeLink, vibeSentence } from "../lib/vibeSentence";
import type { VibeDirection, VibeGame, VibeResult, VibeSearchResponse } from "../types";
import { GameArtwork } from "./GameArtwork";
import { ReviewMethod, ReviewResults } from "./ReviewResults";
import { SearchForm } from "./SearchControls";
import { ErrorNotice } from "./ui";
import { VibeCard, type ResultProps } from "./VibeCard";
import "./vibe.css";

/**
 * Discover, while it answers from player reviews instead of filtering the catalog: either "like this
 * game, but darker", or any other sentence by its meaning.
 */
export function VibeWorkspace({ question, inReviews, onSearch, onSearchCatalog, onReturn, collectionPanel, ...results }: ResultProps & {
  question: string;
  inReviews: boolean;
  onSearch: (text: string, fromReviews: boolean) => void;
  onSearchCatalog: (text: string) => void;
  onReturn: () => void;
  collectionPanel: ReactNode;
}) {
  const { language, t } = useI18n();
  const { answer, error, loading, retry } = useVibeAnswer(question, inReviews);
  const { response = null, reviews = null } = answer ?? {};
  const reasons = useReviewReasons(question, answer?.question === question && !loading ? reviews : null);
  const fromReviews = inReviews || (answer?.question === question && reviews?.ready === true);
  const [draft, setDraft] = useState(question);
  const [shown, setShown] = useState(question);
  // Not an effect: that can run after the answer is on screen, with the old question still in the box.
  if (shown !== question) {
    setShown(question);
    setDraft(question);
  }
  return <main className="workspace workspace--player">
    <header className="topbar">
      <div>
        <p className="eyebrow"><Gamepad2 size={14} aria-hidden="true" /> {t("Discover / Play / Repeat", "发现 / 畅玩 / 再来一局")}</p>
        <h2 tabIndex={-1}>{t("Find your next ", "发现你的下一款")}<span>{t("game.", "游戏。")}</span></h2>
        <p className="audience-intro">{t("Discover games for your taste and budget, then save your next adventure.", "按喜好和预算发现游戏，收藏你的下一场冒险。")}</p>
      </div>
      <div className="workspace-actions"><button className="browse-search-button" type="button" onClick={onReturn}><ArrowLeft size={16} aria-hidden="true" />{t("Back to recommendations", "返回推荐")}</button></div>
    </header>
    <section className="search-panel" id="game-search-panel">
      <SearchForm view="player" value={draft} onChange={setDraft} loading={loading}
        onSubmit={() => draft.trim() ? onSearch(draft, fromReviews) : onReturn()} />
      {response?.reference && <Conditions reference={response.reference} direction={response.direction} onReturn={onReturn} />}
    </section>
    <section className="content-grid">
      <div className="catalog-panel" aria-busy={loading}>
        {response && !response.reference && <UnknownGame response={response} searched={!!reviews?.ready} />}
        {error ? <ErrorNotice message={error} onRetry={retry} disabled={loading} />
          : reviews ? (!response || reviews.ready) && <ReviewResults response={reviews} question={answer!.question} reasons={reasons} onSearchCatalog={onSearchCatalog} {...results} />
          : response?.reference ? <Results response={response} question={answer!.question} {...results} />
            : <p className="empty-state" role="status">{loading ? t("Reading what players wrote…", "正在翻玩家的评论…")
              : <>{t("Name a game you like and say what should change, or describe the game you want. For example, ", "写一款你喜欢的游戏，再说想要它更怎样；或者直接描述你想玩什么。例如")}
                <a href={vibeLink(featuredVibe[language])}>{featuredVibe[language]}</a></>}</p>}
      </div>
      <div className="insight-stack">
        {response?.reference && <Method response={response} reference={response.reference} />}
        {reviews?.source && <ReviewMethod source={reviews.source} />}
        {collectionPanel}
      </div>
    </section>
  </main>;
}

function Conditions({ reference, direction, onReturn }: { reference: VibeGame; direction: VibeDirection | null; onReturn: () => void }) {
  const { language, t } = useI18n();
  const choose = (next: VibeDirection | null) => { window.location.hash = vibeLink(vibeSentence(reference, next, language)); };
  return <div className="vibe-conditions">
    <div className="vibe-reference">
      <GameArtwork name={catalogTitleForApp(reference.appId) ?? reference.name} />
      <span>{t("Based on", "参考")}</span><strong>{reference.name}</strong>
      <button type="button" onClick={onReturn} aria-label={t(`Remove ${reference.name}`, `移除参考游戏 ${reference.name}`)}><X size={14} aria-hidden="true" /></button>
    </div>
    <div className="vibe-directions" role="group" aria-label={t("What should change", "想要的方向")}>
      {vibeDirections.map((option) => <button key={comparative(option, "en")} type="button" onClick={() => choose(option)}
        aria-pressed={option.axis === direction?.axis && option.sign === direction.sign}>{capitalize(comparative(option, language))}</button>)}
      <button type="button" aria-pressed={!direction} onClick={() => choose(null)}>{t("Just similar", "只要相似")}</button>
    </div>
  </div>;
}

/** Above the reviews when the sentence compares with a game that is not covered. */
function UnknownGame({ response, searched }: { response: VibeSearchResponse; searched: boolean }) {
  const { language, t } = useI18n();
  const { direction, suggestions, source } = response;
  return <div className="vibe-notice" role="alert">
    <p>{t(`We could not tell which game you mean. Reviews of ${source.games} games are included so far. Try another name, in English or Chinese.`,
      `没认出你说的是哪款游戏。目前收录了 ${source.games} 款游戏的评论，换个名字试试，中文英文都可以。`)}</p>
    {searched && <p>{t("Below are games whose players wrote something close to your whole sentence.", "下面是按整句话的意思，在玩家评论里找到的游戏。")}</p>}
    {suggestions.length > 0 && <p className="vibe-suggestions"><span>{t("Did you mean", "是不是")}</span>{suggestions.map((game) =>
      <a key={game.appId} className="small-button" href={vibeLink(vibeSentence(game, direction, language))}>{language === "zh" && game.nameZh ? game.nameZh : game.name}</a>)}</p>}
  </div>;
}

function Results({ response, question, ...props }: ResultProps & { response: VibeSearchResponse; question: string }) {
  const { language, t } = useI18n();
  const { reference, direction, unrecognized, results } = response;
  if (!reference) return null;
  const change = direction && comparative(direction, language);
  // Both bars of every card share one scale, so the cards can be compared with each other.
  const scale = Math.max(10, ...results.flatMap(({ share }) => share ? [share.game, share.reference] : []));
  return <>
    <div className="section-heading">
      <h2><Tags size={16} aria-hidden="true" />{change ? t(`Like ${reference.name}, but ${change}`, `和 ${reference.name} 相近，但${change}`)
        : t(`Similar to ${reference.name}`, `和 ${reference.name} 相近`)}</h2>
      <span role="status">{t(`${results.length} ${results.length === 1 ? "game" : "games"}`, `${results.length} 款`)}</span>
    </div>
    {unrecognized && <p className="vibe-notice">{direction
      ? t(`“${unrecognized}” was not understood, so these results do not take it into account.`, `没看懂“${unrecognized}”，下面的结果没有考虑这部分。`)
      : t(`“${unrecognized}” was not understood, so these are simply similar games. You can ask for darker, cozier, harder or easier.`,
        `还听不懂“${unrecognized}”，先按相似来找。目前能选的方向是更阴暗、更温馨、更难、更简单。`)}{" "}
      <a href={vibeLink(question, true)}>{t("Search player reviews for the whole sentence", "改用整句话搜玩家评论")}</a></p>}
    {results.length > 0 ? <ol className="vibe-list">{results.map((result) => <Card key={result.appId} result={result} reference={reference}
      direction={direction} scale={scale} {...props} />)}</ol>
      : <p className="empty-state">{t(`No game here is clearly ${change} than ${reference.name}. Pick another direction above, or look for similar games.`,
        `收录的游戏里，没有比 ${reference.name} 明显${change}的。可以在上面换个方向，或选“只要相似”。`)}</p>}
  </>;
}

function Card({ result, reference, direction, scale, ...props }: ResultProps & {
  result: VibeResult; reference: VibeGame; direction: VibeDirection | null; scale: number;
}) {
  const { language, t } = useI18n();
  return <VibeCard result={result} {...props}
    details={result.shared.length > 0 && <div className="tag-row" aria-label={t("In common", "共同点")} role="group">{result.shared.map((concept) => <span key={concept.key}>{concept[language]}</span>)}</div>}>
    {result.share && direction && <Meter share={result.share} axis={direction.axis} name={result.name} reference={reference.name} scale={scale} />}
    {result.quotes.map((quote) => <blockquote key={quote} lang="en">{quote}</blockquote>)}
  </VibeCard>;
}

function Meter({ share, axis, name, reference, scale }: {
  share: NonNullable<VibeResult["share"]>; axis: VibeDirection["axis"]; name: string; reference: string; scale: number;
}) {
  const { t } = useI18n();
  const topic = axis === "dark" ? share.side === "more" ? t("a dark mood", "阴暗氛围") : t("a cozy mood", "温馨氛围")
    : share.side === "more" ? t("being hard", "难度高") : t("being easy", "难度低");
  const bar = (value: number) => ({ width: `${value / scale * 100}%` });
  return <div className="vibe-meter" role="img" aria-label={t(`${share.game}% of reviews of ${name} talk about ${topic}, against ${share.reference}% for ${reference}`,
    `${name} 有 ${share.game}% 的评论谈到${topic}，${reference} 是 ${share.reference}%`)}>
    <p>{t(`Reviews that talk about ${topic}`, `谈到${topic}的评论`)}</p>
    <span>{t("This game", "这款")}</span><i><b style={bar(share.game)} /></i><strong>{share.game}%</strong>
    <span>{reference}</span><i><b className="vibe-meter-reference" style={bar(share.reference)} /></i><em>{share.reference}%</em>
  </div>;
}

function Method({ response, reference }: { response: VibeSearchResponse; reference: VibeGame }) {
  const { language, t } = useI18n();
  const { direction, source } = response;
  return <section className="insight-panel">
    <div className="section-heading"><h2><Sparkles size={18} aria-hidden="true" />{t("How these were picked", "怎么挑出来的")}</h2><span className="source-label">{t("Steam reviews", "Steam 评论")}</span></div>
    <p className="insight-verdict">{direction
      ? t(`First the games that play most like ${reference.name}, then only those whose reviews are clearly ${comparative(direction, language)}.`,
        `先找玩法接近 ${reference.name} 的游戏，再留下评论里明显${comparative(direction, language)}的那些。`)
      : t(`Games whose players describe the gameplay most like ${reference.name}, or bring it up themselves.`,
        `玩家描述的玩法最接近 ${reference.name}，或者玩家自己就拿它来比较。`)}</p>
    <p className="supporting-note insight-basis">{t(
      `Based on ${source.reviews.toLocaleString("en")} English reviews of ${source.games} games, collected on ${source.fetchedOn}. Quotes are the players' own words. A percentage is the share of reviews that bring something up, not a score.`,
      `依据 ${source.games} 款游戏的 ${source.reviews.toLocaleString("en")} 条英文评论，${source.fetchedOn} 收集。引用的是玩家英文原话，没有改写。百分比是谈到这一点的评论占比，不是评分。`)}</p>
  </section>;
}

function capitalize(word: string) {
  return word[0].toUpperCase() + word.slice(1);
}
