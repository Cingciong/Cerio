// Teacher for bot-evo: plays a level by searching the (deterministic) simulation ahead, like the A* bot that won the
// 2009 Mario AI competition. Receding-horizon beam search: from the current state try button sequences for `horizon`
// decisions, keep the `beam` best states (furthest right, alive), commit the first `commit` decisions of the best one, repeat.

import { Button, isSolid, step, toTile, type GameState } from "../core/index.ts";

export const REPEAT = 4; // frames per decision, same as worker.ts

const R = Button.right, L = Button.left, J = Button.jump, B = Button.run;
export const ACTIONS = [R | B, R | B | J, R, R | J, J, 0, L, L | J];

/** Deep copy of a game state (class instances keep their prototype, shared references stay shared). The level and the configs are read-only and are not copied. */
export function cloneState(state: GameState): GameState {
  const seen = new Map<unknown, unknown>();
  const copy = (v: unknown, key?: string): unknown => {
    if (v === null || typeof v !== "object" || key === "level" || key === "cfg") return v;
    if (seen.has(v)) return seen.get(v);
    if (ArrayBuffer.isView(v)) {
      const t = (v as unknown as { slice: () => unknown }).slice();
      seen.set(v, t);
      return t;
    }
    if (Array.isArray(v)) {
      const a: unknown[] = [];
      seen.set(v, a);
      for (const x of v) a.push(copy(x));
      return a;
    }
    if (v instanceof Map) {
      const m = new Map();
      seen.set(v, m);
      for (const [k, x] of v) m.set(k, copy(x));
      return m;
    }
    if (v instanceof Set) {
      const s = new Set();
      seen.set(v, s);
      for (const x of v) s.add(copy(x));
      return s;
    }
    const o = Object.create(Object.getPrototypeOf(v));
    seen.set(v, o);
    for (const k of Object.keys(v)) o[k] = copy((v as Record<string, unknown>)[k], k);
    return o;
  };
  return copy(state) as GameState;
}

function advance(state: GameState, buttons: number): void {
  for (let f = 0; f < REPEAT && state.status === "playing"; f++) step(state, buttons);
}

interface Node {
  state: GameState;
  seq: number[];
  value: number;
}

/** Falling with no floor anywhere below: alive now, but doomed (the search horizon may end before the death). */
function overPit(s: GameState): boolean {
  const p = s.player;
  if (p.onGround || p.vy <= 0) return false;
  for (let tx = toTile(p.x); tx <= toTile(p.right - 1); tx++) {
    for (let ty = toTile(p.bottom); ty < s.map.height; ty++) if (isSolid(s.map, tx, ty)) return false;
  }
  return true;
}

const value = (s: GameState): number =>
  s.status === "won" ? 1e12 : s.status === "dead" ? -1e12 : (s.area === "overworld" ? s.player.right : 0) + s.player.vx * 2 - (overPit(s) ? 1e9 : 0);

const key = (s: GameState): string =>
  `${s.area}:${Math.round(s.player.x / 64)}:${Math.round(s.player.y / 64)}:${Math.sign(s.player.vx)}:${Math.round(s.player.vy / 16)}:${s.player.onGround ? 1 : 0}`;

export interface PlanOptions {
  horizon?: number;
  beam?: number;
  commit?: number;
  maxDecisions?: number;
}

/** One search from `state` (not changed): the best button sequence found, at least one decision long. */
export function search(state: GameState, horizon: number, beam: number): number[] {
  let frontier: Node[] = [{ state, seq: [], value: value(state) }];
  let bestNode: Node | null = null;
  for (let d = 0; d < horizon && frontier.length; d++) {
    const children = new Map<string, Node>();
    for (const n of frontier) {
      for (const a of ACTIONS) {
        const c = cloneState(n.state);
        advance(c, a);
        const node = { state: c, seq: [...n.seq, a], value: value(c) };
        if (c.status === "won") return node.seq;
        if (c.status === "dead") continue;
        const k = key(c);
        const old = children.get(k);
        if (!old || old.value < node.value) children.set(k, node);
      }
    }
    frontier = [...children.values()].sort((x, y) => y.value - x.value).slice(0, beam);
    if (frontier.length && (!bestNode || frontier[0].value >= bestNode.value || d === horizon - 1)) bestNode = frontier[0];
  }
  return bestNode?.seq.length ? bestNode.seq : [R];
}

/** Buttons for every decision until the level is won, lost or `maxDecisions` is reached. */
export function plan(start: GameState, opts: PlanOptions = {}): number[] {
  const horizon = opts.horizon ?? 12, beam = opts.beam ?? 32, commit = opts.commit ?? 3, maxDecisions = opts.maxDecisions ?? 2400;
  const state = cloneState(start);
  const actions: number[] = [];
  let best = state.player.right, stalled = 0;
  while (state.status === "playing" && actions.length < maxDecisions) {
    const chosen = search(state, stalled > 20 ? horizon * 2 : horizon, beam).slice(0, commit); // stuck: look further ahead
    for (const a of chosen) {
      advance(state, a);
      actions.push(a);
      if (state.status !== "playing") break;
    }
    if (state.player.right > best + 8) {
      best = state.player.right;
      stalled = 0;
    } else stalled += chosen.length;
    if (stalled > 300) break; // gives up
  }
  return actions;
}
