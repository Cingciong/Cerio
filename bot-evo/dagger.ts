// DAgger (Ross et al. 2011) for bot-evo: the network plays on its own (a replay from diagnose.py), and at every
// `every`-th decision the planner says what it would press from exactly that state. The network then learns from
// situations it really gets into, not only from the planner's own perfect runs.
//   node bot-evo/dagger.ts <replay.json> <part> <parts> <out.bin> [every]
// Writes [observation + 1 byte planner buttons] records, the same format as teacher.ts.

import { readFileSync, writeFileSync } from "node:fs";
import { createState, LevelGenerator, loadLevel, OBS_BYTES, startAt, step, SUB, writeObservation, type LevelType } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";
import { REPEAT, search } from "./planner.ts";

const [path, part, parts, out] = [process.argv[2], Number(process.argv[3]), Number(process.argv[4]), process.argv[5]];
const every = Number(process.argv[6] ?? 3);
const STALL = 150;
const replay = JSON.parse(readFileSync(path, "utf8"));
const generator = new LevelGenerator(loadLibrary());
const records: Buffer[] = [];

replay.levels.forEach((l: { seed: number; length: number; type: string; start?: number; map?: unknown; actions: number[] }, i: number) => {
  if (i % parts !== part) return;
  const level = loadLevel((l.map as Parameters<typeof loadLevel>[0]) ?? generator.generate(l.seed, { length: l.length, type: l.type as LevelType }));
  const state = createState(l.start ? startAt(level, l.start) : level);
  let previous = 0, stall = 0, maxRight = state.player.right / SUB, labelled = 0;
  for (const [d, a] of l.actions.entries()) {
    if (state.status !== "playing") break;
    if (d % every === 0) {
      const rec = Buffer.alloc(OBS_BYTES + 1);
      writeObservation(rec, 0, state, previous, stall / STALL);
      rec[OBS_BYTES] = search(state, 12, 32)[0];
      records.push(rec);
      labelled++;
    }
    for (let f = 0; f < REPEAT && state.status === "playing"; f++) step(state, a); // the network's own action
    previous = a;
    const right = state.player.right / SUB;
    if (state.area === "overworld" && right > maxRight + 0.5) {
      maxRight = right;
      stall = 0;
    } else stall++;
  }
  console.log(JSON.stringify({ seed: l.seed, labelled }));
});
writeFileSync(out, Buffer.concat(records));
