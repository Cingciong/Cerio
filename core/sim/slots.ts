// Question block contents per segment style.
import { RULES } from "../config/config.ts";
import type { ItemType, SlotItem } from "../entities/powerup.ts";
import type { GameState } from "./state.ts";
import { gameAt } from "../world/level.ts";

export function blockKey(area: string, width: number, tx: number, ty: number): string {
  return `${area}:${ty * width + tx}`;
}


export const SUIT_ITEMS: readonly SlotItem[] = ["flower", "leaf", "tanooki", "frog", "hammer_suit"];

/**
 * Does `item` fit the style (SMB1 / SMB3) of the segment at tile `tx`?
 * The SMB3 suits (RULES.smb3OnlyItems) only come out of blocks in SMB3 segments.
 * Anything that is not an SMB3 segment counts as SMB1, the same way the renderer decides.
 */
export function itemFitsGame(state: GameState, item: SlotItem, tx: number): boolean {
  if (!RULES.itemsByGame) return true;
  if (!(RULES.smb3OnlyItems as readonly string[]).includes(item)) return true;
  return gameAt(state.level, state.area, tx) === "smb3";
}

/** The item that actually comes out: an SMB3 suit in an SMB1 segment becomes RULES.smb1Fallback. */
export function itemForGame(state: GameState, item: SlotItem, tx: number): SlotItem {
  return itemFitsGame(state, item, tx) ? item : (RULES.smb1Fallback as ItemType);
}

export function plannedItem(state: GameState, tx: number, ty: number): SlotItem | undefined {
  const item = state.blockItems[blockKey(state.area, state.map.width, tx, ty)];
  if (!item) return undefined;
  const small = state.player.form === "small";
  if (small && SUIT_ITEMS.includes(item)) return "mushroom";
  if (!small && item === "mushroom") return itemForGame(state, RULES.mushroomUpgrade as ItemType, tx);
  return itemForGame(state, item, tx);
}
