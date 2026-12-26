import { ArrowUpRight, HardDrive, RefreshCw } from "lucide-react";
import { useSourceRequest } from "../hooks/useSourceRequest";
import { useI18n } from "../i18n";
import { scanLocalMods, type LocalIssue, type ModReport } from "../services/warhammerLocalMods";

const workshop = /^https:\/\/steamcommunity\.com\/sharedfiles\/filedetails\/\?id=\d+$/;

export function WarhammerLocalMods() {
  const { t, language } = useI18n();
  const { data, pending, run } = useSourceRequest(scanLocalMods);
  return <section className="source-entry wh-local" aria-labelledby="local-mod-heading">
    <div className="section-heading">
      <h3 id="local-mod-heading"><HardDrive size={17} aria-hidden="true" />{t("Installed mods", "本机 Mod 检查")}</h3>
      {data?.status === "ok" && <span>{t("Scanned", "扫描时间")} <time dateTime={data.scannedAt}>
        {new Date(data.scannedAt).toLocaleString(language === "zh" ? "zh-CN" : "en-US")}
      </time></span>}
      <button type="button" className="ghost-button" disabled={pending} onClick={() => run(scanLocalMods)}>
        <RefreshCw size={14} aria-hidden="true" />{t("Scan again", "重新扫描")}
      </button>
    </div>
    {pending ? <p role="status">{t("Reading installed packs and load order…", "正在读取本机 Mod 包和加载顺序…")}</p>
      : data?.status === "ok" ? <Report report={data} />
      : data?.status === "no_steam" ? <p role="status">{t("Steam was not found on this computer.", "未在本机找到 Steam。")}</p>
      : data?.status === "not_installed" ? <p role="status">{t("Warhammer III was not found in the local Steam libraries.", "在本机 Steam 库中未找到已安装的《战锤 3》。")}</p>
      : <p role="status">{t("Local scan unavailable. Start the frontend from the project root with", "本机扫描不可用。请在项目根目录运行")} <code>scripts/start-frontend.ps1</code></p>}
  </section>;
}

function Report({ report }: { report: ModReport }) {
  const { t, language } = useI18n();
  const { rows, source, previousMatch, issues, warnings, pairs } = report;
  const enabled = rows.filter((row) => row.enabled === true).length;
  const unknown = rows.filter((row) => row.enabled === null).length;
  const actionable = issues.filter((issue) => issue.severity !== "info").length;
  const sources = {
    launcher: t("CA launcher", "CA 启动器"), used_mods: t("Last launch", "上次启动记录"),
    wh3mm: "WH3 Mod Manager", none: t("No load order found", "未找到加载顺序"),
  };
  return <details>
    <summary>
      {t("Scan report", "扫描报告")} · {t(`${rows.length} packs`, `${rows.length} 个包`)} · {t(`${enabled} enabled`, `已启用 ${enabled}`)}
      {unknown > 0 && <> · {t(`${unknown} unverified`, `状态未知 ${unknown}`)}</>}
      <span className={actionable ? "source-status changed" : "source-status"}>{t(`${actionable} to review`, `${actionable} 项需关注`)}</span>
      {pairs.unknown > 0 && <span>{t(`${pairs.unknown} unverified pairs`, `${pairs.unknown} 个组合待核实`)}</span>}
    </summary>
    <div className="source-meta">
      <strong>{sources[source]}</strong>
      {report.current && <span>{t("Reference version", "对照版本")} {report.current}</span>}
      {previousMatch !== null && (previousMatch
        ? <span>{t("Matches the last launch order", "与上次启动顺序一致")}</span>
        : <strong className="wh-caution">{t("Order differs from the last launch", "与上次启动顺序不同")}</strong>)}
    </div>
    {warnings.map((warning, i) => <p key={i} className="wh-caution">{warning[language]}</p>)}
    <p>{t("Pairs checked", "已检查组合")} {pairs.checked} · {t("With evidence", "有依据")} {pairs.confirmed} · {t("Unknown", "待核实")} {pairs.unknown}</p>
    <p>{t("Evidence covers file overlaps, dependencies, load order and author notes. Compatibility is unknown for undocumented pairs. No in-game testing is performed.",
      "依据包括同名文件、前置依赖、加载顺序和作者说明，未经游戏实测。没有作者声明的组合仍无法确认兼容性。")}</p>
    <p>{t("The local check keeps your mod list private and leaves files and load order unchanged.",
      "仅在本机核对，不上传清单，也不修改文件或加载顺序。")}</p>
    {issues.length > 0 && <ul className="wh-mod-list" aria-label={t("Findings and evidence", "检查结果与依据")}>
      {issues.map((issue, i) => <Finding key={i} issue={issue} />)}
    </ul>}
    {rows.length > 0 && <details>
      <summary>{t("Installed packs and load order", "安装清单与加载顺序")} ({rows.length})</summary>
      <ul className="wh-mod-list">
        {rows.slice().sort((a, b) => (a.position ?? Infinity) - (b.position ?? Infinity)).map((row, i) =>
          <li key={i} className="wh-pack">
            <strong>{row.position === null ? "—" : `#${row.position}`}</strong>
            <div>
              {workshop.test(row.url)
                ? <a href={row.url} target="_blank" rel="noreferrer">{row.title || row.pack} <ArrowUpRight size={12} aria-hidden="true" /></a>
                : <strong>{row.title || row.pack}</strong>}
              {row.title && row.title !== row.pack && <p>{row.pack}</p>}
              {!row.known && <p>{t("No author notes on file", "未收录作者说明")}</p>}
              {row.movie && <p className="wh-caution">{t("Movie pack may load automatically", "Movie 包可能自动加载")}</p>}
            </div>
            <span>{row.enabled === null ? t("Unknown", "状态未知") : row.enabled ? t("Enabled", "已启用") : t("Disabled", "未启用")}</span>
          </li>)}
      </ul>
    </details>}
  </details>;
}

function Finding({ issue }: { issue: LocalIssue }) {
  const { t, language } = useI18n();
  const labels = {
    conflict: t("Conflict", "兼容性冲突"), missing: t("Missing requirement", "缺少前置"),
    disabled: t("Disabled requirement", "前置未启用"), order: t("Load order", "加载顺序"),
    patch: t("Compatibility patch", "兼容补丁"), outdated: t("Version risk", "版本风险"),
    overlap: t("File overlap", "同名文件"), dependency: t("Requirement enabled", "前置已启用"),
    compatible: t("Author states compatibility", "作者声明兼容"),
    duplicate: t("Duplicate pack", "重复包"), unknown: t("Unverified", "待核实"),
  };
  const tone = { error: "conflict", warning: "changed", info: "" }[issue.severity];
  return <li>
    <span className={`source-status ${tone}`}>{labels[issue.kind]}</span> <strong>{issue.packs.join(" · ")}</strong>
    <p>{issue.reason[language]}</p>
    {issue.evidence && <blockquote className="source-excerpt">{issue.evidence}</blockquote>}
    {workshop.test(issue.url) && <a href={issue.url} target="_blank" rel="noreferrer">{t("View on Steam Workshop", "查看创意工坊原文")} <ArrowUpRight size={12} aria-hidden="true" /></a>}
  </li>;
}
