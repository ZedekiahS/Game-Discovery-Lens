import { ArrowUpRight, ClipboardCheck, GitCompare, Search } from "lucide-react";
import { useId, useState } from "react";
import { useSourceRequest } from "../hooks/useSourceRequest";
import { useI18n } from "../i18n";
import type { Bilingual } from "../services/patchNotes";
import {
  checkGuide, sourceAddress, type SourceKind, type SourceSearch, type SourceStatus, type SourceVerdict,
} from "../services/warhammerSources";
import { ErrorNotice } from "./ui";

const labels: Record<SourceVerdict["status"], Bilingual> = {
  outdated: { zh: "该段已过时", en: "Outdated passage" },
  changed: { zh: "后续有调整，待核实", en: "Later changes to check" },
  current: { zh: "作者标注适用收录的最新正式版", en: "Author lists the latest release on file" },
  unknown: { zh: "证据不足", en: "Insufficient evidence" },
  compatible: { zh: "作者声明兼容", en: "Author states compatibility" },
  conflict: { zh: "存在冲突", en: "Conflict reported" },
  requires_patch: { zh: "需兼容补丁", en: "Compatibility patch needed" },
  requires: { zh: "存在前置依赖", en: "Dependency listed" },
  reference: { zh: "仅供参考", en: "For reference" },
};

export function Verdict({ verdict, kind, expanded }: { verdict: SourceVerdict; kind: SourceKind; expanded: boolean }) {
  const { t, language } = useI18n();
  const { status, reason, evidence } = verdict;
  return <div className="source-verdict">
    <span className={`source-status ${status}`}>{kind === "mod" && status === "outdated"
      ? t("Version support behind", "适配声明待更新") : labels[status][language]}</span>
    {reason[language] && <p>{reason[language]}</p>}
    {evidence.length > 0 && <details open={expanded}>
      <summary>{kind === "mod" ? t("Author notes and sources", "作者说明与依据") : t("Official patch evidence", "官方补丁依据")} ({evidence.length})</summary>
      {evidence.map((item, index) => <div key={index} className="source-evidence">
        <a href={item.url} target="_blank" rel="noreferrer">{item.title} <ArrowUpRight size={13} aria-hidden="true" /></a>
        <span>{[item.version, item.date].filter(Boolean).join(" · ")}</span>
        <p>{item.text}</p>
      </div>)}
    </details>}
  </div>;
}

export function GuideCheck({ appId }: { appId?: number }) {
  const { t } = useI18n();
  const [text, setText] = useState("");
  const [version, setVersion] = useState("");
  const { run, clear, pending, data, error } = useSourceRequest<SourceVerdict>();
  function submit() {
    void run((signal) => checkGuide(text.trim(), version.trim(), signal, appId));
  }
  return <details className="guide-check">
    <summary><ClipboardCheck size={16} aria-hidden="true" />{t("Check a claim against official patches", "核查攻略原句")}</summary>
    <form onSubmit={(event) => { event.preventDefault(); submit(); }}>
      <div className="search-label-row">
        <label htmlFor="guide-claim">{t("Guide passage", "攻略原句")}</label>
        {!appId && <button type="button" className="scenario-button" onClick={() => {
          clear();
          setText(t("Unlocking mounts costs skill points.", "坐骑需要消耗技能点解锁"));
          setVersion("1.1.0");
        }}>{t("Try the mount example", "填入坐骑示例")}</button>}
      </div>
      <textarea id="guide-claim" rows={3} maxLength={800} required value={text}
        placeholder={t("Paste one claim, up to 800 characters.", "粘贴一句攻略建议，最多 800 字。")}
        onChange={(event) => { clear(); setText(event.target.value); }} />
      <div className="guide-actions">
        <label htmlFor="guide-version">{t("Guide version (optional)", "攻略版本（可选）")}</label>
        <input id="guide-version" className="text-input" value={version} maxLength={24} placeholder={appId ? "" : "1.1.0"} autoComplete="off"
          onChange={(event) => { clear(); setVersion(event.target.value); }} />
        <button className="primary-button" type="submit" disabled={!text.trim() || pending}>
          <Search size={16} aria-hidden="true" />{pending ? t("Checking…", "正在核查…") : t("Check claim", "核查原句")}</button>
      </div>
    </form>
    {error && <ErrorNotice message={error} onRetry={submit} />}
    {data && <div role="status"><Verdict verdict={data} kind="guide" expanded /></div>}
  </details>;
}

type Mod = SourceStatus["mods"][number];

export function ModComparison({ mods, search }: { mods: Mod[]; search: SourceSearch }) {
  const { t } = useI18n();
  const [first, setFirst] = useState(search.mod ?? "");
  const [second, setSecond] = useState(search.other ?? "");
  const ready = first !== second && mods.some((mod) => mod.key === first) && mods.some((mod) => mod.key === second);
  return <form className="source-compare" onSubmit={(event) => {
    event.preventDefault();
    if (ready) window.location.hash = sourceAddress({ kind: "mod", query: "", mod: first, other: second });
  }}>
    <ModPicker label={t("First mod", "第一个 Mod")} mods={mods} value={first} exclude={second} onChange={setFirst} />
    <ModPicker label={t("Second mod", "第二个 Mod")} mods={mods} value={second} exclude={first} onChange={setSecond} />
    <button className="primary-button" type="submit" disabled={!ready}><GitCompare size={16} aria-hidden="true" />{t("Compare mods", "对比 Mod")}</button>
  </form>;
}

function ModPicker({ label, mods, value, exclude, onChange }: {
  label: string; mods: Mod[]; value: string; exclude: string; onChange: (key: string) => void;
}) {
  const { t } = useI18n();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [index, setIndex] = useState(0);
  const [filter, setFilter] = useState("");
  const selected = mods.find((mod) => mod.key === value);
  const term = filter.trim().toLowerCase();
  const choices = mods.filter((mod) => mod.key !== exclude &&
    [mod.title, ...mod.aliases].some((word) => word.toLowerCase().includes(term)));
  function choose(mod: Mod) {
    onChange(mod.key);
    setFilter("");
    setOpen(false);
  }
  return <div className="mod-picker">
    <label htmlFor={id}>{label}</label>
    <input type="search" id={id} className="text-input" role="combobox" aria-expanded={open} aria-autocomplete="list"
      aria-controls={id + "-choices"} aria-activedescendant={open && choices[index] ? id + "-" + index : undefined}
      autoComplete="off" placeholder={t("Type a name or alias", "输入名称、别名或关键词")}
      value={open ? filter : selected?.title ?? filter}
      onFocus={() => { setOpen(true); setIndex(0); }} onClick={() => setOpen(true)} onBlur={() => setOpen(false)}
      onChange={(event) => { onChange(""); setOpen(true); setFilter(event.target.value); setIndex(0); }}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
        if (event.key === "Escape") setOpen(false);
        else if (event.key === "Enter" && open) {
          event.preventDefault();
          if (choices[index]) choose(choices[index]);
        } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          const next = open ? Math.max(0, Math.min(choices.length - 1, index + (event.key === "ArrowDown" ? 1 : -1))) : 0;
          setOpen(true);
          setIndex(next);
          document.getElementById(id + "-" + next)?.scrollIntoView?.({ block: "nearest" });
        }
      }} />
    {open && <ul id={id + "-choices"} role="listbox" aria-label={label}>
      {choices.map((mod, i) => <li key={mod.key} id={id + "-" + i} role="option" aria-selected={index === i}
        onMouseDown={(event) => event.preventDefault()} onClick={() => choose(mod)}>{mod.title}</li>)}
      {!choices.length && <li role="presentation">{t("No matching mods.", "没有匹配的 Mod。")}</li>}
    </ul>}
  </div>;
}
