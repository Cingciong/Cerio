// Bot observation layout tests.
import { describe, expect, it } from "vitest";
import { Button } from "../core/config/buttons.ts";
import { createState, ENTITY_IDS, LevelGenerator, loadLevel, OBS, OBS_BYTES, step, Tile, writeObservation } from "../core/index.ts";
import { loadLibrary } from "../headless/tools/segmentFiles.ts";

const level = () => loadLevel(new LevelGenerator(loadLibrary()).generate(5, { length: 60, type: "normal" }));

describe("bot observation", () => {
  it("has the layout the Python side expects", () => {
    expect(OBS_BYTES).toBe(OBS.w * OBS.h * 2 + OBS.maxEnemies + 4 * (OBS.scalars + OBS.maxEnemies * OBS.enemyFloats));
    expect(Object.keys(ENTITY_IDS).length).toBeLessThan(OBS.slots);
  });

  it("shows ground under the player, walls left of the map and the power state", () => {
    const state = createState(level());
    for (let i = 0; i < 30; i++) step(state, 0); // land
    const buf = Buffer.alloc(OBS_BYTES);
    writeObservation(buf, 0, state);
    expect(buf[0 * OBS.w + 0]).toBe(Tile.hard); // outside the map on the left
    const column = Array.from({ length: OBS.h }, (_, y) => buf[y * OBS.w + OBS.behind]);
    expect(column).toContain(Tile.floor);
    const scalars = OBS.w * OBS.h * 2 + OBS.maxEnemies;
    expect(buf.readFloatLE(scalars + 8)).toBe(1); // on the ground
    expect(buf.readFloatLE(scalars + 20)).toBe(1); // small
  });

  it("remembers the previous buttons and tells progress and time", () => {
    const state = createState(level());
    for (let i = 0; i < 30; i++) step(state, 0);
    const buf = Buffer.alloc(OBS_BYTES);
    writeObservation(buf, 0, state, Button.right | Button.jump);
    const scalars = OBS.w * OBS.h * 2 + OBS.maxEnemies;
    const prev = Array.from({ length: 6 }, (_, k) => buf.readFloatLE(scalars + 60 + k * 4));
    expect(prev).toEqual([0, 1, 1, 0, 0, 0]); // left, right, jump, run, down, attack
    expect(buf.readFloatLE(scalars + 84)).toBeGreaterThan(0); // progress
    expect(buf.readFloatLE(scalars + 84)).toBeLessThan(1);
    expect(buf.readFloatLE(scalars + 88)).toBeGreaterThan(0); // tiles left / 100
    expect(buf.readFloatLE(scalars + 92)).toBeCloseTo(30 / 7200); // time
  });

  it("describes the ground ahead and the stall counter", () => {
    const state = createState(level());
    for (let i = 0; i < 30; i++) step(state, 0);
    const buf = Buffer.alloc(OBS_BYTES);
    writeObservation(buf, 0, state, 0, 0.5);
    const scalars = OBS.w * OBS.h * 2 + OBS.maxEnemies;
    const ahead = Array.from({ length: 12 }, (_, k) => buf.readFloatLE(scalars + 96 + k * 4));
    expect(ahead[0]).toBeCloseTo(0); // standing on the ground
    expect(ahead.every((v) => v >= -1 && v <= 1)).toBe(true);
    expect(buf.readFloatLE(scalars + 144)).toBeCloseTo(0.5);
  });

  it("is deterministic", () => {
    const a = Buffer.alloc(OBS_BYTES);
    const b = Buffer.alloc(OBS_BYTES);
    const [s1, s2] = [createState(level()), createState(level())];
    for (let i = 0; i < 100; i++) {
      step(s1, 2 | 8);
      step(s2, 2 | 8);
    }
    writeObservation(a, 0, s1);
    writeObservation(b, 0, s2);
    expect(a.equals(b)).toBe(true);
  });
});
