import { MessageSquareQuote, Search, Sparkles } from "lucide-react";
import { Fragment } from "react";
import { useI18n } from "../i18n";
import { vibeLink } from "../lib/vibeSentence";
import { reviewExamples } from "../services/reviewSearch";
import { DATA_MODE } from "../services/runtime";
import type { ReviewSearchResponse } from "../types";
import { VibeCard, type ResultProps } from "./VibeCard";

/** Games whose players wrote something close to the sentence. */
export function ReviewResults({ response, question, onSearchCatalog, ...props }: ResultProps & {
  response: ReviewSearchResponse; question: string; onSearchCatalog: (text: string) => void;
}) {
  const { t } = useI18n();
  const { ready, results } = response;
  if (!ready) return <NotReady />;
  return <>
    <div className="section-heading">
      <h2><MessageSquareQuote size={16} aria-hidden="true" />{t("What players wrote", "玩家这样写过")}</h2>
      <span role="status">{t(`${results.length} ${results.length === 1 ? "game" : "games"}`, `${results.length} 款`)}</span>
    </div>
    {results.length > 0 ? <ol className="vibe-list">{results.map((result) => <VibeCard key={result.appId} result={result} {...props}
      details={<small className="review-mentions">{t(`${result.mentions} close ${result.mentions === 1 ? "review" : "reviews"}`, `${result.mentions} 条评论意思接近`)}</small>}>
      {result.quotes.map((quote) => <Fragment key={quote.text}>
        <blockquote lang="en">{quote.text}</blockquote>
        {!quote.positive && <small className="review-negative">{t("This player does not recommend the game", "写这句的玩家不推荐这款游戏")}</small>}
      </Fragment>)}
    </VibeCard>)}</ol>
      : <p className="empty-state">{t("No review comes close to this. Try describing it another way.", "没有评论和这句话意思接近，换个说法试试。")}</p>}
    <p className="review-elsewhere"><button type="button" className="small-button" onClick={() => onSearchCatalog(question)}><Search size={14} aria-hidden="true" />
      {t("Search titles, genres and prices instead", "改按名称、类型和价格搜")}</button></p>
  </>;
}

function NotReady() {
  const { t } = useI18n();
  return <div className="empty-state" role="status">
    <p>{DATA_MODE === "demo"
      ? t("Demo mode has stored answers for these sentences only. To search with your own, start the backend as described in the README.", "体验模式只存了下面几句的结果。想用自己的话搜，请按 README 启动后端。")
      : t("Player reviews have not been imported yet. Run python -m app.scripts.sync_reviews on the server, as described in the README.", "还没有导入玩家评论。请按 README 在后端运行 python -m app.scripts.sync_reviews。")}</p>
    {DATA_MODE === "demo" && <ReviewExamples />}
  </div>;
}

export function ReviewExamples() {
  const { language } = useI18n();
  return <p className="vibe-suggestions">{reviewExamples.map((example) =>
    <a key={example.en} className="small-button" href={vibeLink(example[language], true)}>{example[language]}</a>)}</p>;
}

/** Offered where the catalog search ends. */
export function ReviewSearchLink({ sentence }: { sentence: string }) {
  const { t } = useI18n();
  return <a className="small-button review-search-link" href={vibeLink(sentence, true)}><MessageSquareQuote size={14} aria-hidden="true" />
    {t("Find this in what players wrote", "在玩家评论里找这句话")}</a>;
}

export function ReviewMethod({ source }: { source: NonNullable<ReviewSearchResponse["source"]> }) {
  const { t } = useI18n();
  const count = (value: number) => value.toLocaleString("en");
  return <section className="insight-panel">
    <div className="section-heading"><h2><Sparkles size={18} aria-hidden="true" />{t("How these were picked", "怎么挑出来的")}</h2><span className="source-label">{t("Steam reviews", "Steam 评论")}</span></div>
    <p className="insight-verdict">{t("Your sentence is compared by meaning, not by words, with what players wrote. Games with more and closer matches come first.",
      "把你的话和玩家评论比较意思，不要求用词相同。意思接近的句子越多、越像，游戏就越靠前。")}</p>
    <p className="supporting-note insight-basis">{t(
      `Searches ${count(source.sentences)} sentences from ${count(source.reviews)} English reviews of ${source.games} games, collected on ${source.fetchedOn}. You can ask in Chinese or English. Quotes are the players' own words, and “not” is easily missed, so read them before you decide.`,
      `范围是 ${source.games} 款游戏的 ${count(source.reviews)} 条英文评论，共 ${count(source.sentences)} 句，${source.fetchedOn} 收集。中文英文都能搜。引用的是玩家英文原话。“不”这类否定容易被忽略，决定前请看看原话。`)}</p>
  </section>;
}
