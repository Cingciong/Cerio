// Can a segment be passed at all? The planner (planner.ts) plays every segment of levels/normal/ on its own, first with
// the normal search, then with a much deeper one. Segments it cannot pass even then are marked impossible and are left
// out of training levels and demonstrations (worker.ts, teacher.ts).
//   node bot-evo/levelcheck.ts            -> bot-evo/segments_planner.json, one JSON line per segment on stdout

import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createState, loadLevel, mapPx, SUB, step } from "../core/index.ts";
import { plan, REPEAT, type PlanOptions } from "./planner.ts";

const DIR = join(import.meta.dirname, "..", "levels", "normal");
const TRIES: PlanOptions[] = [{ horizon: 12, beam: 32, commit: 3 }, { horizon: 24, beam: 96, commit: 2 }];
const out: Record<string, { passed: boolean; progress: number; effort: number }> = {};

for (const file of readdirSync(DIR).filter((f) => f.endsWith(".json")).sort()) {
  const name = file.replace(".json", "");
  const seg = { ...JSON.parse(readFileSync(join(DIR, file), "utf8")), name };
  const level = loadLevel({ player: { x: 2, y: 10 }, ...seg, type: seg.theme });
  const width = Math.max(...seg.rows.map((r: string) => r.length));
  let result = { passed: false, progress: 0, effort: 0 };
  for (const [i, opts] of TRIES.entries()) {
    const actions = plan(createState(level), { ...opts, maxDecisions: Math.max(200, width * 8) });
    const s = createState(level);
    let maxRight = s.player.right / SUB;
    for (const a of actions) for (let f = 0; f < REPEAT && s.status === "playing"; f++) {
      step(s, a);
      if (s.area === "overworld") maxRight = Math.max(maxRight, s.player.right / SUB);
    }
    const progress = s.status === "won" ? 1 : Math.min(1, maxRight / mapPx(s));
    if (progress > result.progress) result = { passed: s.status === "won", progress, effort: i + 1 };
    if (s.status === "won") break;
  }
  out[name] = result;
  console.log(JSON.stringify({ segment: name, ...result }));
}
writeFileSync(join(import.meta.dirname, "segments_planner.json"), JSON.stringify(out, null, 1));
