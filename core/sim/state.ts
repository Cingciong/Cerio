// Game state and its creation.
import { Enemy } from "../entities/enemy.ts";
import type { Level } from "../world/level.ts";
import { PLAYER } from "../config/config.ts";
import { Player } from "../entities/player.ts";
import { SUB, TILE } from "../config/constants.ts";
import type { TileMap } from "../world/tiles.ts";
import { createEnemy } from "../entities/enemy.ts";
import { Item, type SlotItem } from "../entities/powerup.ts";
import type { Projectile } from "../entities/projectile.ts";
import type { Bump, Debris, GameEvent } from "./blocks.ts";
import type { PipeTravel } from "./pipes.ts";
import { Platform } from "../entities/platform.ts";
import type { RedRing } from "./redcoins.ts";
import { Rng } from "./rng.ts";
import { blockKey } from "./slots.ts";

export type Status = "playing" | "dead" | "won";

export interface GameState {
  level: Level;
  area: string; 
  map: TileMap; 
  maps: Record<string, TileMap>; 
  frame: number;
  nextEnemyId: number;
  status: Status;
  player: Player;
  items: Item[];
  projectiles: Projectile[];
  enemies: Enemy[]; // enemies of the current area
  platforms: Platform[];
  areaEnemies: Record<string, Enemy[]>; // enemies of other areas stay paused
  areaPlatforms: Record<string, Platform[]>;
  pipe?: PipeTravel; // set while sliding through a pipe
  standingPlatform?: Platform | null;
  bumps: Bump[];
  debris: Debris[];
  events: GameEvent[]; 
  freezeTimer: number;
  coins: number;
  multiCoins: Record<string, number>;
  blockItems: Record<string, SlotItem>; // planned contents of ? blocks, key = blockKey()
  redRings: RedRing[];
  redRingsCleared: number;
  rng: Rng; // seeded, used for gameplay randomness (e.g. which power-up a ? block gives)
  score: number;
  MaxDistance: number;
  VisitedAreas: string[];
}

/** Same level + same seed + same inputs = same game. Default seed comes from the level name. */
export function createState(level: Level, seed: number = hashName(level.name)): GameState {
  let id = 0;
  let platformId = 0;
  const areaEnemies: Record<string, Enemy[]> = {};
  const areaPlatforms: Record<string, Platform[]> = {};
  const maps: Record<string, TileMap> = {};
  const blockItems: Record<string, SlotItem> = {};
  for (const [name, area] of Object.entries(level.areas)) {
    for (const b of area.blocks) blockItems[blockKey(name, area.map.width, b.tx, b.ty)] = b.item;
    areaEnemies[name] = area.enemies.map((e) => createEnemy(id++, e.type, e.x, e.y, e.count));
    areaPlatforms[name] = (area.platforms ?? []).map(
      (p) => new Platform(platformId++, p.x, p.y, p.w, p.h, p.type, p.range, p.speed, p.dir)
    );
    maps[name] = { ...area.map, tiles: area.map.tiles.slice() };
  }
  return {
    level,
    area: "overworld",
    map: maps.overworld,
    maps,
    frame: 0,
    nextEnemyId: id,
    status: "playing",
    player: new Player(level.playerStart.x + ((TILE - PLAYER.w) / 2) * SUB, level.playerStart.y), // centred in the tile
    items: [],
    projectiles: [],
    enemies: areaEnemies.overworld,
    platforms: areaPlatforms.overworld ?? [],
    areaEnemies,
    areaPlatforms,
    standingPlatform: null,
    freezeTimer: 0,
    bumps: [],
    debris: [],
    events: [],
    coins: 0,
    multiCoins: {},
    blockItems,
    redRings: Object.entries(level.areas).flatMap(([name, a]) =>
      (a.redRings ?? []).map((r) => ({ ...r, area: name, phase: "waiting" as const, timer: 0, collected: r.coins.map(() => false) })),
    ),
    redRingsCleared: 0,
    rng: new Rng(seed),
    score: 0,
    MaxDistance: 0,
    VisitedAreas: ["overworld"],
  };
}

function hashName(name: string): number {
  let h = 2166136261;
  for (let i = 0; i < name.length; i++) h = Math.imul(h ^ name.charCodeAt(i), 16777619);
  return h >>> 0;
}

export function setArea(state: GameState, area: string): void {
  state.area = area;
  state.map = state.maps[area];
  state.enemies = state.areaEnemies[area];
  state.platforms = state.areaPlatforms[area] ?? [];
  state.standingPlatform = null;
  state.freezeTimer = 0;
  state.bumps = [];
  state.debris = [];
  state.projectiles = [];
}

export function addScore(state: GameState, amount: number): void {
  state.score = Math.max(0, state.score + amount);
}