// Why and where did the bot stop? Replays a bot-evo replay (seed + buttons, deterministic) and prints one JSON line per level:
//   node bot-evo/analyzeReplay.ts <replay.json> <stallDecisions>
// outcome: won | dead | stuck | timeout, cause (for dead: pit / lava / enemy; for stuck: still / circling), segment where it ended.

import { readFileSync } from "node:fs";
import { createState, isDeadly, LevelGenerator, loadLevel, mapPx, startAt, step, SUB, TILE, TILE_SUB, toTile, type LevelType } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";

const replay = JSON.parse(readFileSync(process.argv[2], "utf8"));
const stallDecisions = Number(process.argv[3] ?? 150);
const generator = new LevelGenerator(loadLibrary());

for (const l of replay.levels) {
  const file = l.map ?? generator.generate(l.seed, { length: l.length, type: l.type as LevelType });
  const level = loadLevel(file);
  const state = createState(l.start ? startAt(level, l.start) : level);
  const xs: number[] = []; // player x (px) after every decision
  let maxRight = state.player.right / SUB;
  while (state.status === "playing" && state.frame < l.actions.length * replay.repeat) {
    step(state, l.actions[Math.floor(state.frame / replay.repeat)] ?? 0);
    if (state.area === "overworld") maxRight = Math.max(maxRight, state.player.right / SUB);
    if (state.frame % replay.repeat === 0) xs.push(state.player.x / SUB);
  }

  const { player, map } = state;
  let outcome: string, cause = "";
  if (state.status === "won") outcome = "won";
  else if (state.status === "dead") {
    outcome = "dead";
    let lava = false;
    for (let ty = toTile(player.y); ty <= toTile(player.bottom - 1); ty++)
      for (let tx = toTile(player.x); tx <= toTile(player.right - 1); tx++) lava ||= isDeadly(map, tx, ty);
    cause = player.y > map.height * TILE_SUB ? "pit" : lava ? "lava" : "enemy";
  } else {
    const recent = xs.slice(-stallDecisions);
    const moved = recent.length ? Math.max(...recent) - Math.min(...recent) : 0;
    outcome = l.actions.length >= (replay.maxDecisions ?? Infinity) ? "timeout" : "stuck";
    cause = moved < TILE ? "still" : "circling";
  }

  const tile = Math.floor(maxRight / TILE);
  const segments: { name: string; x: number; w: number }[] = (file as { overworld?: { segments?: { name: string; x: number; w: number }[] } }).overworld?.segments ?? [];
  const seg = segments.find((s) => tile >= s.x && tile < s.x + s.w);
  console.log(JSON.stringify({
    seed: l.seed, start: l.start ?? 0, outcome, cause, area: state.area,
    tile, segment: seg?.name ?? "?", segmentTile: seg ? tile - seg.x : -1, progress: state.status === "won" ? 1 : Math.min(1, maxRight / mapPx(state)),
    decisions: l.actions.length, frames: state.frame, gameScore: state.score,
  }));
}
