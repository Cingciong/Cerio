// The planner (planner.ts) plays levels and its buttons are written as a bot-evo replay (same format as training replays),
// so it can be analysed (analyzeReplay.ts), watched in the game or rendered (video.ts) like any trained network.
//   node bot-evo/planReplay.ts <first seed> <levels> <length> <out.json>

import { writeFileSync } from "node:fs";
import { createState, LevelGenerator, loadLevel, type LevelType } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";
import { plan, REPEAT } from "./planner.ts";

const [first, count, length, out] = [Number(process.argv[2]), Number(process.argv[3]), Number(process.argv[4]), process.argv[5]];
const generator = new LevelGenerator(loadLibrary());
const levels = [];
for (let seed = first; seed < first + count; seed++) {
  const t = performance.now();
  const actions = plan(createState(loadLevel(generator.generate(seed, { length, type: "normal" as LevelType }))), { maxDecisions: length * 8 });
  levels.push({ seed, length, type: "normal", actions, thinkSeconds: (performance.now() - t) / 1000 });
  console.log(JSON.stringify({ seed, decisions: actions.length, seconds: Math.round(performance.now() - t) / 1000 }));
}
writeFileSync(out, JSON.stringify({ run: "planner", gen: 0, score: 0, repeat: REPEAT, levels }));
