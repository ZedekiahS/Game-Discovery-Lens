import type { VibeDirection, VibeGame, VibeResult, VibeSearchResponse } from "../types";
import vocabulary from "../../../catalog/vibe-vocabulary.json";

// Same rules as backend/app/services/vibe_search.py, for the browser-only mode.
// tests/fixtures/vibe-search.json holds both to the same answers.
const resultLimit = 5;
const sharedLimit = 4;
const suggestionLimit = 3;
const closeTitle = 0.5;
const directionWeight = 0.25;
const mentionWeight = 0.5;
const conceptWeight = 0.35;
const closeEnough = 0.3;
const directionCap = 1;
const significant = 1.64;
const shareOffset = 0.03;

type Axis = VibeDirection["axis"];
type Pole = `${Axis}${"+" | "-"}`;

export interface VibeIndexData {
  source: VibeSearchResponse["source"];
  axes: Record<string, string>;
  concepts: Record<string, { en: string; zh: string }>;
  games: {
    appId: number; name: string; nameZh?: string; titles: string[]; anchored?: string[]; reviews: number;
    profile: string; counts: Record<string, number[]>; concepts: string[]; mentions: Record<string, number>;
    quotes: Partial<Record<Pole | "gameplay", string>>; compared: Record<string, Partial<Record<Pole | "any", string>>>;
  }[];
}

type IndexedGame = VibeIndexData["games"][number] & { vector: Int8Array; norm: number; along: Record<string, number>; conceptWeight: number };

const separators = /[\s,，.。、!！?？;；:："“”'‘’()（）《》\-—~…]+/g;
const cjk = /[\u3400-\u9fff]/;
const byLength = (a: string, b: string) => b.length - a.length || (a < b ? -1 : a > b ? 1 : 0);
const directionWords = Object.entries(vocabulary.directions).flatMap(([axis, sides]) => [
  ...sides.more.map((word) => ({ word, axis: axis as Axis, sign: 1 as const })),
  ...sides.less.map((word) => ({ word, axis: axis as Axis, sign: -1 as const })),
]).sort((a, b) => byLength(a.word, b.word));
const negations = [...vocabulary.negations.zh, ...vocabulary.negations.en];
const anchorEn = new RegExp(`(?:^|\\s)(?:${vocabulary.anchors.en.join("|")})(?: the| a| an)?$`);
const fillerZh = [...vocabulary.conversation.zh, ...vocabulary.anchors.zh].sort((a, b) => b.length - a.length);
const fillerEn = new Set([...vocabulary.conversation.en, ...vocabulary.anchors.en.join(" ").split(" ")]);

export function createVibeSearch(data: VibeIndexData): (query: string) => VibeSearchResponse {
  const lines = Object.entries(data.axes).map(([axis, line]) => [axis, decodeVector(line)] as const);
  const carriers = new Map<string, number>();
  for (const key of data.games.flatMap((record) => record.concepts)) carriers.set(key, (carriers.get(key) ?? 0) + 1);
  // Two games that both have fishing are more alike than two that both have a story.
  const rarity = (key: string) => Math.log(data.games.length / carriers.get(key)!);
  const totalRarity = (keys: string[]) => keys.reduce((total, key) => total + rarity(key), 0);
  const games = new Map(data.games.map((record): [number, IndexedGame] => {
    const vector = decodeVector(record.profile);
    const along = Object.fromEntries(lines.map(([axis, line]) => [axis, dot(vector, line) / Math.sqrt(dot(line, line))]));
    return [record.appId, { ...record, vector, norm: dot(vector, vector), along, conceptWeight: totalRarity(record.concepts) }];
  }));
  const titles = data.games.flatMap((game) => game.titles.map((title) => ({
    title, appId: game.appId, needsAnchor: game.anchored?.includes(title) ?? false,
  }))).sort((a, b) => byLength(a.title, b.title));

  // The longest known title, preferring one that directly follows "like" or 像.
  function findTitle(query: string) {
    let best: { start: number; end: number; appId: number } | null = null;
    for (const { title, appId, needsAnchor } of titles) {
      for (let start = query.indexOf(title); start >= 0; start = query.indexOf(title, start + 1)) {
        const end = start + title.length;
        if (!standsAlone(query, start, end)) continue;
        const anchored = afterAnchor(query.slice(0, start));
        if (needsAnchor && !anchored) continue;
        if (anchored) return { start, end, appId };
        best ??= { start, end, appId };
      }
    }
    return best;
  }

  function parse(text: string) {
    const query = normalize(text);
    const found = findTitle(query) ?? { start: 0, end: 0, appId: null };
    let rest = `${query.slice(0, found.start)} ${query.slice(found.end)}`;
    for (const word of vocabulary.literal) rest = rest.split(word).join(" ");
    const { direction, remaining } = findDirection(rest);
    return { reference: found.appId === null ? null : games.get(found.appId)!, direction, unrecognized: leftover(remaining) };
  }

  // Games whose title is spelled almost like the name that was not found.
  function suggest(name: string): IndexedGame[] {
    const asked = spelling(name);
    const scores = new Map<number, number>();
    for (const { title, appId } of titles) {
      const parts = spelling(title);
      const common = [...asked].filter((part) => parts.has(part)).length;
      const score = asked.size && parts.size ? 2 * common / (asked.size + parts.size) : 0;
      if (score >= closeTitle) scores.set(appId, Math.max(score, scores.get(appId) ?? 0));
    }
    return [...scores].sort((a, b) => b[1] - a[1] || a[0] - b[0]).slice(0, suggestionLimit).map(([appId]) => games.get(appId)!);
  }

  // Cosine of the gameplay profiles, without the part that lies along the asked direction.
  function similarity(first: IndexedGame, second: IndexedGame, axis?: Axis) {
    const a = axis ? first.along[axis] : 0;
    const b = axis ? second.along[axis] : 0;
    return (dot(first.vector, second.vector) - a * b) / Math.sqrt((first.norm - a * a) * (second.norm - b * b));
  }

  // How much two games have in common, from 0 to 1, by the rarity of the concepts they share.
  function overlap(first: IndexedGame, second: IndexedGame): number {
    const shared = totalRarity(first.concepts.filter((key) => second.concepts.includes(key)));
    return shared && shared / Math.sqrt(first.conceptWeight * second.conceptWeight);
  }

  function rank(reference: IndexedGame, direction: VibeDirection | null) {
    const ranked: { game: IndexedGame; score: number }[] = [];
    for (const game of games.values()) {
      if (game === reference) continue;
      let score = similarity(game, reference, direction?.axis) + conceptWeight * overlap(game, reference)
        + mentionWeight * Math.sqrt((game.mentions[reference.appId] ?? 0) / game.reviews);
      if (score < closeEnough) continue;
      if (direction) {
        const further = shift(game, reference, direction);
        if (further === null) continue;
        score += directionWeight * Math.min(further, directionCap);
      }
      ranked.push({ game, score });
    }
    return ranked.sort((a, b) => b.score - a.score || a.game.appId - b.game.appId);
  }

  function explain(game: IndexedGame, reference: IndexedGame, direction: VibeDirection | null): VibeResult {
    const pole: Pole | null = direction && `${direction.axis}${direction.sign > 0 ? "+" : "-"}`;
    const compared = game.compared[reference.appId] ?? {};
    const comparison = (pole && compared[pole]) || compared.any;
    const quotes: VibeResult["quotes"] = [];
    if (comparison) quotes.push(comparison);
    const directed = pole && game.quotes[pole];
    if (directed && directed !== comparison) quotes.push(directed);
    if (!quotes.length && game.quotes.gameplay) quotes.push(game.quotes.gameplay);

    let share: VibeResult["share"] = null;
    if (direction) {
      const [own, base] = [game, reference].map((entry) => entry.counts[direction.axis].map((count) => count / entry.reviews));
      // A cozier pick can qualify by being less dark, so report the side that moved most.
      const side = direction.sign > 0 || own[1] - base[1] < base[0] - own[0] ? 0 : 1;
      share = { side: side ? "less" : "more",
        game: percent(game.counts[direction.axis][side], game.reviews),
        reference: percent(reference.counts[direction.axis][side], reference.reviews) };
    }
    const shared = game.concepts.filter((key) => reference.concepts.includes(key)).slice(0, sharedLimit)
      .map((key) => ({ key, ...data.concepts[key] }));
    return { ...describe(game), shared, share, quotes };
  }

  return (text) => {
    const { reference, direction, unrecognized } = parse(text);
    return {
      reference: reference && describe(reference), direction, unrecognized,
      suggestions: !reference && unrecognized ? suggest(unrecognized).map(describe) : [],
      results: reference ? rank(reference, direction).slice(0, resultLimit).map(({ game }) => explain(game, reference, direction)) : [],
      source: data.source,
    };
  };
}

// How much further a game is in the asked direction, or null when it is not clearly further.
function shift(game: IndexedGame, reference: IndexedGame, { axis, sign }: VibeDirection): number | null {
  const [more, less] = [0, 1].map((side) => {
    const share = game.counts[axis][side] / game.reviews;
    const base = reference.counts[axis][side] / reference.reviews;
    const error = Math.sqrt(share * (1 - share) / game.reviews + base * (1 - base) / reference.reviews);
    return { gap: Math.log(share + shareOffset) - Math.log(base + shareOffset), score: error ? (share - base) / error : 0 };
  });
  // Darker needs more reviews that call the game dark: losing cozy ones is not enough.
  if (sign > 0) return more.score > significant ? more.gap : null;
  // Cozier is also met by losing darkness, so both sides count.
  const gap = (less.gap - more.gap) / 2;
  return gap > 0 && (less.score > significant || more.score < -significant) ? gap : null;
}

function findDirection(text: string): { direction: VibeDirection | null; remaining: string } {
  const matches: { start: number; word: string; axis: Axis; sign: 1 | -1 }[] = [];
  const put = (start: number, value: string) => { text = text.slice(0, start) + value + text.slice(start + value.length); };
  for (const { word, axis, sign } of directionWords) {
    for (let start = text.indexOf(word); start >= 0; start = text.indexOf(word, start + 1)) {
      if (!standsAlone(text, start, start + word.length)) continue;
      matches.push({ start, word, axis, sign });
      // Blank the match so that 难 does not match again inside 困难.
      put(start, "\0".repeat(word.length));
    }
  }
  if (!matches.length) return { direction: null, remaining: text };
  const first = matches.reduce((a, b) => b.start < a.start ? b : a);
  // Words of another direction are not dropped silently: they come back as unrecognized.
  for (const other of matches) if (other.axis !== first.axis) put(other.start, other.word);
  const before = text.slice(0, first.start).replace(/[ \0]+$/, "");
  const negation = negations.find((word) => before.endsWith(word) && standsAlone(before, before.length - word.length, before.length));
  if (!negation) return { direction: { axis: first.axis, sign: first.sign }, remaining: text };
  return { direction: { axis: first.axis, sign: first.sign === 1 ? -1 : 1 },
    remaining: before.slice(0, -negation.length) + text.slice(first.start) };
}

function leftover(text: string): string | null {
  const words = text.replace(/\0/g, " ").replace(separators, " ").split(" ").filter(Boolean).flatMap((part) => {
    if (!cjk.test(part)) return fillerEn.has(part) ? [] : [part];
    return fillerZh.reduce((value, word) => value.split(word).join(" "), part).split(" ").filter(Boolean);
  });
  return words.join(" ") || null;
}

// Letter pairs, plus single Chinese characters, because those names are only a few long.
function spelling(name: string): Set<string> {
  const letters = name.replace(separators, "");
  const pairs = Array.from({ length: Math.max(letters.length - 1, 0) }, (_, index) => letters.slice(index, index + 2));
  return new Set([...pairs, ...[...letters].filter((letter) => cjk.test(letter))]);
}

function afterAnchor(before: string): boolean {
  const text = before.replace(separators, " ").trimEnd();
  return vocabulary.anchors.zh.some((word) => text.endsWith(word)) || anchorEn.test(text);
}

function describe({ appId, name, nameZh, reviews }: IndexedGame): VibeGame {
  return { appId, name, nameZh: nameZh ?? null, reviews };
}

const percent = (count: number, total: number) => Math.floor(100 * count / total + 0.5);

function normalize(text: string): string {
  return text.replace(/[™®©]/g, "").replace(/’/g, "'").replace(/\s+/g, " ").trim().toLowerCase();
}

// ASCII words need boundaries, so "portal" is not found inside "portals". Chinese has none.
function standsAlone(text: string, start: number, end: number): boolean {
  const word = /[a-z0-9]/;
  if (start > 0 && word.test(text[start]) && word.test(text[start - 1])) return false;
  return !(end < text.length && word.test(text[end - 1]) && word.test(text[end]));
}

function decodeVector(value: string): Int8Array {
  return Int8Array.from(atob(value), (character) => character.charCodeAt(0));
}

function dot(first: Int8Array, second: Int8Array): number {
  let total = 0;
  for (let index = 0; index < first.length; index += 1) total += first[index] * second[index];
  return total;
}
