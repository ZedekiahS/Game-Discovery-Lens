import { ArrowUpRight, History } from "lucide-react";
import type { ReactNode } from "react";
import { catalogTitleForApp } from "../data/gameArtwork";
import { useI18n } from "../i18n";
import { knowledgeGame, patchNotesAddress } from "../services/patchNotes";
import type { Game, VibeGame } from "../types";
import { GameArtwork } from "./GameArtwork";

export interface ResultProps {
  catalog: Game[];
  renderSaveMenu: (game: Game) => ReactNode;
  onOpenGame: (id: number) => void;
}

/** A game found through its reviews, with the reasons as children. Games outside the catalog link to Steam. */
export function VibeCard({ result, details, children, catalog, renderSaveMenu, onOpenGame }: ResultProps & {
  result: VibeGame; details: ReactNode; children: ReactNode;
}) {
  const { language, t } = useI18n();
  const title = catalogTitleForApp(result.appId);
  const game = title && catalog.find((entry) => entry.name.toLowerCase() === title.toLowerCase());
  return <li className="vibe-card">
    <GameArtwork name={game ? game.name : result.name} className="vibe-artwork" />
    <div className="vibe-card-copy">
      <div className="vibe-card-title">
        <h3>{result.name}</h3>
        {language === "zh" && result.nameZh && <span>{result.nameZh}</span>}
        {details}
      </div>
      {children}
    </div>
    <div className="vibe-actions">
      {knowledgeGame(result.appId) && <a className="ghost-button" href={patchNotesAddress("", result.appId)}>
        <History size={14} aria-hidden="true" />{t("Patch notes", "版本情报")}</a>}
      {game ? <>{renderSaveMenu(game)}
        <button type="button" className="ghost-button" onClick={() => onOpenGame(game.id)} aria-label={t(`Details: ${game.name}`, `看详情：${game.name}`)}>{t("Details", "看详情")}</button></>
        : <><a className="ghost-button" href={`https://store.steampowered.com/app/${result.appId}/`} target="_blank" rel="noreferrer"
          aria-label={t(`View on Steam: ${result.name} (new tab)`, `去 Steam 看：${result.name}（新标签页）`)}>{t("View on Steam", "去 Steam 看")}<ArrowUpRight size={14} aria-hidden="true" /></a>
          <small>{t("Not in our catalog", "不在本站目录")}</small></>}
    </div>
  </li>;
}
