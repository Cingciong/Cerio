// Demonstrations for bot-evo: the planner (planner.ts) plays random levels and every decision is written as
// [observation record (same bytes as worker.ts sends) + 1 byte buttons]. bc.py teaches the network to copy them.
//   node bot-evo/teacher.ts <first seed> <levels> <length> <out.bin>
// One JSON line per level on stdout.

import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createState, LevelGenerator, loadLevel, mapPx, OBS_BYTES, SUB, step, writeObservation } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";
import { plan, REPEAT } from "./planner.ts";

const [first, count, length, out] = [Number(process.argv[2]), Number(process.argv[3]), Number(process.argv[4]), process.argv[5]];
const STALL = 150; // same as the training default, the observation carries stall / limit
const DROP_BEFORE_DEATH = 15; // the decisions that led into a death are not worth copying

const checked = join(import.meta.dirname, "segments_planner.json");
const planner: Record<string, { passed: boolean }> = existsSync(checked) ? JSON.parse(readFileSync(checked, "utf8")) : {};
const generator = new LevelGenerator(loadLibrary((s) => planner[s.name ?? ""]?.passed !== false)); // segments the planner could not pass are left out
writeFileSync(out, Buffer.alloc(0));

for (let seed = first; seed < first + count; seed++) {
  const t = performance.now();
  const level = loadLevel(generator.generate(seed, { length, type: "normal" }));
  const actions = plan(createState(level), { maxDecisions: length * 8 });

  const state = createState(level);
  const records: Buffer[] = [];
  let previous = 0, stall = 0, maxRight = state.player.right / SUB;
  for (const a of actions) {
    const rec = Buffer.alloc(OBS_BYTES + 1);
    writeObservation(rec, 0, state, previous, stall / STALL);
    rec[OBS_BYTES] = a;
    records.push(rec);
    for (let f = 0; f < REPEAT && state.status === "playing"; f++) step(state, a);
    previous = a;
    const right = state.player.right / SUB;
    if (state.area === "overworld" && right > maxRight + 0.5) {
      maxRight = right;
      stall = 0;
    } else stall++;
    if (state.status !== "playing") break;
  }
  const kept = state.status === "won" ? records : records.slice(0, Math.max(0, records.length - DROP_BEFORE_DEATH));
  if (kept.length) appendFileSync(out, Buffer.concat(kept));
  console.log(JSON.stringify({
    seed, status: state.status, progress: state.status === "won" ? 1 : maxRight / mapPx(state), decisions: actions.length, kept: kept.length,
    seconds: Math.round((performance.now() - t) / 100) / 10,
  }));
}
