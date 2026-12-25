import type { VibeDirection, VibeGame } from "../types";
import type { Language } from "../i18n";

export const vibeDirections: VibeDirection[] = [
  { axis: "dark", sign: 1 }, { axis: "dark", sign: -1 }, { axis: "hard", sign: 1 }, { axis: "hard", sign: -1 },
];

/** Offered on the home page and as the first search example. */
export const featuredVibe = { en: "Like Terraria, but darker", zh: "像泰拉瑞亚，但更阴暗" };

export function comparative({ axis, sign }: VibeDirection, language: Language): string {
  const [more, less] = axis === "dark" ? [["darker", "阴暗"], ["cozier", "温馨"]] : [["harder", "难"], ["easier", "简单"]];
  const [english, chinese] = sign > 0 ? more : less;
  return language === "zh" ? `更${chinese}` : english;
}

/** The sentence a player would type, so that buttons and links go through the same search as the box. */
export function vibeSentence(game: Pick<VibeGame, "name" | "nameZh">, direction: VibeDirection | null, language: Language): string {
  if (language === "zh") return `像${game.nameZh ?? game.name}${direction ? `，但${comparative(direction, language)}` : ""}`;
  return `Like ${game.name}${direction ? `, but ${comparative(direction, language)}` : ""}`;
}

/** With `inReviews`, the sentence is searched as it is, even when it compares with a known game. */
export function vibeLink(sentence: string, inReviews = false): string {
  return `#player/vibe?q=${encodeURIComponent(sentence)}${inReviews ? "&in=reviews" : ""}`;
}

// 像 also ends words such as 图像 and starts 像素; "I would like a …" asks for something else.
const chinese = /(?<![图好偶头影录雕想肖画成])像(?!素|样)\s*\S|类似(?!的?\s*$)|(?:和|跟|同|与)\s*\S.*?(?:差不多|相似|一样|类似)|\S\s*类似\s*$/;
const english = /(?:^|\s)(?:similar to|(?<!\b(?:would|'d|i|we|you|they|to)\s)like(?!\s+(?:to|a|an|some|this|that|these|those|it)\b))\s+\S|^like\b.*\bbut\b/i;

/** Only a sentence that clearly compares with a game; everything else stays with the catalog search. */
export function isVibeSentence(text: string): boolean {
  const sentence = text.trim().replace(/’/g, "'");
  return chinese.test(sentence) || english.test(sentence);
}
