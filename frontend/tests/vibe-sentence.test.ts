import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import references from "../../catalog/vibe-references.json";
import index from "../../catalog/vibe-index.json";
import { createVibeSearch, type VibeIndexData } from "../src/lib/vibeSearch";
import { isVibeSentence, vibeDirections, vibeSentence } from "../src/lib/vibeSentence";

describe("sentences that compare with a game", () => {
  it.each([
    "像星露谷，但更阴暗一点", "想找一款像泰拉瑞亚的游戏", "类似空洞骑士的游戏", "hollow knight 类似", "和哈迪斯差不多，但简单一点", "跟文明6类似的",
    "Like Stardew Valley, but darker", "something like Hades", "games similar to Portal 2", "Like A Short Hike, but harder",
  ])("%s", (text) => expect(isVibeSentence(text)).toBe(true));

  it.each([
    "Celeste", "像素风游戏", "图像精美的冒险游戏", "好像没有恐怖游戏", "类似的", "25 美元以下的剧情游戏", "",
    "I'd like a cheap RPG", "I would like story games under $20", "I like shooters under $20", "Like a Dragon", "games I like", "likely good shooters", "show me games like that",
  ])("not: %s", (text) => expect(isVibeSentence(text)).toBe(false));

  it("leaves every catalog search that is already covered by fixtures alone", () => {
    const folder = "../tests/fixtures/";
    const queries = readdirSync(folder).filter((file) => file.startsWith("search-")).flatMap((file) =>
      [...readFileSync(folder + file, "utf8").matchAll(/"query": "((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]));
    expect(queries.length).toBeGreaterThan(50);
    expect(queries.filter(isVibeSentence)).toEqual(["类似空洞骑士的游戏"]);
  });
});

it("asks every shortcut in words the search understands, in both languages", () => {
  const search = createVibeSearch(index as unknown as VibeIndexData);
  const directions = [null, ...vibeDirections];
  const shortcuts = [
    // The direction words do not depend on the game, so the index takes turns and only the catalog tries them all.
    ...Object.values(references).flatMap((game) => directions.map((direction) => ({ game, direction }))),
    ...index.games.map((game, turn) => ({ game: { name: game.name, nameZh: game.nameZh ?? null }, direction: directions[turn % directions.length] })),
  ];
  const misread = shortcuts.flatMap(({ game, direction }) => (["en", "zh"] as const).flatMap((language) => {
    const sentence = vibeSentence(game, direction, language);
    const answer = search(sentence);
    const understood = answer.reference?.name === game.name && !answer.unrecognized && JSON.stringify(answer.direction) === JSON.stringify(direction);
    return understood && (!direction || isVibeSentence(sentence)) ? [] : [`${sentence} -> ${answer.reference?.name}, ${answer.unrecognized}`];
  }));
  expect(misread).toEqual([]);
});
