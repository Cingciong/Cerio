// Renders bot-evo replays to an MP4 (simple coloured blocks, not the game sprites): replays the recorded buttons in the
// deterministic simulation and pipes the frames to ffmpeg.
//   node bot-evo/video.ts <out.mp4> <replay.json>:<level index> [<replay.json>:<level index> ...]

import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createState, ENEMIES, LevelGenerator, loadLevel, startAt, step, SUB, TILE, TILES, type LevelType } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";

const W = 256, H = 240, SCALE = 3, SKY = [92, 148, 252];
const [out, ...clips] = process.argv.slice(2);
const generator = new LevelGenerator(loadLibrary());

const hex = (c: string): number[] => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
const tileColor: Record<number, number[] | null> = {};
for (const [name, t] of Object.entries(TILES) as [string, { id: number; solid?: boolean; color?: string }][]) {
  tileColor[t.id] = t.color ? hex(t.color) : name.includes("lava") ? [255, 80, 0] : t.solid ? [150, 80, 30] : name === "air" ? null : [240, 200, 60];
}

const ffmpeg = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", `${W}x${H}`, "-r", "60", "-i", "-",
  "-vf", `scale=${W * SCALE}:${H * SCALE}:flags=neighbor`, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", out], { stdio: ["pipe", "inherit", "inherit"] });

const frame = Buffer.alloc(W * H * 3);
const rect = (x: number, y: number, w: number, h: number, c: number[]) => {
  for (let yy = Math.max(0, Math.floor(y)); yy < Math.min(H, Math.ceil(y + h)); yy++)
    for (let xx = Math.max(0, Math.floor(x)); xx < Math.min(W, Math.ceil(x + w)); xx++) frame.set(c, (yy * W + xx) * 3);
};
const write = (b: Buffer) => new Promise<void>((ok) => (ffmpeg.stdin.write(b) ? ok() : ffmpeg.stdin.once("drain", () => ok())));

for (const clip of clips) {
  const [file, idx] = [clip.slice(0, clip.lastIndexOf(":")), Number(clip.slice(clip.lastIndexOf(":") + 1))];
  const replay = JSON.parse(readFileSync(file, "utf8"));
  const l = replay.levels[idx];
  const level = loadLevel(l.map ?? generator.generate(l.seed, { length: l.length, type: l.type as LevelType }));
  const s = createState(l.start ? startAt(level, l.start) : level);
  let hold = 90; // frames shown after the end
  while (hold > 0) {
    if (s.status === "playing" && s.frame < l.actions.length * replay.repeat) step(s, l.actions[Math.floor(s.frame / replay.repeat)] ?? 0);
    else hold--;
    const px = s.player.x / SUB, py = s.player.y / SUB;
    const camX = Math.max(0, Math.min(s.map.width * TILE - W, px - W / 3));
    frame.fill(0);
    rect(0, 0, W, H, s.area === "overworld" ? SKY : [0, 0, 0]);
    for (let ty = 0; ty < s.map.height; ty++)
      for (let tx = Math.floor(camX / TILE); tx <= Math.floor((camX + W) / TILE); tx++) {
        const c = tileColor[s.map.tiles[ty * s.map.width + tx]];
        if (c) rect(tx * TILE - camX, ty * TILE, TILE, TILE, c);
      }
    for (const e of s.enemies) if (e.alive) rect(e.x / SUB - camX, e.y / SUB, e.w, e.h, hex((ENEMIES as Record<string, { color?: string }>)[e.type]?.color ?? "#000000"));
    for (const it of s.items) if (it.alive) rect(it.x / SUB - camX, it.y / SUB, it.w, it.h, [255, 255, 255]);
    rect(px - camX, py, s.player.w, s.player.h, s.status === "dead" ? [60, 60, 60] : [230, 20, 20]);
    const done = s.status === "won" ? [40, 200, 40] : s.status === "dead" ? [200, 40, 40] : [255, 255, 255];
    rect(0, H - 4, (W * Math.min(1, s.player.right / SUB / (s.map.width * TILE))), 4, done); // progress bar
    await write(frame);
  }
  console.log(`${clip}: ${s.status}, ${s.frame} frames`);
}
ffmpeg.stdin.end();
await new Promise((ok) => ffmpeg.on("close", ok));
