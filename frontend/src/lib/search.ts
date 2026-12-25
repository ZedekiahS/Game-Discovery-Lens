import type { Game, GameSignal, SearchIntent } from "../types";
import vocabulary from "../../../catalog/search-vocabulary.json";
import { availableTagChoices, conflictsWithExclusions, matchesTag } from './tagSemantics';

const defaultIntent: SearchIntent = {
  titleQuery: null,
  maxPrice: null,
  minRating: 0,
  hasReviews: false,
  tags: [],
  mode: "player",
  sortBy: null,
  sortDirection: "asc",
  limit: null,
  offset: 0,
};

const pricePatterns = [
  /(?<![a-z0-9])(?:under|below|less than|cheaper than|no more than|at most|up to|within)\s+\$?(\d+(?:\.\d+)?)(?!\.?\d)/,
  /(?<![\d.])(\d+(?:\.\d+)?)\s*(?:美元|美金|刀)\s*(?:以下|以内|之内|内)/,
  /\$\s*(\d+(?:\.\d+)?)\s*(?:以下|以内|之内|内)/,
  /(?:低于|不超过|不到|少于|最多)\s*\$?(\d+(?:\.\d+)?)(?!\.?\d)\s*(?:美元|美金|刀)?/,
];

// The catalog has US dollar prices only; never reinterpret a yuan amount as dollars.
const otherCurrencyPattern = /\d\s*(?:元|块)|[¥￥]\s*\d|人民币|(?<![a-z0-9])(?:rmb|cny)(?![a-z0-9])/;

const freePricePattern = /(?<![a-z0-9])free(?:-to-play|\s+to\s+play)?(?![a-z0-9])|免费/;

const highRatingZh = /(?<!最)高评?分|评分高/;
// Same semantics as "highest rated" and "most reviews" in the English rules.
const rankingZh: [RegExp, NonNullable<SearchIntent["sortBy"]>, SearchIntent["sortDirection"]][] = [
  [/(?:评分|评价|口碑)最[高好]|最高评?分|最受好评|最好玩|最好的/, "rating", "desc"],
  [/(?:评价|评论|好评)最多/, "review_count", "desc"],
  [/最新/, "release_year", "desc"],
  [/最[老早]/, "release_year", "asc"],
  [/(?:收入|营收)最高/, "revenue", "desc"],
  [/拥有量最高|拥有最多/, "ownership", "desc"],
];

// Shared with backend/app/services/search_intent.py so both parsers recognize the same words.
const titleAliases: Readonly<Record<string, readonly string[]>> = vocabulary.titleAliases;
const tagAliases: Readonly<Record<string, readonly string[]>> = vocabulary.tagAliases;
const conversationZh = new RegExp([...vocabulary.conversation.zh].sort((a, b) => b.length - a.length).join("|"), "g");
const conversationEn = new Set(vocabulary.conversation.en);
const separators = "\\s,，。、？！?!；;";

export function parseSearchIntent(query: string, availableTags: string[], availableTitles: string[] = []): SearchIntent {
  availableTags = availableTagChoices(availableTags);
  const protectedTitle = extractTitle(query, availableTitles);
  const title = protectedTitle.title;
  const { excluded, remaining } = extractExcludedTags(protectedTitle.remaining, availableTags);
  const originalText = remaining.toLowerCase();
  const positive = extractPositiveTags(originalText, availableTags);
  const text = positive.remaining;
  if (otherCurrencyPattern.test(text)) throw new Error("Prices are in US dollars. Enter a US dollar budget, such as under $20.");
  const intent: SearchIntent = { ...defaultIntent, tags: [] };

  const explicitPrice = pricePatterns.map((pattern) => text.match(pattern)).find(Boolean);
  if (freePricePattern.test(text)) {
    intent.maxPrice = 0;
  } else if (explicitPrice) {
    intent.maxPrice = Number(explicitPrice[1]);
  } else if (isBudgetPriceQuery(text)) {
    intent.maxPrice = 35;
  }

  if (hasAny(text, ["highly rated", "top rated"]) || highRatingZh.test(text)) {
    intent.minRating = 4.4;
    intent.hasReviews = true;
  } else if (hasAny(text, ["good reviews", "review", "reviews", "rated", "有评价", "好评"])
    || ["rating", "review_count"].includes(chineseRanking(text)?.[1] ?? "")) {
    intent.hasReviews = true;
  }

  if (hasAny(text, ["developer", "catalog", "revenue", "开发者"])) {
    intent.mode = "developer";
  }

  applyRankingIntent(text, intent);

  intent.tags = prioritizeTags([...positive.tags].sort(), originalText);
  if (excluded.length) {
    if (intent.tags.some(tag => conflictsWithExclusions(tag, excluded))) throw new Error("A type cannot be both required and excluded. Revise the query.");
    intent.excludedTags = excluded;
  }
  const remainder = removeConversation(remainingTitle(text, intent), title !== null || hasConditions(intent), /game|游戏/.test(originalText));
  intent.titleQuery = normalizeTitle([title, remainder].filter(Boolean).join(" "));
  return intent;
}

export function filterGames(games: Game[], intent: SearchIntent): Game[] {
  const filteredGames = games.filter((game) => {
    const titleMatch = !intent.titleQuery || game.name.toLowerCase().includes(intent.titleQuery.toLowerCase());
    const priceMatch = intent.maxPrice === null || game.price <= intent.maxPrice;
    const ratingMatch = game.rating >= intent.minRating;
    const reviewMatch = !intent.hasReviews || game.reviewCount > 0;
    const tagMatch = intent.tags.every((tag) => matchesTag(game.tags, tag));
    const excludedMatch = !(intent.excludedTags ?? []).some(tag => matchesTag(game.tags, tag));
    return titleMatch && priceMatch && ratingMatch && reviewMatch && tagMatch && excludedMatch;
  });

  return rankGames(filteredGames, intent);
}

function normalizeTitle(value: string | null): string | null {
  return value?.trim().replace(/\s+/g, " ").toLowerCase() || null;
}

function escapePattern(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function tagPattern(value: string, global = false): RegExp {
  // ASCII boundaries also recognize mixed queries such as 第二贵的FPSgame.
  return new RegExp(`(?<![a-z0-9])${escapePattern(value)}(?=$|[^a-z0-9]|games?\\b)`, global ? "gi" : "i");
}

function extractExcludedTags(text: string, availableTags: string[]) {
  const phrases = new Map(availableTags.map(tag => [tag.toLowerCase(), tag]));
  for (const tag of availableTags) for (const alias of tagAliases[tag] ?? []) phrases.set(alias, tag);
  for (const [alias, tag] of [["story", "Story Rich"], ["horror", "Survival Horror"]]) if (availableTags.includes(tag)) phrases.set(alias, tag);
  if (availableTags.includes("Horror") && !phrases.has("恐怖")) phrases.set("恐怖", "Horror");
  const choices = [...phrases.keys()].sort((a, b) => b.length - a.length || a.localeCompare(b)).map(escapePattern).join("|") || "(?!)";
  const term = new RegExp(`^(?:${choices})(?![a-z0-9])`, "i");
  const negation = /(?<![a-z0-9])(?:but\s+)?(?:without|excluding|exclude|not|no(?!\s+more\s+than))(?![a-z0-9])\s*|(?:但是|但)?(?:不想玩|不想要|不要|不含|排除|非)\s*/;
  // Bare 不/没有 also occur in ordinary wording (不错, 有没有), so they need a type right after them.
  const negationOrType = new RegExp(`${negation.source}|(?:不|(?<!有)没有)(?=(?:${choices})(?![a-z0-9]))`, "i");
  const excluded = new Set<string>();
  let match: RegExpExecArray | null;
  while ((match = negationOrType.exec(text))) {
    let end = match.index + match[0].length;
    let found = term.exec(text.slice(end));
    if (!found) throw new Error("Only game-type exclusions are supported. Try 'without multiplayer' or edit Filters.");
    while (found) {
      excluded.add(phrases.get(found[0].toLowerCase())!);
      if (["horror", "恐怖"].includes(found[0].toLowerCase())) for (const tag of ['Horror', 'Survival Horror']) if (availableTags.includes(tag)) excluded.add(tag);
      end += found[0].length;
      const separator = /^\s*(?:and\b|or\b|、|和|或)\s*/i.exec(text.slice(end));
      found = separator ? term.exec(text.slice(end + separator[0].length)) : null;
      if (found) end += separator![0].length;
    }
    text = text.slice(0, match.index) + " " + text.slice(end);
  }
  return { excluded: [...excluded].sort(), remaining: text };
}

function extractTitle(query: string, availableTitles: string[]) {
  const quoted = /"([^"\n]+)"|“([^”\n]+)”|(?<![a-z0-9])'([^'\n]+)'(?![a-z0-9])/i.exec(query);
  if (quoted) {
    return { title: canonicalTitle(quoted[1] ?? quoted[2] ?? quoted[3], availableTitles), remaining: query.replace(quoted[0], " ") };
  }

  const phrases = availableTitles.filter((title) => title.trim()).map((title) => [title, title]);
  for (const title of availableTitles) for (const alias of titleAliases[title] ?? []) phrases.push([alias, title]);
  for (const [phrase, title] of phrases.sort((first, second) => second[0].length - first[0].length || first[0].toLowerCase().localeCompare(second[0].toLowerCase()))) {
    const pattern = titlePattern(phrase);
    const match = pattern.exec(query);
    if (match) {
      // A title named "Expensive FPS" must not consume "most expensive FPS" ranking.
      if (/\b(?:most|least|highest|lowest)\s+$/i.test(query.slice(0, match.index))) continue;
      return { title, remaining: query.replace(pattern, " ") };
    }
  }
  // "age of empires" abbreviates one known title; do not strip its connecting words.
  const partial = normalizeTitle(query);
  if (partial?.includes(" ") && availableTitles.some((title) => titlePattern(partial).test(title))) return { title: partial, remaining: " " };
  return { title: null, remaining: query };
}

function titlePattern(phrase: string): RegExp {
  // Chinese names may touch Latin words, but 哈迪斯3 is not 哈迪斯. Sequel numbers may follow a space.
  const numbered = /^(.*[^\x00-\x7f])([a-z0-9]+)$/.exec(phrase);
  const source = numbered ? `${escapePattern(numbered[1])}\\s*${escapePattern(numbered[2])}` : escapePattern(phrase);
  const before = /^[\x00-\x7f]/.test(phrase) ? "(?<![a-z0-9])" : "";
  const after = /[\x00-\x7f]$/.test(phrase) ? "(?![a-z0-9])" : "(?!\\d)";
  return new RegExp(`${before}${source}${after}`, "i");
}

/** Map a complete Chinese or alternate name to its catalog title; keep other text literal. */
function canonicalTitle(value: string, availableTitles: string[]): string {
  const title = normalizeTitle(value) ?? "";
  return availableTitles.find((name) => (titleAliases[name] ?? []).some((alias) => titlePattern(alias).exec(title)?.[0] === title)) ?? value;
}

function remainingTitle(text: string, intent: SearchIntent): string {
  let remaining = text.replace(new RegExp(freePricePattern.source, "g"), " ");
  for (const pattern of pricePatterns) remaining = remaining.replace(new RegExp(pattern.source, "g"), " ");
  remaining = remaining.replace(/(?<![a-z0-9])(?:most expensive|highest price|priciest|cheapest|lowest price|least expensive|highest rated|top rated|best rated|highly rated|most reviewed|review volume|most reviews|most recent|highest revenue|most revenue|top revenue|most owned|highest ownership|good reviews|cheap|deal|best|newest|latest|oldest|reviews?|rated)(?![a-z0-9])/g, " ");
  remaining = remaining.replace(/\btop\s+\d{1,2}\b|\b(?:show|find|give me|list)\s+(?:the\s+)?\d{1,2}\b/g, " ");
  remaining = remaining.replace(/\b(?:first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\b|第[一二三四五]\s*贵|最便宜|最贵|便宜|第[一二三四五]/g, " ");
  if (intent.mode === "developer") remaining = remaining.replace(/\b(?:developer|catalog|revenue|market|analysis)\b|开发者|分析/g, " ");
  if (intent.hasReviews) remaining = remaining.replace(new RegExp(`${highRatingZh.source}|有评价`, "g"), " ");
  for (const [pattern] of rankingZh) remaining = remaining.replace(new RegExp(pattern.source, "g"), " ");
  if (intent.hasReviews) remaining = remaining.replace(/好评/g, " ");

  remaining = remaining.replace(/\b(?:show|find|give\s+me|list|all|the|a|an|me|games?|please|with|and|for|of|dollars?|usd|premium)\b/g, " ");
  return trimPunctuation(remaining);
}

function trimPunctuation(text: string): string {
  return text.replace(/^[\s,;:!?.，；：！？。、]+|[\s,;:!?.，；：！？。、]+$/g, "");
}

/** Whether anything besides the title narrows or orders the results. */
export function hasConditions(intent: SearchIntent): boolean {
  return intent.tags.length > 0 || !!intent.excludedTags?.length || intent.sortBy !== null
    || intent.maxPrice !== null || intent.hasReviews || intent.mode === "developer";
}

/**
 * Drop polite or connecting words around recognized titles/conditions, but keep every unknown word.
 * A segment is dropped only when it consists entirely of listed words, so 未知的星球 stays a
 * literal title. If nothing was recognized, only a wholly conversational request for games is dropped.
 */
function removeConversation(text: string, recognized: boolean, mentionsGames: boolean): string {
  const isUnknown = (segment: string) => segment.replace(conversationZh, "") !== "";
  const segments = text.split(new RegExp(`[${separators}]+`)).filter(Boolean);
  const unknown = segments.filter(isUnknown);
  if (unknown.every((segment) => conversationEn.has(segment.toLowerCase()))) return recognized || mentionsGames ? "" : text;
  if (!recognized || unknown.length === segments.length) return text;
  return trimPunctuation(text.replace(new RegExp(`[^${separators}]+`, "g"), (segment) => isUnknown(segment) ? segment : " "));
}

export function getSignal(game: Game): GameSignal {
  if (game.rating >= 4.6 && game.reviewCount >= 150) return "Strong";
  if (game.rating >= 4.1) return "Watch";
  return "Risk";
}

function prioritizeTags(tags: string[], text: string): string[] {
  const priority: string[] = [];
  const push = (tag: string) => {
    if (tags.includes(tag) && !priority.includes(tag)) priority.push(tag);
  };

  if (text.includes("multiplayer")) push("Multiplayer");
  if (text.includes("survival")) push("Survival");
  if (text.includes("story")) push("Story Rich");
  if (text.includes("exploration")) push("Exploration");
  if (text.includes("puzzle")) push("Puzzle");

  for (const tag of tags) push(tag);
  return priority.slice(0, 3);
}

function applyRankingIntent(text: string, intent: SearchIntent) {
  if (hasAny(text, ["most expensive", "highest price", "priciest"]) || text.includes("最贵") || /第[一二三四五]\s*贵/.test(text)) {
    intent.sortBy = "price";
    intent.sortDirection = "desc";
    if (shouldLimitSuperlative(text)) intent.limit = 1;
  } else if (hasAny(text, ["cheapest", "lowest price", "least expensive"]) || text.includes("最便宜")) {
    intent.sortBy = "price";
    intent.sortDirection = "asc";
    if (shouldLimitSuperlative(text)) intent.limit = 1;
  } else if (hasAny(text, ["cheap", "deal"]) || text.includes("便宜")) {
    intent.sortBy = "price";
    intent.sortDirection = "asc";
  } else if (chineseRanking(text)) {
    [, intent.sortBy, intent.sortDirection] = chineseRanking(text)!;
  } else if (hasAny(text, ["highest rated", "top rated", "best rated", "highly rated"]) || /\bbest\b/.test(text) || highRatingZh.test(text)) {
    intent.sortBy = "rating";
    intent.sortDirection = "desc";
  } else if (hasAny(text, ["most reviewed", "review volume", "most reviews"])) {
    intent.sortBy = "review_count";
    intent.sortDirection = "desc";
  } else if (hasAny(text, ["newest", "latest", "most recent"])) {
    intent.sortBy = "release_year";
    intent.sortDirection = "desc";
  } else if (hasAny(text, ["oldest"])) {
    intent.sortBy = "release_year";
    intent.sortDirection = "asc";
  } else if (hasAny(text, ["highest revenue", "most revenue", "top revenue"])) {
    intent.sortBy = "revenue";
    intent.sortDirection = "desc";
  } else if (hasAny(text, ["most owned", "highest ownership"])) {
    intent.sortBy = "ownership";
    intent.sortDirection = "desc";
  }

  const requestedLimit = parseRequestedLimit(text);
  if (requestedLimit !== null) {
    intent.limit = requestedLimit;
    if (intent.sortBy === null) {
      intent.sortBy = "rating";
      intent.sortDirection = "desc";
    }
  }

  const ordinalRank = parseOrdinalRank(text);
  if (ordinalRank !== null) {
    intent.offset = ordinalRank - 1;
    intent.limit = 1;
  }
}

function chineseRanking(text: string) {
  return rankingZh.find(([pattern]) => pattern.test(text));
}

function isBudgetPriceQuery(text: string) {
  if (hasAny(text, ["cheapest", "lowest price", "least expensive"]) || text.includes("最便宜")) return false;
  return hasAny(text, ["cheap", "deal"]) || text.includes("便宜");
}

function shouldLimitSuperlative(text: string) {
  if (parseRequestedLimit(text) !== null) return false;
  if (/\b(?:all|list)\b/.test(text)) return false;
  if (/\bgames\b/.test(text) && !/\bgame\b/.test(text)) return false;
  return true;
}

function rankGames(games: Game[], intent: SearchIntent): Game[] {
  const sortedGames = [...games].sort((first, second) => {
    const comparison = compareGames(first, second, intent);
    return comparison === 0 ? compareSearchTitles(first.name, second.name) : comparison;
  });
  const offset = Math.max(0, intent.offset);
  const end = intent.limit === null ? undefined : offset + Math.max(1, intent.limit);
  return sortedGames.slice(offset, end);
}

function compareGames(first: Game, second: Game, intent: SearchIntent) {
  const sortBy = intent.sortBy ?? "name";
  const firstValue = getSortValue(first, sortBy);
  const secondValue = getSortValue(second, sortBy);
  const direction = intent.sortDirection === "desc" ? -1 : 1;

  if (typeof firstValue === "string" && typeof secondValue === "string") {
    return compareSearchTitles(firstValue, secondValue) * direction;
  }
  return (Number(firstValue) - Number(secondValue)) * direction;
}

function compareSearchTitles(first: string, second: string): number {
  // Unicode code-point order matches PostgreSQL C collation on UTF-8, including
  // punctuation, case, accents and supplementary characters (not UTF-16 unit order).
  const a = Array.from(first), b = Array.from(second);
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const difference = a[i].codePointAt(0)! - b[i].codePointAt(0)!;
    if (difference) return difference;
  }
  return a.length - b.length;
}

function getSortValue(game: Game, sortBy: NonNullable<SearchIntent["sortBy"]>) {
  if (sortBy === "review_count") return game.reviewCount;
  if (sortBy === "release_year") return game.releaseYear;
  return game[sortBy];
}

function parseRequestedLimit(text: string) {
  const patterns = [/\btop\s+(\d{1,2})\b/, /\b(?:show|find|give me|list)\s+(?:the\s+)?(\d{1,2})\b/];
  for (const pattern of patterns) {
    const match = text.match(pattern);
    if (match) return Math.max(1, Math.min(Number(match[1]), 50));
  }
  return null;
}

function parseOrdinalRank(text: string) {
  const chineseOrdinals: Record<string, number> = {
    "第一": 1,
    "第二": 2,
    "第三": 3,
    "第四": 4,
    "第五": 5,
  };
  for (const [token, rank] of Object.entries(chineseOrdinals)) {
    if (text.includes(token)) return rank;
  }

  const ordinalWords: Record<string, number> = {
    first: 1,
    "1st": 1,
    second: 2,
    "2nd": 2,
    third: 3,
    "3rd": 3,
    fourth: 4,
    "4th": 4,
    fifth: 5,
    "5th": 5,
  };
  for (const [token, rank] of Object.entries(ordinalWords)) {
    if (new RegExp(`\\b${token}\\b`).test(text)) return rank;
  }
  return null;
}

function hasAny(text: string, phrases: string[]) {
  return phrases.some((phrase) => new RegExp(`(?<![a-z0-9])${escapePattern(phrase)}(?![a-z0-9])`).test(text));
}

function extractPositiveTags(text: string, availableTags: string[]) {
  // Longest complete phrases take precedence over their nested tags and ordinal words.
  const phrases = new Map(availableTags.map(tag => [tag.toLowerCase(), tag]));
  for (const tag of availableTags) for (const alias of tagAliases[tag] ?? []) phrases.set(alias, tag);
  for (const [alias, tag] of [['story', 'Story Rich'], ['horror', 'Horror']]) if (availableTags.includes(tag)) phrases.set(alias, tag);
  const tags = new Set<string>();
  for (const phrase of [...phrases.keys()].sort((a, b) => b.length - a.length || a.localeCompare(b))) {
    const pattern = /[a-z0-9]/i.test(phrase) ? tagPattern(phrase, true) : new RegExp(escapePattern(phrase), 'g');
    if (pattern.test(text)) {
      tags.add(phrases.get(phrase)!);
      text = text.replace(pattern, ' ');
    }
  }
  return { tags, remaining: text };
}
