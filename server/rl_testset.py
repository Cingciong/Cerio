"""PPO (rl.py, rl_train.py - unchanged) trained on the 10 test levels of bot-evo/testset.json, to compare with the
evolution bots, the planner and the human (bot-evo/requirements.py).

    python server/rl_testset.py --minutes 40

The observation is adapted to the network of rl.py: first 15 scalars, tile / entity ids above 31 seen as 31.
Every --eval-every minutes the policy plays the 10 levels deterministically; the best one (wins, then progress) is
saved to server/ppo_testset_best.pth and its replay to bot-evo/runs/rl_ppo/best_val_replay.json (?watch=rl_ppo&gen=val).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.append(str(ROOT / "bot-evo"))
sys.path.append(str(HERE))

from evo.pool import WorkerPool  # noqa: E402
from rl import PlayerRLModel  # noqa: E402
from rl_train import ACTION_MAP  # noqa: E402

ACTION_REPEAT = 2  # decisions (4 frames each) one action is held, as in rl_train.py
OUT = ROOT / "bot-evo" / "runs" / "rl_ppo"


def state_of(rec) -> dict:
    t = lambda a, dt=torch.float32: torch.as_tensor(np.ascontiguousarray(a), dtype=dt)
    return {"tiles": t(np.minimum(rec["tiles"], 31), torch.long), "ents": t(np.minimum(rec["ents"], 31), torch.long),
            "etype": t(np.minimum(rec["etype"], 31), torch.long), "en": t(rec["en"]), "sc": t(rec["sc"][:, :15])}


def evaluate(agent, seeds, length, limits) -> dict:
    """Deterministic run on every level: won, progress, frames, buttons per decision (bot-evo replay)."""
    pool = WorkerPool(1)
    levels = []
    try:
        for seed in seeds:
            status, rec = pool.reset(seed, length, "normal", 1, limits)
            actions = []
            while not status.all():
                with torch.no_grad():
                    a, _, _ = agent.policy.act(state_of(rec), deterministic=True)
                b = ACTION_MAP[int(a)]
                for _ in range(ACTION_REPEAT):
                    actions.append(b)
                    status, rec = pool.step(np.array([b], dtype=np.uint8))
                    if status.all():
                        break
            s = pool.results()[0]
            levels.append({"seed": seed, "length": length, "type": "normal", "won": bool(s[3]), "progress": float(min(1, s[0] / max(s[1], 1))),
                           "coins": int(s[2]), "frames": int(s[4]), "actions": actions})
    finally:
        pool.close()
    return {"wins": sum(l["won"] for l in levels), "progress": float(np.mean([l["progress"] for l in levels])), "levels": levels}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--eval-every", type=float, default=4)
    ap.add_argument("--envs", type=int, default=8)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--resume", action="store_true", help="start from server/ppo_testset_best.pth and keep its score as the best")
    ap.add_argument("--target-wins", type=int, default=11, help="stop once validation wins this many levels")
    args = ap.parse_args()
    test = json.loads((ROOT / "bot-evo" / "testset.json").read_text(encoding="utf8"))
    seeds, length = test["seeds"], test["length"]
    limits = {"stallDecisions": 150, "maxDecisions": length * 8}
    OUT.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)

    agent = PlayerRLModel(num_actions=len(ACTION_MAP), lr=args.lr, gamma=0.99, gae_lambda=0.955, clip_eps=0.2, ppo_epochs=4, batch_size=256,
                          value_coef=0.5, entropy_coef=0.02, weights_path=str(HERE / "ppo_testset.pth"), load_if_exists=False)
    best_key = -1.0
    if args.resume:
        agent.policy.load_state_dict(torch.load(HERE / "ppo_testset_best.pth"))
        best_key = json.loads((OUT / "best_val_replay.json").read_text(encoding="utf8"))["score"]
    pool = WorkerPool(args.workers)
    n = args.envs
    status, rec = pool.reset(random.choice(seeds), length, "normal", n, limits)
    state = state_of(rec)
    best_x, dead = np.zeros(n, np.float32), np.zeros(n, bool)
    started = last_eval = time.time()
    update, episodes, recent = 0, 0, []
    log = open(OUT / "train.log", "a", encoding="utf8")

    def say(msg: str) -> None:
        print(msg, flush=True)
        log.write(msg + "\n")
        log.flush()

    say(f"PPO on {len(seeds)} test levels, {n} envs, {args.minutes} min")
    while time.time() - started < args.minutes * 60:
        update += 1
        bufs = [{"states": [], "actions": [], "log_probs": [], "rewards": [], "dones": [], "values": []} for _ in range(n)]
        for _ in range(256):
            with torch.no_grad():
                acts, logp, vals = agent.policy.act(state, deterministic=False)
            acts = acts.numpy()
            buttons = np.array([ACTION_MAP[a] for a in acts], dtype=np.uint8)
            buttons[dead] = 0
            reward, finished = np.zeros(n, np.float32), np.zeros(n, bool)
            for _ in range(ACTION_REPEAT):  # reward as in rl_train.py
                status, nxt = pool.step(buttons)
                st = pool.results()
                x, outcome = st[:, 0], st[:, 5].astype(int)
                active = ~dead & ~finished
                reward[active] += np.maximum(0, x - best_x)[active] * 0.01 - 0.005
                best_x[active] = np.maximum(best_x[active], x[active])
                done = (status != 0) & active
                reward[done & (outcome == 2)] += 10.0
                reward[done & (outcome == 1)] -= 2.0
                reward[done & (outcome == 0)] -= 2.5
                finished |= done
                if (dead | finished).all():
                    break
            for i in np.where(~dead)[0]:
                b = bufs[i]
                b["states"].append({k: v[i].clone() for k, v in state.items()})
                b["actions"].append(int(acts[i]))
                b["log_probs"].append(float(logp[i]))
                b["rewards"].append(float(reward[i]))
                b["dones"].append(bool(finished[i]))
                b["values"].append(float(vals[i]))
            if finished.any():
                st = pool.results()
                for i in np.where(finished)[0]:
                    recent.append(float(st[i, 5] == 2))
                    episodes += 1
                    best_x[i] = 0
                dead |= finished
                if dead.all():
                    status, nxt = pool.reset(random.choice(seeds), length, "normal", n, limits)
                    dead[:] = False
            state = state_of(nxt)
        with torch.no_grad():
            _, last = agent.policy(state)
        last = last.numpy()
        last[dead] = 0
        for i, b in enumerate(bufs):
            if b["rewards"]:
                agent.add_trajectory(b["states"], b["actions"], b["log_probs"], b["rewards"], b["dones"], b["values"], last_value=float(last[i]))
        loss = agent.update()
        if update % 10 == 0:
            say(f"update {update:4d}  episodes {episodes:5d}  loss {loss:6.3f}  train wins {np.mean(recent[-100:]) * 100 if recent else 0:5.1f}%  {(time.time() - started) / 60:.1f} min")
        if time.time() - last_eval >= args.eval_every * 60:
            last_eval = time.time()
            ev = evaluate(agent, seeds, length, limits)
            say(f"      validation: wins {ev['wins']}/{len(seeds)}  progress {ev['progress']:.2f}")
            key = ev["wins"] * 10 + ev["progress"]
            if key > best_key:
                best_key = key
                torch.save(agent.policy.state_dict(), HERE / "ppo_testset_best.pth")
                (OUT / "best_val_replay.json").write_text(json.dumps({"run": "rl_ppo", "gen": update, "score": key, "repeat": 4, "levels": ev["levels"]}), encoding="utf8")
            if ev["wins"] >= args.target_wins:
                say("      target reached")
                break
    pool.close()
    if best_key >= args.target_wins * 10:
        return
    ev = evaluate(agent, seeds, length, limits)
    say(f"      final: wins {ev['wins']}/{len(seeds)}  progress {ev['progress']:.2f}")
    if ev["wins"] * 10 + ev["progress"] > best_key:
        torch.save(agent.policy.state_dict(), HERE / "ppo_testset_best.pth")
        (OUT / "best_val_replay.json").write_text(json.dumps({"run": "rl_ppo", "gen": update, "score": ev["wins"] * 10 + ev["progress"], "repeat": 4, "levels": ev["levels"]}), encoding="utf8")


if __name__ == "__main__":
    main()
