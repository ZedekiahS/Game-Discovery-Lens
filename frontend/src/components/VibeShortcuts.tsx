import references from "../../../catalog/vibe-references.json";
import { useI18n } from "../i18n";
import { comparative, vibeDirections, vibeLink, vibeSentence } from "../lib/vibeSentence";

const referenceByTitle = new Map(Object.entries(references).map(([title, game]) => [title.toLowerCase(), game]));

/** "Like this, but darker" for the game on screen. Games without review data get no row. */
export function VibeShortcuts({ name }: { name: string }) {
  const { language, t } = useI18n();
  const game = referenceByTitle.get(name.toLowerCase());
  if (!game) return null;
  return <div className="vibe-shortcuts" role="group" aria-label={t(`Find games like ${name}`, `找和 ${name} 相近的游戏`)}>
    <span>{t("Like this, but", "像它，但更")}</span>
    {vibeDirections.map((direction) => <a key={comparative(direction, "en")} href={vibeLink(vibeSentence(game, direction, language))}>
      {comparative(direction, language).replace(/^更/, "")}</a>)}
  </div>;
}
