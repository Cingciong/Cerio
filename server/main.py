"""Game server. Receives GameFrame, answers ServerReply.

Run: python -m uvicorn main:app --port 8000   (from server/)

  GET  /health   -> {"ok": true}
  WS   /ws       <- GameFrame (JSON) every frame
                 -> ServerReply (JSON)
"""

import math
import numpy as np
import torch
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from frame import GameFrame, ServerReply
from game_config import Buttons
from rl import PlayerRLModel, RLTrainer

app = FastAPI()

ENEMY_RL_ENABLED = True
PLAYER_WEIGHTS_PATH = "ppo_model_weights.pth"

ACTION_MAP = [
    0,
    Buttons.press("right", "run"),
    Buttons.press("right", "run", "jump"),
    Buttons.press("jump"),
    Buttons.press("left", "run"),
    Buttons.press("left", "run", "jump"),
]

ENTITY_IDS: dict[str, int] = {}


def get_entity_id(name: str) -> int:
    """Map an entity type name to a consistent integer embedding index (1..31)."""
    if name not in ENTITY_IDS:
        ENTITY_IDS[name] = len(ENTITY_IDS) + 1
    return min(ENTITY_IDS[name], 31)


def frame_to_obs_dict(frame: GameFrame) -> dict[str, torch.Tensor]:
    """Convert an incoming GameFrame into batched tensor observations for PlayerRLModel."""
    W, H, BEHIND, MAX_ENEMIES = 32, 15, 8, 16
    TILE_PX = 16.0

    cx = frame.player.x + frame.player.w / 2.0
    cy = frame.player.y + frame.player.h / 2.0
    target_left = int(math.floor(cx / TILE_PX)) - BEHIND

    tiles = np.zeros((H, W), dtype=np.int64)
    if frame.view and frame.view.tiles:
        raw = np.array(frame.view.tiles, dtype=np.int64).reshape(frame.view.height, frame.view.width)
        vh = min(frame.view.height, H)
        offset_x = target_left - frame.view.left
        last_valid_col = None

        for tx in range(W):
            src_x = tx + offset_x
            if 0 <= src_x < frame.view.width:
                col = np.clip(raw[:vh, src_x], 0, 31)
                tiles[:vh, tx] = col
                last_valid_col = col
            elif last_valid_col is not None:
                tiles[13:vh, tx] = last_valid_col[13:vh]

    ents = np.zeros((H, W), dtype=np.int64)
    etype = np.zeros((MAX_ENEMIES,), dtype=np.int64)
    en = np.zeros((MAX_ENEMIES, 5), dtype=np.float32)

    slot = 0
    for enemy in frame.enemies:
        if not enemy.alive:
            continue
        eid = get_entity_id(enemy.type)
        ex = enemy.x + enemy.w / 2.0
        ey = enemy.y + enemy.h / 2.0
        gx = int(math.floor(ex / TILE_PX)) - target_left
        gy = int(math.floor(ey / TILE_PX))

        if 0 <= gx < W:
            if 0 <= gy < H:
                ents[gy, gx] = eid
            if slot < MAX_ENEMIES:
                etype[slot] = eid
                en[slot, 0] = (ex - cx) / TILE_PX / 16.0
                en[slot, 1] = (ey - cy) / TILE_PX / 8.0
                en[slot, 2] = enemy.vx / 4.0
                en[slot, 3] = enemy.vy / 4.0
                en[slot, 4] = 1.0
                slot += 1

    sc = np.zeros((15,), dtype=np.float32)
    sc[0] = frame.player.vx / 4.0
    sc[1] = frame.player.vy / 4.0
    sc[2] = 1.0 if frame.player.onGround else 0.0
    sc[3] = ((cx % TILE_PX) + TILE_PX) % TILE_PX / TILE_PX
    sc[4] = ((cy % TILE_PX) + TILE_PX) % TILE_PX / TILE_PX
    if frame.player.h > 16:
        sc[6] = 1.0
    else:
        sc[5] = 1.0
    sc[14] = 0.0 if frame.level == "overworld" else 1.0

    return {
        "tiles": torch.from_numpy(tiles).unsqueeze(0),
        "ents": torch.from_numpy(ents).unsqueeze(0),
        "etype": torch.from_numpy(etype).unsqueeze(0),
        "en": torch.from_numpy(en).unsqueeze(0),
        "sc": torch.from_numpy(sc).unsqueeze(0),
    }


player_agent = PlayerRLModel(
    num_actions=len(ACTION_MAP),
    weights_path=PLAYER_WEIGHTS_PATH,
    load_if_exists=True,
)
player_agent.policy.eval()
print(f"Loaded PPO player model from {PLAYER_WEIGHTS_PATH}", flush=True)


@app.get("/health")
def health() -> dict:
    """Return server health status."""
    return {"ok": True}


@app.websocket("/ws")
async def ws(socket: WebSocket) -> None:
    """Handle real-time WebSocket game loop, computing player and enemy actions per frame."""
    await socket.accept()
    print("client connected", flush=True)

    rl_trainer = RLTrainer(online_train_enemies=True) if ENEMY_RL_ENABLED else None
    last_decision_bucket = -1
    cached_player_btn = 0
    cached_action_idx = 0

    try:
        while True:
            frame = GameFrame.from_dict(await socket.receive_json())

            player_btn = None
            if frame.status == "playing":
                bucket = frame.frame // 8
                if bucket != last_decision_bucket:
                    last_decision_bucket = bucket
                    obs = frame_to_obs_dict(frame)
                    with torch.no_grad():
                        action_idx, _, _ = player_agent.policy.act(obs, deterministic=True)
                    cached_action_idx = int(action_idx)
                    cached_player_btn = ACTION_MAP[cached_action_idx]
                    print(
                        f"frame={frame.frame} x={frame.player.x:.1f} vx={frame.player.vx:.2f} "
                        f"vy={frame.player.vy:.2f} ground={frame.player.onGround} "
                        f"view=({frame.view.left},{frame.view.width}x{frame.view.height}) act={cached_action_idx}",
                        flush=True,
                    )
                player_btn = cached_player_btn
            else:
                last_decision_bucket = -1

            enemy_buttons = rl_trainer.decide(frame).enemies if rl_trainer else {}
            reply = ServerReply(frame=frame.frame, player=player_btn, enemies=enemy_buttons)
            await socket.send_json(reply.to_dict())
    except WebSocketDisconnect:
        if rl_trainer and rl_trainer.enemy_model.weights_path:
            torch.save(
                rl_trainer.enemy_model.q_network.state_dict(),
                rl_trainer.enemy_model.weights_path,
            )
        print("client disconnected", flush=True)