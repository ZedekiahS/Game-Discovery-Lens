import { ArrowUpRight, BookOpen, RefreshCw } from "lucide-react";
import { useCallback, useState } from "react";
import { useSourceRequest } from "../hooks/useSourceRequest";
import { useI18n } from "../i18n";
import { readPassages, SOURCE_PAGE_SIZE, type SourceCard, type SyncStatus, type WikiSync } from "../services/warhammerSources";
import { Verdict } from "./WarhammerChecks";
import { ErrorNotice } from "./ui";

export function RefreshStatus({ sync }: { sync: SyncStatus }) {
  const { t, language } = useI18n();
  const { automatic, official, community } = sync;
  const when = (time: number) => new Date(time * 1000).toLocaleString(language === "zh" ? "zh-CN" : "en-US",
    { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const failed = official?.failed || community?.failed;
  return <details className="wh-refresh">
    <summary><RefreshCw size={14} aria-hidden="true" />
      {automatic ? t("Auto-sync", "自动同步") : t("Auto-sync inactive", "自动同步未运行")}
      {official?.lastSuccess && <span>{t("Release checked", "上次核对正式版")} {when(official.lastSuccess)}</span>}
      {failed && <strong>{t("Sync failed", "同步失败")}</strong>}
      {automatic && (official?.running || community?.running) && <span>{t("Refreshing…", "更新中…")}</span>}
    </summary>
    <p>{t("Checks official updates every 6 hours and community sources daily while the sync service is running.",
          "同步服务运行期间，每 6 小时检查官方版本，每天更新社区资料。")}</p>
    {([["official", t("Official notes", "官方公告")], ["community", t("Community sources", "社区资料")]] as const).map(([key, label]) => {
      const job = sync[key];
      return job && <p key={key}>{label}
        {job.lastSuccess && <> · {t("Last synced", "上次成功")} {when(job.lastSuccess)}</>}
        {job.failed && <strong> · {t("Refresh failed, previous data retained", "更新失败，保留上次资料")}</strong>}
        {automatic && job.next && <> · {t("Next check", "下次检查")} {when(job.next)}</>}
      </p>;
    })}
    {!automatic && <code>docker compose --profile warhammer up -d --build warhammer-sync</code>}
  </details>;
}

export function WikiCoverage({ coverage, failed }: { coverage: WikiSync; failed?: boolean }) {
  const { t } = useI18n();
  const { configured, fresh, cached, missing, notes, license } = coverage;
  const version = /^https:\/\/creativecommons\.org\/licenses\/by-nc-sa\/(3\.0|4\.0)\/$/.exec(license)?.[1];
  return <div className="wiki-coverage" role="status">
    <strong>{failed ? t("Wiki & guides · last saved", "Wiki 与攻略 · 上次收录") : t("Wiki & guides", "Wiki 与攻略")}</strong>
    {configured > 0 && <span>{t(`${fresh} of ${configured} pages verified`, `已核实 ${fresh} / ${configured} 页`)}</span>}
      {coverage.snapshot && <span>{t("Offline snapshot", "离线快照")} · {coverage.snapshot}</span>}
    {cached > 0 && <span className="wiki-warning">{t(`${cached} cached`, `沿用缓存 ${cached} 页`)}</span>}
    {missing > 0 && <span className="wiki-warning">{t(`${missing} unavailable`, `暂缺 ${missing} 页`)}</span>}
    {notes > 0 && <span>{t(`${notes} bilingual notes`, `双语整理 ${notes} 条`)}</span>}
    {version && fresh + cached > 0 && <a href={license} target="_blank" rel="noreferrer">
      {t("Wiki excerpts", "Wiki 摘录")} · CC BY-NC-SA {version}</a>}
  </div>;
}

export function BodyReader({ card, appId }: { card: SourceCard; appId?: number }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return <div className="wh-body">
    <button type="button" className="ghost-button" aria-expanded={open} onClick={() => setOpen(!open)}>
      <BookOpen size={15} aria-hidden="true" />{open ? t("Collapse", "收起正文")
        : t(`Read ${card.passageCount} passages`, `阅读正文 · ${card.passageCount} 段`)}
    </button>
    {open && <Passages card={card} appId={appId} />}
  </div>;
}

function Passages({ card, appId }: { card: SourceCard; appId?: number }) {
  const { t } = useI18n();
  const [offset, setOffset] = useState(0);
  const load = useCallback((signal: AbortSignal) => readPassages(card.key, offset, signal, appId), [card.key, offset, appId]);
  const { data, pending, error, run } = useSourceRequest(load);
  if (error) return <ErrorNotice message={error} onRetry={() => run(load)} />;
  if (!data || pending) return <p role="status">{t("Loading passages…", "加载正文中…")}</p>;
  if (!data.results.length || data.results[0].url !== card.url || data.results[0].updated !== card.updated) {
    return <p role="status">{t("This source changed. Refresh the page to read it.", "资料已更新，请刷新页面后阅读。")}</p>;
  }
  return <div className="wh-reader">
    <div className="wh-reader-nav">
      <span role="status">{offset + 1}–{offset + data.results.length} / {data.total}</span>
      {offset > 0 && <button type="button" className="ghost-button" onClick={() => setOffset(offset - SOURCE_PAGE_SIZE)}>
        {t("Previous passages", "上一组")}</button>}
      {offset + data.results.length < data.total && <button type="button" className="ghost-button" onClick={() => setOffset(offset + SOURCE_PAGE_SIZE)}>
        {t("Next passages", "下一组")}</button>}
    </div>
    {data.results.map((item, i) => <section key={offset + i}>
      <p className="source-excerpt"><small>{offset + i + 1}</small> {item.excerpt}</p>
      {item.evidence.length > 0 && <Verdict verdict={item} kind={item.kind} expanded={item.status === "outdated"} />}
    </section>)}
    <a href={card.url} className="patch-source" target="_blank" rel="noreferrer">
      {t("View original", "查看原始页面")} <ArrowUpRight size={12} aria-hidden="true" /></a>
  </div>;
}
