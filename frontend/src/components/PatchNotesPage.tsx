import { ArrowUpRight, Gauge, GitCommitVertical, History, List, MessageSquareQuote, Search } from "lucide-react";
import { useEffect, useState, type KeyboardEvent } from "react";
import { useI18n } from "../i18n";
import { usePatchNotesAnswer, usePatchNotesStatus } from "../hooks/usePatchNotes";
import {
  latestVersion, patchNotesAddress, patchNotesExamples, QUESTION_LIMIT,
  type Bilingual, type PatchAnswer, type PatchBranch, type PatchBranchState, type PatchChange, type PatchSummary,
} from "../services/patchNotes";
import { DATA_MODE } from "../services/runtime";
import { ErrorNotice } from "./ui";
import "./patch-notes.css";

const KINDS: Record<string, Bilingual> = {
  buff: { zh: "增强", en: "Buff" }, nerf: { zh: "削弱", en: "Nerf" }, rework: { zh: "重做", en: "Rework" },
  change: { zh: "调整", en: "Change" }, add: { zh: "新增", en: "New" }, remove: { zh: "移除", en: "Removed" },
  revert: { zh: "回退", en: "Reverted" }, fix: { zh: "修复", en: "Fix" }, note: { zh: "说明", en: "Note" },
};
const SECTIONS: Record<string, Bilingual> = {
  balance: { zh: "内容与平衡", en: "Content and balance" }, bugfix: { zh: "修复", en: "Bug fixes" }, art: { zh: "美术", en: "Art" },
  audio: { zh: "音频", en: "Audio" }, ui: { zh: "界面", en: "Interface" }, text: { zh: "文本", en: "Text" },
  performance: { zh: "性能", en: "Performance" }, modding: { zh: "模组", en: "Modding" }, intro: { zh: "公告说明", en: "Introduction" },
};
const VISIBLE_EXAMPLES = 3;

export function PatchNotesPage({ question }: { question: string }) {
  const { t, language } = useI18n();
  const { status, error: statusError, retry: retryStatus } = usePatchNotesStatus();
  const imported = !!status && status.patches > 0;
  const { answer, notStored, loading, error, retry, summary } = usePatchNotesAnswer(question, imported, !!status?.summaries);
  const [draft, setDraft] = useState(question);
  useEffect(() => setDraft(question), [question]);
  const latest = status && latestVersion(status);

  function ask() {
    const next = draft.trim();
    if (next && next === question) retry();
    else window.location.hash = patchNotesAddress(next);
  }
  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    ask();
  }
  const exampleLink = (example: Bilingual) =>
    <a key={example.en} className="scenario-button" href={patchNotesAddress(example[language])}>{example[language]}</a>;

  return <main className="workspace workspace--player patch-page">
    <header className="topbar">
      <div>
        <p className="eyebrow"><History size={14} aria-hidden="true" /> {t("Updates / Official notes", "版本情报 / 官方公告")}</p>
        <h2>{t("Slay the Spire 2, ", "杀戮尖塔 2，")}<span>{t("what changed?", "改了什么？")}</span></h2>
        <p className="audience-intro">{t("Answers come only from the official patch notes, each with its source. If the notes don't say, you'll be told so.", "只根据官方补丁公告回答，每条都附原文。公告没写的，会直接说查不到。")}</p>
      </div>
      {imported && <dl className="patch-coverage">
        <div><dt>{t("Patch notes", "收录公告")}</dt><dd>{t(`${status.patches}`, `${status.patches} 篇`)}</dd></div>
        {latest && <div><dt>{t("Up to", "更新到")}</dt><dd>{latest.version}<small>{latest.date}</small></dd></div>}
      </dl>}
    </header>

    {statusError ? <ErrorNotice message={statusError} onRetry={retryStatus} />
      : status && !imported ? <NotImported />
      : <>
        <section className="search-panel">
          <form className="search-form" onSubmit={(event) => { event.preventDefault(); ask(); }}>
            <div className="search-label-row">
              <label htmlFor="patch-question">{t("Ask about a change", "问版本改动")}</label>
              <p id="patch-question-hint">{t("A card, a relic, an enemy, or a version.", "一张牌、一件遗物、一个敌人，或某个版本。")}</p>
            </div>
            <textarea id="patch-question" rows={1} maxLength={QUESTION_LIMIT} aria-describedby="patch-question-hint" value={draft}
              placeholder={t("Try: when was Colossus nerfed?", "例如：巨像什么时候被削弱的？")}
              onChange={(event) => setDraft(event.target.value)} onKeyDown={submitOnEnter} />
            <button className="primary-button" type="submit" disabled={!draft.trim() || loading}><Search size={16} aria-hidden="true" />{loading ? t("Looking...", "正在查...") : t("Check the notes", "查公告")}</button>
          </form>
          <div className="search-examples">
            <span>{t("Try:", "试试：")}</span>
            {patchNotesExamples.slice(0, VISIBLE_EXAMPLES).map(exampleLink)}
            <details>
              <summary>{t("More examples", "更多示例")}</summary>
              <div className="scenario-grid">{patchNotesExamples.slice(VISIBLE_EXAMPLES).map(exampleLink)}</div>
            </details>
          </div>
          {DATA_MODE === "demo" && <p className="patch-mode-note">{t("Demo mode answers only these examples. To ask anything, start the backend as described in the README.", "体验模式只能回答这些示例问题。想自由提问，请按 README 启动后端。")}</p>}
          {status?.searchMode === "keyword" && <p className="patch-mode-note">{t("Search by meaning is off, so only the wording of the notes is matched. Rephrase the question if nothing is found.", "目前没有开启语义检索，只按公告里的字词查找。查不到时可以换个说法。")}</p>}
        </section>
        {error ? <ErrorNotice message={error} onRetry={retry} />
          : loading || (question && !status) ? <p className="patch-loading" role="status">{t("Looking through the patch notes...", "正在翻公告...")}</p>
          : notStored ? <div className="patch-answer" role="status"><h3>{t("Demo mode has no stored answer for this question.", "体验模式里没有这个问题的回答。")}</h3><p>{t("Pick one of the examples above.", "可以点上面的示例看看。")}</p></div>
          : answer ? <AnswerView answer={answer} summary={summary} />
          : <div className="empty-state">{DATA_MODE === "demo" ? t("Pick one of the examples above.", "点一个上面的示例看看。") : t("Pick an example, or ask your own question.", "选一个示例，或者直接问。")}</div>}
      </>}
  </main>;
}

function NotImported() {
  const { t } = useI18n();
  return <div className="empty-state patch-import">
    <p>{t("The patch notes have not been imported yet. Run this once in the backend folder, then reload:", "版本公告还没有导入。请在 backend 目录运行一次下面的命令，然后刷新：")}</p>
    <code>python -m app.scripts.sync_patch_notes</code>
  </div>;
}

function AnswerView({ answer, summary }: { answer: PatchAnswer; summary: PatchSummary | null }) {
  const { t, language } = useI18n();
  const found = answer.status === "answered";
  const grouped = answer.route === "version" || answer.route === "pool";
  // A main update repeats beta changes that are already on the track with their release date.
  const track = answer.items.filter((item) => !item.repeatsBeta || item.id === answer.answerId);
  const others = [...answer.items.filter((item) => !track.includes(item)), ...answer.related];
  const states = answer.current.filter((state) => state.values.length > 0);
  // The other changes are the best there is when nothing answers the question.
  const othersTitle = found ? t("Related entries", "其他相关记录") : t("Closest entries", "最接近的几条");

  return <section className={`content-grid patch-result${states.length ? "" : " patch-result--single"}`}>
    <div className="catalog-panel">
      <div className="patch-answer" role="status">
        <h3>{answer.headline[language]}</h3>
        {answer.when[language] && <p>{answer.when[language]}</p>}
        {answer.explained && <blockquote>{answer.detail[language]}</blockquote>}
      </div>
      {summary && <Summary summary={summary} answer={answer} />}
      {track.length > 0 && (grouped ? <ChangeList changes={track} /> : <>
        <div className="section-heading">
          <h2><GitCommitVertical size={16} aria-hidden="true" />{found ? t("How it changed", "改动经过") : t("Its recorded changes", "公告里关于它的改动")}</h2>
          <div className="patch-legend"><span className="beta">{t("Beta", "测试版")}</span><span className="main">{t("Main branch", "正式版")}</span></div>
        </div>
        <ol className="patch-track">{track.map((change) => <TrackStop key={change.id} change={change} cited={change.id === answer.answerId} />)}</ol>
      </>)}
      {answer.notes.length > 0 && <section className="patch-notes-by-developers">
        <div className="section-heading"><h2><MessageSquareQuote size={16} aria-hidden="true" />{t("Developer notes", "开发者说明")}</h2></div>
        {answer.notes.map((note) => <article key={note.id}>
          <ChangeText change={note} />
          <p className="patch-where"><strong>{note.version}</strong><span>{note.date}</span><SourceLink change={note} /></p>
        </article>)}
      </section>}
      {others.length > 0 && <details className="patch-others" open={!found}>
        <summary>{othersTitle}{t(` (${others.length})`, `（${others.length}）`)}</summary>
        <ul>{others.map((change) => <CompactChange key={change.id} change={change} dated />)}</ul>
      </details>}
    </div>
    {states.length > 0 && <CurrentValues states={answer.current} />}
  </section>;
}

function Summary({ summary, answer }: { summary: PatchSummary; answer: PatchAnswer }) {
  const { t } = useI18n();
  const changes = [...answer.items, ...answer.notes, ...answer.related];
  return <aside className="patch-summary">
    <strong>{t("AI summary", "AI 总结")}</strong>
    <p>{summary.text!.split(/(\[\d+\])/).map((part, index) => {
      const source = /^\[(\d+)\]$/.exec(part);
      const change = source && changes.find((item) => item.id === summary.sources[Number(source[1]) - 1]);
      return change ? <a key={index} href={change.url} target="_blank" rel="noreferrer" aria-label={t(`Source: ${change.version}`, `出处：${change.version}`)}>{part}</a> : part;
    })}</p>
    <small>{t("Written by DeepSeek from the entries on this page. Versions and numbers were checked against them.", "由 DeepSeek 根据本页记录写成，版本号和数字已与原文核对。")}</small>
  </aside>;
}

function TrackStop({ change, cited }: { change: PatchChange; cited: boolean }) {
  const { t } = useI18n();
  const beta = change.branch === "beta";
  const main = !beta || change.shippedDate !== null;
  return <li className={cited ? "cited" : undefined}>
    <svg viewBox="0 0 58 76" width="58" height="76" aria-hidden="true">
      {beta && main && <path d="M12 14 C12 44 46 28 46 60" />}
      {beta && <circle className="beta" cx="12" cy="14" r="6" />}
      {main && <circle className="main" cx="46" cy={beta ? 60 : 14} r="6" />}
    </svg>
    <div className="patch-stop">
      <div className="patch-where"><strong>{change.version ?? t("Hotfix", "热修复")}</strong><Kind change={change} /><span>{releaseText(change, t)}</span></div>
      <ValueChanges change={change} />
      <ChangeText change={change} />
      <SourceLink change={change} />
    </div>
  </li>;
}

function releaseText(change: PatchChange, t: (english: string, chinese: string) => string) {
  if (change.branch === "main") return t(`${change.date}, main branch`, `${change.date} 正式版`);
  return change.shippedDate
    ? t(`${change.date} in the beta, ${change.shippedDate} on the main branch with ${change.shippedVersion}`, `${change.date} 测试版，${change.shippedDate} 随 ${change.shippedVersion} 进入正式版`)
    : t(`${change.date} in the beta, not on the main branch yet`, `${change.date} 测试版，还没有进入正式版`);
}

/** The changes of one patch, by the section of the announcement they were in. */
function ChangeList({ changes }: { changes: PatchChange[] }) {
  const { t, language } = useI18n();
  const sections = [...new Set(changes.map((change) => change.section))];
  return <div className="patch-sections">
    <div className="section-heading"><h2><List size={16} aria-hidden="true" />{t("Changes", "改动列表")}</h2><SourceLink change={changes[0]} /></div>
    {sections.map((section, index) => {
      const entries = changes.filter((change) => change.section === section);
      return <details key={section} open={index === 0}>
        <summary>{SECTIONS[section]?.[language] ?? section}{t(` (${entries.length})`, `（${entries.length}）`)}</summary>
        <ul>{entries.map((change) => <CompactChange key={change.id} change={change} />)}</ul>
      </details>;
    })}
  </div>;
}

function CompactChange({ change, dated = false }: { change: PatchChange; dated?: boolean }) {
  return <li>
    <div className="patch-where"><Kind change={change} />{dated && <><strong>{change.version}</strong><span>{change.date}</span><SourceLink change={change} /></>}</div>
    <ChangeText change={change} />
  </li>;
}

function Kind({ change }: { change: PatchChange }) {
  const { language } = useI18n();
  return <span className="patch-kind">{KINDS[change.kind]?.[language] ?? change.kind}</span>;
}

function ValueChanges({ change }: { change: PatchChange }) {
  const { t, language } = useI18n();
  return <>{change.values.map((value, index) => <p key={index} className="patch-delta">
    <span>{value.label[language]}</span><s>{value.old[language]}</s><i aria-hidden="true">→</i><span className="sr-only">{t("changed to", "改为")}</span><b>{value.new[language]}</b>
  </p>)}</>;
}

/** The wording of the announcement, in the reader's language if the developers published one. */
function ChangeText({ change }: { change: PatchChange }) {
  const { t, language } = useI18n();
  const chinese = language === "zh" && change.textZh !== "";
  return <>
    <p className="patch-text" lang={chinese ? "zh-CN" : "en"}>{chinese ? change.textZh : change.text}</p>
    {chinese && change.textZhFrom && <small className="patch-wording">{t(`Chinese wording from ${change.textZhFrom}`, `中文出自 ${change.textZhFrom} 的公告`)}</small>}
  </>;
}

function SourceLink({ change }: { change: PatchChange }) {
  const { t } = useI18n();
  return <a className="patch-source" href={change.url} target="_blank" rel="noreferrer">{t("Read the announcement", "看公告原文")}<ArrowUpRight size={14} aria-hidden="true" /></a>;
}

function CurrentValues({ states }: { states: PatchBranchState[] }) {
  const { t } = useI18n();
  const upgraded = states.some((state) => state.values.some((value) => value.value.en.includes("(")));
  return <div className="insight-stack">
    <section className="insight-panel patch-now">
      <div className="section-heading"><h2><Gauge size={18} aria-hidden="true" />{t("Current values", "现在的数值")}</h2></div>
      <div className="patch-values">{(["main", "beta"] as const).map((branch) =>
        <BranchValues key={branch} branch={branch} state={states.find((state) => state.branch === branch)} />)}
      </div>
      <p className="supporting-note insight-basis">{t("The last values the notes state.", "以公告最后一次写明的为准。")}{upgraded && t(" Brackets hold the upgraded or higher-difficulty value.", "括号内是升级后或高进阶的数值。")}</p>
    </section>
  </div>;
}

function BranchValues({ branch, state }: { branch: PatchBranch; state: PatchBranchState | undefined }) {
  const { t, language } = useI18n();
  return <div className={branch}>
    <h3>{branch === "main" ? t("Main branch", "正式版") : t("Beta", "测试版")}</h3>
    {state?.values.length ? <dl>{state.values.map((item) => {
      const [, base, upgraded = ""] = /^([^()]+)(\([^()]+\))?$/.exec(item.value[language]) ?? ["", item.value[language]];
      return <div key={item.label.en}>
        <dd className={item.value.en.length > 9 ? "long" : undefined}>{base}{upgraded && <small>{upgraded}</small>}</dd>
        <dt>{item.label[language]}{item.since && <span>{t(`since ${item.since}`, `${item.since} 起`)}</span>}</dt>
      </div>;
    })}</dl> : <p className="patch-unstated">{state ? t("Not stated in the notes", "公告没有写明") : t("Not there yet", "还没有这项内容")}</p>}
  </div>;
}
