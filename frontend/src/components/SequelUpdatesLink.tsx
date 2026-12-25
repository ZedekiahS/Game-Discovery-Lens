import { ArrowUpRight, History } from "lucide-react";
import { useI18n } from "../i18n";
import { usePatchNotesStatus } from "../hooks/usePatchNotes";
import { latestVersion, patchNotesAddress } from "../services/patchNotes";
import "./patch-notes.css";

/** From the first game to the changes of its sequel, which is not in the catalog itself. */
export function SequelUpdatesLink() {
  const { t } = useI18n();
  const { status } = usePatchNotesStatus();
  const latest = status && latestVersion(status);
  return <a className="patch-link" href={patchNotesAddress("")}>
    <History size={16} aria-hidden="true" />
    <span>
      <strong>{t("Updates for the sequel, Slay the Spire 2", "续作《杀戮尖塔 2》的版本改动")}</strong>
      {latest && <small>{t(`Latest ${latest.version}, ${latest.date}`, `最新 ${latest.version}，${latest.date}`)}</small>}
    </span>
    <ArrowUpRight size={16} aria-hidden="true" />
  </a>;
}
