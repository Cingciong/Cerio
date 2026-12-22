// Headless environment worker for bot-evo. Python sends buttons, the worker plays and answers with observations.
// Frames on stdin/stdout: [u8 cmd][u32 len][payload]  ->  [u32 len][payload]
//   1 reset   JSON {seed, length, type, n, segment?, start?, maxDifficulty?, stallDecisions?, maxDecisions?}
//             start = tile to begin at; maxDifficulty = build the level only from segments this easy (bot-evo/segments.json, 0-1000)
//   4 level   -> JSON of the level built by the last reset (stored in replays of levels the browser cannot rebuild)  -> n status bytes (1 = finished) + n observation records
//   2 step    n button bytes, held REPEAT frames -> same as reset
//   3 result                                    -> n * 7 f32: maxRight px, map width px (both minus the start x when started mid-level), coins, won, frames, outcome (0 stall, 1 dead, 2 won), game score
//   0 quit

import { createState, LevelGenerator, loadLevel, mapPx, OBS_BYTES, startAt, step, SUB, writeObservation, type GameState, type LevelType, type Segment } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const REPEAT = 4; // frames per decision
let stallLimit = 150; // decisions without new progress, set by reset
let maxDecisions = 3000;

interface Env {
  state: GameState;
  done: boolean;
  maxRight: number;
  stall: number;
  decisions: number;
  mapW: number;
  previous: number;
  startPx: number; // 0, or where a run that starts mid-level began: progress counts from there
}

const generator = new LevelGenerator(loadLibrary());
const easyGenerators = new Map<number, LevelGenerator>();
let lastLevelFile: unknown = null;

/** Generator that only uses segments with difficulty <= max (start / end segments and other themes are always kept);
 *  skipImpossible: also without the segments the planner could not pass (bot-evo/segments_planner.json). */
function generatorFor(max?: number, skipImpossible = false): LevelGenerator {
  if ((max === undefined || max >= 1000) && !skipImpossible) return generator;
  max ??= 1000;
  const cacheKey = max + (skipImpossible ? 0.5 : 0);
  let g = easyGenerators.get(cacheKey);
  if (!g) {
    const checked = join(import.meta.dirname, "segments_planner.json");
    const planner: Record<string, { passed: boolean }> = skipImpossible && existsSync(checked) ? JSON.parse(readFileSync(checked, "utf8")) : {};
    const impossible = (s: Segment) => planner[s.name ?? ""]?.passed === false;
    const file = join(import.meta.dirname, "segments.json");
    const difficulty: Record<string, number> = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
    const of = (s: Segment) => difficulty[s.name ?? ""] ?? 500;
    const plain = (s: Segment) => (s.theme ?? "normal") === "normal" && !s.tags?.includes("start") && !s.tags?.includes("end");
    const easiest = new Set(loadLibrary().middles("normal").sort((a, b) => of(a) - of(b)).slice(0, 4).map((s) => s.name)); // never fewer than 4
    g = new LevelGenerator(loadLibrary((s) => !plain(s) || ((of(s) <= max! || easiest.has(s.name)) && !impossible(s))));
    easyGenerators.set(cacheKey, g);
  }
  return g;
}
const levels = new Map<string, ReturnType<typeof loadLevel>>();
const levelFiles = new Map<string, unknown>();
let envs: Env[] = [];

/** A hand-made map from levels/<normal|castle|caves>/<name>.json, same loading as ?map=<name> in the game. */
function segmentLevel(name: string) {
  const generated = name.startsWith("generated/"); // a whole level saved in levels/generated/
  const bare = generated ? name.slice("generated/".length) : name;
  if (!/^[\w.-]+$/.test(bare)) throw new Error(`bad map name: ${name}`);
  if (generated) {
    const file = join(import.meta.dirname, "..", "levels", "generated", `${bare}.json`);
    if (!existsSync(file)) throw new Error(`no generated level named ${bare}`);
    return loadLevel(JSON.parse(readFileSync(file, "utf8")));
  }
  for (const dir of ["normal", "castle", "caves"]) {
    const file = join(import.meta.dirname, "..", "levels", dir, `${name}.json`);
    if (existsSync(file)) {
      const seg = { ...JSON.parse(readFileSync(file, "utf8")), name };
      return loadLevel({ player: { x: 2, y: 10 }, ...seg, type: seg.theme });
    }
  }
  throw new Error(`no map named ${name}`);
}

function levelFor(seed: number, length: number, type: LevelType, segment?: string, maxDifficulty?: number, skipImpossible = false) {
  const key = segment ? `map:${segment}` : `${type}:${length}:${seed}:${maxDifficulty ?? 1000}:${skipImpossible}`;
  let level = levels.get(key);
  if (!level) {
    if (levels.size > 64) {
      levels.clear();
      levelFiles.clear();
    }
    const file = segment ? null : generatorFor(maxDifficulty, skipImpossible).generate(seed, { length, type });
    level = segment ? segmentLevel(segment) : loadLevel(file!);
    levels.set(key, level);
    levelFiles.set(key, file);
  }
  lastLevelFile = levelFiles.get(key) ?? null;
  return level;
}

function observations(): Buffer {
  const n = envs.length;
  const out = Buffer.alloc(n + n * OBS_BYTES);
  envs.forEach((e, i) => {
    out[i] = e.done ? 1 : 0;
    if (!e.done) writeObservation(out, n + i * OBS_BYTES, e.state, e.previous, e.stall / stallLimit);
  });
  return out;
}

function reset(seed: number, length: number, type: LevelType, n: number, segment?: string, start?: number, maxDifficulty?: number, skipImpossible = false): Buffer {
  const base = levelFor(seed, length, type, segment, maxDifficulty, skipImpossible);
  const level = start ? startAt(base, start) : base;
  envs = Array.from({ length: n }, () => {
    const state = createState(level);
    const startPx = start ? state.player.x / SUB : 0;
    return { state, done: false, maxRight: state.player.right / SUB, stall: 0, decisions: 0, mapW: mapPx(state), previous: 0, startPx };
  });
  return observations();
}

function advance(buttons: Buffer): Buffer {
  envs.forEach((e, i) => {
    if (e.done) return;
    const s = e.state;
    e.previous = buttons[i];
    for (let f = 0; f < REPEAT && s.status === "playing"; f++) step(s, buttons[i]);
    e.decisions++;
    const right = s.player.right / SUB;
    if (s.area === "overworld" && right > e.maxRight + 0.5) {
      e.maxRight = right;
      e.stall = 0;
    } else e.stall++;
    if (s.status !== "playing" || e.stall >= stallLimit || e.decisions >= maxDecisions) e.done = true;
  });
  return observations();
}

function results(): Buffer {
  const out = Buffer.alloc(envs.length * 28);
  envs.forEach((e, i) => {
    const won = e.state.status === "won";
    const values = [(won ? e.mapW : e.maxRight) - e.startPx, e.mapW - e.startPx, e.state.coins, won ? 1 : 0, e.state.frame, won ? 2 : e.state.status === "dead" ? 1 : 0, e.state.score];
    values.forEach((v, k) => out.writeFloatLE(v, i * 28 + k * 4));
  });
  return out;
}

function send(payload: Buffer): void {
  const head = Buffer.alloc(4);
  head.writeUInt32LE(payload.length);
  process.stdout.write(Buffer.concat([head, payload]));
}

function handle(cmd: number, payload: Buffer): void {
  if (cmd === 0) process.exit(0);
  if (cmd === 1) {
    const p = JSON.parse(payload.toString("utf8"));
    stallLimit = p.stallDecisions ?? 150;
    maxDecisions = p.maxDecisions ?? 3000;
    send(reset(p.seed, p.length, p.type ?? "normal", p.n, p.segment, p.start, p.maxDifficulty, Boolean(p.skipImpossible)));
  } else if (cmd === 2) send(advance(payload));
  else if (cmd === 3) send(results());
  else if (cmd === 4) send(Buffer.from(JSON.stringify(lastLevelFile)));
}

let pending = Buffer.alloc(0);
process.stdin.on("data", (chunk: Buffer) => {
  pending = Buffer.concat([pending, chunk]);
  while (pending.length >= 5) {
    const len = pending.readUInt32LE(1);
    if (pending.length < 5 + len) break;
    const cmd = pending[0];
    const payload = pending.subarray(5, 5 + len);
    pending = pending.subarray(5 + len);
    handle(cmd, payload);
  }
});
process.stdin.on("end", () => process.exit(0));
