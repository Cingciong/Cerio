// One simulation frame: player, enemies, items, collisions.

import { Button, has, type Buttons } from "../config/buttons.ts";
import { SUB, TILE_SUB } from "../config/constants.ts";
import { PLAYER, PROJECTILES, RULES } from "../config/config.ts";
import type { GameState } from "./state.ts";
import { Enemy, BulletBillCannon, Goomba, HammerBro, KoopaParaTroopa, MiniGoomba, ParaGoombaBrown, VenusFireTrap } from "../entities/enemy.ts";
import { isDeadly, isGoal, isSolid, Tile, tileAt, toTile, type TileMap } from "../world/tiles.ts";
import type { Body } from "../entities/body.ts";
import { Item, type ItemType, type SlotItem } from "../entities/powerup.ts";
import { Projectile } from "../entities/projectile.ts";
import { hitBlockAbove, stepBlocks } from "./blocks.ts";
import { stepPipe, tryEnterPipe } from "./pipes.ts";
import { updateRedCoins } from "./redcoins.ts";
import { collectCoins } from "./coins.ts";
import { itemFitsGame, itemForGame, plannedItem, SUIT_ITEMS } from "./slots.ts";
import { SCORE } from "../config/config.ts";
import { addScore } from "./state.ts";

/** True when the hitbox overlaps any tile for which `test` holds. */
function touching(map: TileMap, body: Body, test: (map: TileMap, tx: number, ty: number) => boolean): boolean {
  for (let ty = toTile(body.y); ty <= toTile(body.bottom - 1); ty++) {
    for (let tx = toTile(body.x); tx <= toTile(body.right - 1); tx++) if (test(map, tx, ty)) return true;
  }
  return false;
}

/** Item of a `?` block with no planned content. `tx` (the block's tile column) lets it follow the style of the segment. */
export function questionItem(state: GameState, tx?: number): ItemType {
  if (state.player.form === 'small') return 'mushroom';
  if (RULES.questionItem !== 'auto') {
    const fixed = RULES.questionItem as ItemType;
    return (tx === undefined ? fixed : itemForGame(state, fixed, tx)) as ItemType;
  }
  const all = RULES.questionPool as ItemType[];
  const pool = tx === undefined ? all : all.filter((item) => itemFitsGame(state, item, tx));
  return state.rng.pick(pool.length ? pool : [RULES.smb1Fallback as ItemType]);
}

export type EnemyButtons = Record<number, Buttons>;

function rewardEnemyKill(state: GameState, enemy: Enemy): void {
  const points = (enemy.cfg as any).score ?? SCORE.defaultEnemy;
  addScore(state, points);
  state.events.push({ type: "enemyDefeat" });
}

function damagePlayer(state: GameState): void {
  const hadPower = state.player.powerState !== 'small';
  state.player.takeDamage();
  if (hadPower && state.player.alive && state.player.invulnerableTimer > 0) {
    addScore(state, SCORE.powerupLost);
  }
}
export function step(state: GameState, buttons: Buttons, enemyButtons: EnemyButtons = {}): void {
  if (state.status !== "playing") return;
  state.frame++;
  state.events = [];
  if (state.pipe) return stepPipe(state);
  stepBlocks(state);

  const { player, map, platforms } = state;
  const playerWasAlive = player.alive;

  for (const platform of platforms) {
    const oldX = platform.x;
    const oldY = platform.y;
    platform.update();

    if (state.standingPlatform === platform) {
      const dx = platform.x - oldX;
      const dy = platform.y - oldY;


      player.x += dx;
      if (dx !== 0) {
        const tx = dx > 0 ? toTile(player.right - 1) : toTile(player.x);
        let hitWall = false;
        for (let ty = toTile(player.y); ty <= toTile(player.bottom - 1); ty++) {
          if (isSolid(map, tx, ty)) {
            hitWall = true;
            break;
          }
        }
        if (hitWall) {
          player.x = dx > 0 ? tx * TILE_SUB - player.w * SUB : (tx + 1) * TILE_SUB;
          player.hit.wall = true;
        }
      }


      player.y += dy;
      for (let tx = toTile(player.x); tx <= toTile(player.right - 1); tx++) {
        if (isSolid(map, tx, toTile(player.y))) {
          player.y = (toTile(player.y) + 1) * TILE_SUB;
          player.hit.ceiling = true;
          if (player.bottom > platform.y) {
            player.alive = false; 
          }
        }
      }
    }
  }

  const prevBottom = player.bottom;
  const prevX = player.x;
  const prevY = player.y;

  const wasGrounded = player.onGround;
  const hit = player.update(buttons, map);
  if (wasGrounded && !player.onGround && player.vy < 0 && has(player.buttons, Button.jump) &&
  !has(player.prevButtons, Button.jump)) {
    state.events.push({ type: "jump" });
  }
  for (const cannon of state.enemies) {
    if (!(cannon instanceof BulletBillCannon) || !cannon.alive || !player.overlaps(cannon)) continue;

    const prevRight = prevX + player.w * SUB;
    const prevBottomAtCannon = prevY + player.h * SUB;
    const wasVerticallyAligned = prevY < cannon.bottom && prevBottomAtCannon > cannon.y;

    if (wasVerticallyAligned && prevRight <= cannon.x && player.right > cannon.x) {
      player.x = cannon.x - player.w * SUB;
      player.vx = 0;
      player.hit.wall = true;
    } else if (wasVerticallyAligned && prevX >= cannon.right && player.x < cannon.right) {
      player.x = cannon.right;
      player.vx = 0;
      player.hit.wall = true;
    } else if (prevBottom <= cannon.y && player.bottom > cannon.y && player.vy >= 0) {
      player.y = cannon.y - player.h * SUB;
      player.vy = 0;
      player.onGround = true;
      player.hit.ground = true;
      hit.ground = true;
    } else if (prevY >= cannon.bottom && player.y < cannon.bottom && player.vy < 0) {
      player.y = cannon.bottom;
      player.vy = 0;
      player.hit.ceiling = true;
      hit.ceiling = true;
    } else {
      const overlapLeft = player.right - cannon.x;
      const overlapRight = cannon.right - player.x;
      const overlapTop = player.bottom - cannon.y;
      const overlapBottom = cannon.bottom - player.y;
      const horizontalOverlap = Math.min(overlapLeft, overlapRight);
      const verticalOverlap = Math.min(overlapTop, overlapBottom);

      if (verticalOverlap < horizontalOverlap) {
        if (overlapTop < overlapBottom) {
          player.y = cannon.y - player.h * SUB;
          player.onGround = true;
          player.hit.ground = true;
          hit.ground = true;
        } else {
          player.y = cannon.bottom;
          player.hit.ceiling = true;
          hit.ceiling = true;
        }
        player.vy = 0;
      } else if (overlapLeft < overlapRight) {
        player.x = cannon.x - player.w * SUB;
        player.hit.wall = true;
        player.vx = 0;
      } else {
        player.x = cannon.right;
        player.hit.wall = true;
        player.vx = 0;
      }
    }
  }
  if (tryEnterPipe(state, buttons)) return;
  collectCoins(state);
  updateRedCoins(state);
  if (hit.ceiling) {
    const tyAbove = toTile(player.y) - 1;
    const txLeft = toTile(player.x);
    const txRight = toTile(player.right - 1);
    const txCenter = toTile(player.x + (player.w / 2) * SUB);

    let txBump = txCenter;
    
    if (!isSolid(map, txBump, tyAbove)) {
      if (isSolid(map, txLeft, tyAbove)) {
        txBump = txLeft;
      } else if (isSolid(map, txRight, tyAbove)) {
        txBump = txRight;
      }
    }

    const tileId = tileAt(map, txBump, tyAbove);

    if (tileId === Tile.question || tileId === Tile.brick_star) {
      map.tiles[tyAbove * map.width + txBump] = Tile.used;     
      addScore(state, SCORE.questionBlock);
      const newItemId = state.items.length;
      const itemX = txBump * 16 * SUB;
      const itemY = tyAbove * 16 * SUB;

      const kind: SlotItem = tileId === Tile.brick_star
        ? 'star'
        : plannedItem(state, txBump, tyAbove) ?? questionItem(state, txBump);
      if (kind === 'coin')
        {
          state.coins++;
          addScore(state, SCORE.coin);
          state.events.push({ type: "coinPop", tx: txBump, ty: tyAbove });
        }
      else state.items.push(new Item(newItemId, kind, itemX, itemY));
    }
    hitBlockAbove(state);
  }

  for (const item of state.items) {
    item.update(map);
    if (item.alive && !item.spawning && player.overlaps(item)) {
      item.alive = false;
      addScore(state, SCORE.powerupCollect);
      state.events.push({ type: "powerup" });
      const wasStar = player.powerState === 'star' && item.type !== 'star';
      if (wasStar) player.powerState = player.powerBeforeStar;
      if (SUIT_ITEMS.includes(item.type) && player.powerState === 'small') {
        player.powerState = 'big';
      } else if (item.type === 'mushroom') {
        if (player.powerState === 'small') {
          player.powerState = 'big';
        }
      } else if (item.type === 'flower') {
        player.powerState = 'fire';
      } else if (item.type === 'stopwatch') {
        state.freezeTimer = 300;
      } else if (item.type === 'star') {
        player.startStar(600);
      } else if (item.type === 'hammer_suit') {
        player.powerState = 'hammer_suit';
      } else if (item.type === 'leaf') {
        player.powerState = 'leaf';
      } else if (item.type === 'tanooki') {
        player.powerState = 'tanooki';
      } else if (item.type === 'frog') {
        player.powerState = 'frog';
      }
      if (wasStar) {
        player.powerBeforeStar = player.powerState;
        player.powerState = 'star';
      }
    }
  }

  state.standingPlatform = null;
  for (const platform of platforms) {
    const overlapsX = player.right > platform.x && player.x < platform.right;
    if (!overlapsX) continue;

    const tolerance = Math.max(8 * SUB, player.vy + Math.abs(platform.vy) + 2 * SUB);
    const wasAbove = prevBottom <= platform.y + tolerance;
    const isAtOrBelowTop = player.bottom >= platform.y;
    const notBelowBottom = player.bottom <= platform.bottom + 8 * SUB;

    if (player.vy >= 0 && wasAbove && isAtOrBelowTop && notBelowBottom) {
      player.y = platform.y - player.h * SUB;
      player.vy = 0;
      player.onGround = true;
      player.hit.ground = true;
      hit.ground = true;
      state.standingPlatform = platform;
      break;
    }
  }

  if(state.freezeTimer > 0){
    state.freezeTimer--;
  }

  for (const enemy of state.enemies) {
    if(state.freezeTimer === 0){
      let buttons = enemyButtons[enemy.id] ?? enemy.decide(map, player);
      if (enemy.turnAwayFromLava(map)) {
        buttons &= ~(Button.left | Button.right);
        buttons |= enemy.dir < 0 ? Button.left : Button.right;
      }
      enemy.update(buttons, map, player);
    }
  }
  if (state.freezeTimer === 0) {
    for (const cannon of state.enemies) {
      if (cannon instanceof BulletBillCannon) {
        const bill = cannon.takeShot(state.nextEnemyId);
        if (bill) {
          state.nextEnemyId++;
          state.enemies.push(bill);
        }
      } else if (cannon instanceof ParaGoombaBrown) {
        const mini = cannon.takeMiniGoomba(state.nextEnemyId);
        if (mini) {
          state.nextEnemyId++;
          state.enemies.push(mini);
        }
      }
    }
  }

  if ((player as any).spinTimer > 0) {
    (player as any).spinTimer--;
  }

  if (player.wantsShoot) {
    if(player.form === 'leaf' || player.form === 'tanooki'){
      if (!(player as any).spinTimer) {
        (player as any).spinTimer = 16;
      }

      const tailW = 16 * SUB;
      const tailX = player.facing > 0 ? player.right : player.x - tailW;
      
      for (const enemy of state.enemies) {
        if (!enemy.alive) continue;
        const hitX = enemy.x < tailX + tailW && enemy.right > tailX;
        const hitY = enemy.y < player.bottom && enemy.bottom > player.y;
        if (hitX && hitY) {
          enemy.alive = false;
          rewardEnemyKill(state, enemy);
        }
      }
    } else{
      const type = player.form === 'hammer_suit' ? 'hammer' : 'fireball';
      const cfg = PROJECTILES[type];
      if (state.projectiles.filter((p) => p.alive && p.type === type).length < cfg.maxAlive) {
        const x = player.facing > 0 ? player.right : player.x - cfg.w * SUB;
        state.projectiles.push(new Projectile(type, x, player.y + 8 * SUB, player.facing));
      }
    }
  }
  for (const p of state.projectiles) {
    p.update(map);
    if (!p.alive) continue;
    const cfg = PROJECTILES[p.type];
    for (const enemy of state.enemies) {
      if (!enemy.alive || !p.overlaps(enemy)) continue;
      if (!cfg.immune.includes(enemy.type))
        { 
          enemy.alive = false;
          rewardEnemyKill(state, enemy);
        }
      if (!cfg.pierce) {
        p.alive = false;
        break;
      }
    }
  }
  state.projectiles = state.projectiles.filter((p) => p.alive);

  for (const enemy of state.enemies) {
    if (!enemy.alive || enemy.actionState !== 'shell_sliding') continue;

    for (const other of state.enemies) {
      if (enemy !== other && other.alive && enemy.overlaps(other)) {
        other.alive = false;
        rewardEnemyKill(state, other);
      }
    }
  }

  if (player.alive) {
    for (const enemy of state.enemies) {
      if (!enemy.alive) continue;

      if (enemy instanceof HammerBro){
        for (const hammer of enemy.hammers) {
          if (!hammer.alive) continue;

          const overlaps =
            hammer.x < player.x + player.w * SUB &&
            hammer.x + HammerBro.HAMMER_WIDTH > player.x &&
            hammer.y < player.y + player.h * SUB &&
            hammer.y + HammerBro.HAMMER_HEIGHT > player.y;

          if (overlaps) {
            if (player.powerState === 'star') {
              enemy.alive = false;
              rewardEnemyKill(state, enemy);
            } else {
              damagePlayer(state);
            }
            hammer.alive = false;
            break;
          }
        }
      }

      if (enemy instanceof VenusFireTrap){
        const fbW = VenusFireTrap.FIREBALL_SIZE * SUB;
        const fbH = VenusFireTrap.FIREBALL_SIZE * SUB;

        for (const fb of enemy.fireballs) {

          if (!fb.alive) continue;
          
          const overlaps =
            fb.x < player.right &&
            fb.x + fbW > player.x &&
            fb.y < player.bottom &&
            fb.y + fbH > player.y;
          
          if (overlaps) {
            fb.alive = false;
          
          if (player.powerState !== 'star' && !player.fireproof) {
            damagePlayer(state)
          }
          break;
          }
        }
      }


      if (!player.alive) break;
    }
  }

  const stompCandidates = new Set(
    state.enemies.filter(
      (enemy) =>
        enemy.alive &&
        enemy.stompable &&
        player.overlaps(enemy) &&
        player.vy > 0 &&
        prevBottom <= enemy.y + RULES.stompTolerancePx * SUB,
    ),
  );

  for (const enemy of state.enemies) {
    if (
      !enemy.alive ||
      enemy instanceof BulletBillCannon ||
      (enemy instanceof Goomba && enemy.squashTimer > 0 && !stompCandidates.has(enemy)) ||
      !player.overlaps(enemy)
    ) continue;
    const fromAbove = stompCandidates.has(enemy);
    if (fromAbove && enemy.stompable) {
      const wasWingedKoopa = enemy instanceof KoopaParaTroopa && enemy.hasWings;
      const shouldBounce = enemy.onStomp(player.x);
      rewardEnemyKill(state, enemy);
      if (shouldBounce) {
        if (wasWingedKoopa) {
          player.y = enemy.y - player.h * SUB;
          player.onGround = false;
          player.hit.ground = false;
        }
        player.vy = -PLAYER.stompBounce;
      }
    } else {
      if (enemy.actionState === 'shell_idle') {
        enemy.onStomp(player.x);
      } else {
        const isShellMovingAway = enemy.actionState === 'shell_sliding' && ((player.x <= enemy.x && enemy.dir === 1) || (player.x >= enemy.x && enemy.dir === -1));
        if (!isShellMovingAway) {
          if (player.powerState === 'star') {
            enemy.alive = false;
            rewardEnemyKill(state, enemy);
          } else {
            damagePlayer(state);
            if (enemy instanceof MiniGoomba) {
              enemy.alive = false;
            }
          }
        }
      }
    }
  }

  if (player.y > map.height * TILE_SUB) player.alive = false; 
  if (touching(map, player, isDeadly)) player.alive = false; // lava kills, also big Mario and star
  if (playerWasAlive && !player.alive) state.events.push({ type: "death" });
  if (!player.alive) state.status = "dead";
  if (
    player.alive &&
    state.area === "overworld" &&
    (touching(map, player, isGoal) || player.right >= map.width * TILE_SUB)
  ) {
    state.status = "won";
    state.events.push({ type: "levelComplete" });
  }
}
