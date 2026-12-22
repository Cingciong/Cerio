// Test set for the requirements: medium-difficulty random levels the planner can pass.
//   node bot-evo/testset.ts scan <first seed> <count> <length>        -> one JSON line per level: seed, mean segment difficulty
//   node bot-evo/testset.ts plan <length> <seed> [seed...]            -> one JSON line per level: planner passed?, frames
//   node bot-evo/testset.ts save <length> <name prefix> <seed> [...]  -> levels/generated/<prefix>-01.json ... (playable with ?generated=<name>)
// Segment difficulty: bot-evo/segments.json (0-1000); segments the planner cannot pass: bot-evo/segments_planner.json.

import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createState, LevelGenerator, loadLevel, step, type LevelType } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";
import { plan, REPEAT } from "./planner.ts";

const HERE = import.meta.dirname;
const difficulty: Record<string, number> = JSON.parse(readFileSync(join(HERE, "segments.json"), "utf8"));
const planner: Record<string, { passed: boolean }> = JSON.parse(readFileSync(join(HERE, "segments_planner.json"), "utf8"));
const generator = new LevelGenerator(loadLibrary());
const level = (seed: number, length: number) => generator.generate(seed, { length, type: "normal" as LevelType });

const [mode, ...rest] = process.argv.slice(2);
if (mode === "scan") {
  const [first, count, length] = rest.map(Number);
  for (let seed = first; seed < first + count; seed++) {
    const names = (level(seed, length).overworld.segments ?? []).map((s) => s.name).filter((n) => n in difficulty);
    const d = names.map((n) => difficulty[n]);
    console.log(JSON.stringify({
      seed, segments: names.length, mean: d.length ? d.reduce((a, b) => a + b, 0) / d.length : 0, max: Math.max(0, ...d),
      impossible: names.some((n) => planner[n]?.passed === false),
    }));
  }
} else if (mode === "plan") {
  const [length, ...seeds] = rest.map(Number);
  for (const seed of seeds) {
    const lv = loadLevel(level(seed, length));
    const t = performance.now();
    const actions = plan(createState(lv), { maxDecisions: length * 8 });
    const s = createState(lv);
    for (const a of actions) for (let f = 0; f < REPEAT && s.status === "playing"; f++) step(s, a);
    console.log(JSON.stringify({ seed, won: s.status === "won", frames: s.frame, think: (performance.now() - t) / 1000, actions }));
  }
} else if (mode === "save") {
  const [lengthArg, prefix, ...seeds] = rest;
  const dir = join(HERE, "..", "levels", "generated");
  mkdirSync(dir, { recursive: true });
  seeds.forEach((seed, i) => {
    const name = `${prefix}-${String(i + 1).padStart(2, "0")}`;
    // the level keeps its own name (gen-normal-<seed>): the game's randomness is seeded by the name, so bots (seed) and people (file) play the same game
    writeFileSync(join(dir, `${name}.json`), JSON.stringify(level(Number(seed), Number(lengthArg)), null, 2));
    console.log(name, seed);
  });
} else {
  console.error("modes: scan | plan | save");
  process.exit(1);
}
