# Fine-tunes a trained PPO player model.
import shutil
import sys
import random
from pathlib import Path
import numpy as np
import torch

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
BOT_EVO_DIR = ROOT_DIR / "bot-evo"
sys.path.append(str(BOT_EVO_DIR))

from evo.pool import WorkerPool
from rl import PlayerRLModel
from game_config import Buttons

ACTION_MAP = [
    0,
    Buttons.press("right", "run"),
    Buttons.press("right", "run", "jump"),
    Buttons.press("jump"),
    Buttons.press("left", "run"),
    Buttons.press("left", "run", "jump"),
]


def actions_to_buttons_batch(action_indices: np.ndarray) -> np.ndarray:
    """Convert a batch of discrete action indices to uint8 controller button bitmasks."""
    return np.array([ACTION_MAP[idx] for idx in action_indices], dtype=np.uint8)


def extract_batch_state(rec):
    """Convert a structured worker observation record into a dictionary of PyTorch tensors."""
    t = lambda a, dt=torch.float32: torch.as_tensor(a, dtype=dt)
    return {
        'tiles': t(rec["tiles"], torch.long),
        'ents': t(rec["ents"], torch.long),
        'etype': t(rec["etype"], torch.long),
        'en': t(rec["en"]),
        'sc': t(rec["sc"])
    }


def set_backbone_frozen(policy, frozen: bool):
    """Freeze or unfreeze embeddings and convolutional layers so only decision layers train."""
    for name, param in policy.named_parameters():
        if any(prefix in name for prefix in ["tile_emb", "ent_emb", "conv1", "conv2"]):
            param.requires_grad = not frozen


def evaluate_deterministic(agent, eval_pool, val_seeds, length=120, action_repeat=2):
    """Evaluate the agent deterministically across validation seeds and return win rate, stall rate, and mean progress."""
    agent.policy.eval()
    wins = 0
    stalls = 0
    progs = []
    for seed in val_seeds:
        status, rec = eval_pool.reset(seed=int(seed), length=int(length), level_type="normal", n=1)
        while not status.all():
            sb = extract_batch_state(rec)
            with torch.no_grad():
                act_idx, _, _ = agent.policy.act(sb, deterministic=True)
            btn = ACTION_MAP[int(act_idx)]
            for _ in range(action_repeat):
                status, rec = eval_pool.step(np.array([btn], dtype=np.uint8))
                if status.all():
                    break
        stats = eval_pool.results()
        max_r = float(stats[0, 0])
        map_w = max(float(stats[0, 1]), 1.0)
        outcome = int(stats[0, 5])
        progs.append(min(100.0, (max_r / map_w) * 100.0))
        if outcome == 2:
            wins += 1
        elif outcome == 0:
            stalls += 1

    n = len(val_seeds)
    return (wins / n) * 100.0, (stalls / n) * 100.0, float(np.mean(progs))


def finetune():
    """Fine-tune the PPO player agent on length-120 levels with a deterministic/stochastic worker mix and stall penalties."""
    NUM_ENVS = 8
    TOTAL_UPDATES = 3000
    ROLLOUT_STEPS = 256
    ACTION_REPEAT = 2

    LEVEL_LENGTH = 120
    START_SEEDS = 200
    MAX_SEEDS = 3000

    BASE_WEIGHTS = "ppo_model_weights.pth"
    BACKUP_WEIGHTS = "ppo_model_weights_before_ft.pth"
    BEST_WEIGHTS = "ppo_model_best.pth"

    if Path(BASE_WEIGHTS).exists():
        shutil.copy2(BASE_WEIGHTS, BACKUP_WEIGHTS)
        print(f"Saved backup of base weights: {BACKUP_WEIGHTS}")
    elif Path(BACKUP_WEIGHTS).exists():
        shutil.copy2(BACKUP_WEIGHTS, BASE_WEIGHTS)
        print(f"Loaded base weights from: {BACKUP_WEIGHTS}")
    else:
        raise FileNotFoundError(f"Missing file {BASE_WEIGHTS}!")

    torch.set_num_threads(4)

    pool = WorkerPool(workers=NUM_ENVS)
    eval_pool = WorkerPool(workers=1)

    val_rng = np.random.default_rng(777)
    val_seeds_120 = val_rng.integers(500000, 600000, size=30).tolist()

    agent = PlayerRLModel(
        num_actions=len(ACTION_MAP),
        lr=3e-5,
        gamma=0.99,
        gae_lambda=0.95,
        clip_eps=0.1,
        ppo_epochs=3,
        batch_size=256,
        value_coef=0.3,
        entropy_coef=0.008,
        weights_path=BASE_WEIGHTS,
        load_if_exists=True,
    )

    set_backbone_frozen(agent.policy, frozen=True)

    best_wr, best_st, best_prog = evaluate_deterministic(agent, eval_pool, val_seeds_120, length=LEVEL_LENGTH)
    best_score = best_wr * 2.0 + best_prog - best_st * 2.0
    torch.save(agent.policy.state_dict(), BEST_WEIGHTS)
    print(f"Start FT (Len=120) | Det Val WR: {best_wr:5.1f}% | Stall: {best_st:4.1f}% | Prog: {best_prog:5.1f}%")

    recent_prog_pct = []
    recent_wins = []
    recent_stalls = []

    current_seed_pool = START_SEEDS

    status, rec = pool.reset(
        seed=random.randint(0, current_seed_pool - 1),
        length=LEVEL_LENGTH,
        level_type="normal",
        n=NUM_ENVS
    )
    state = extract_batch_state(rec)

    max_x_reached = np.zeros(NUM_ENVS, dtype=np.float32)
    stall_steps = np.zeros(NUM_ENVS, dtype=np.int32)
    env_dead = np.zeros(NUM_ENVS, dtype=bool)

    det_mask = torch.tensor([True, True, True, True, True, True, False, False])

    for update in range(1, TOTAL_UPDATES + 1):
        p = update / TOTAL_UPDATES
        current_seed_pool = int(START_SEEDS + (MAX_SEEDS - START_SEEDS) * p)
        current_lr = 3e-5 * (1.0 - 0.6 * p)
        agent.entropy_coef = 0.009 * (1.0 - 0.5 * p)

        for param_group in agent.optimizer.param_groups:
            param_group["lr"] = current_lr

        agent.policy.eval()

        env_buffers = [
            {"states": [], "actions": [], "log_probs": [], "rewards": [], "dones": [], "values": []}
            for _ in range(NUM_ENVS)
        ]

        for _ in range(ROLLOUT_STEPS):
            with torch.no_grad():
                logits, values = agent.policy(state)
                dist = torch.distributions.Categorical(logits=logits)
                act_stoch = dist.sample()
                act_det = torch.argmax(logits, dim=-1)

                actions = torch.where(det_mask, act_det, act_stoch)
                log_probs = dist.log_prob(actions)

            actions_np = actions.numpy()
            buttons_batch = actions_to_buttons_batch(actions_np)
            buttons_batch[env_dead] = 0

            step_rewards = np.zeros(NUM_ENVS, dtype=np.float32)
            just_finished = np.zeros(NUM_ENVS, dtype=bool)

            for _ in range(ACTION_REPEAT):
                status, next_rec = pool.step(buttons_batch)
                stats_now = pool.results()
                curr_x = stats_now[:, 0].astype(np.float32)
                outcomes = stats_now[:, 5].astype(np.int32)

                active_mask = (~env_dead) & (~just_finished)

                progress_gain = np.maximum(0.0, curr_x - max_x_reached)
                max_x_reached[active_mask] = np.maximum(max_x_reached[active_mask], curr_x[active_mask])

                made_progress = (progress_gain > 0.5) & active_mask
                stalled_now = (progress_gain <= 0.5) & active_mask
                stall_steps[made_progress] = 0
                stall_steps[stalled_now] += 1

                step_rewards[active_mask] += progress_gain[active_mask] * 0.01 - 0.004

                blocked_mask = (stall_steps > 10) & active_mask
                step_rewards[blocked_mask] -= 0.025

                newly_done = (status != 0) & active_mask
                won_now = newly_done & (outcomes == 2)
                died_now = newly_done & (outcomes == 1)
                stall_timeout_now = newly_done & (outcomes == 0)

                step_rewards[won_now] += 10.0
                step_rewards[died_now] -= 2.0
                step_rewards[stall_timeout_now] -= 5.0

                just_finished |= newly_done

                if (env_dead | just_finished).all():
                    break

            for i in range(NUM_ENVS):
                if env_dead[i]:
                    continue

                buf = env_buffers[i]
                buf["states"].append({k: v[i].clone() for k, v in state.items()})
                buf["actions"].append(int(actions_np[i]))
                buf["log_probs"].append(float(log_probs[i].item()))
                buf["rewards"].append(float(step_rewards[i]))
                buf["dones"].append(bool(just_finished[i]))
                buf["values"].append(float(values[i].item()))

            if just_finished.any():
                final_stats = pool.results()
                for i in np.where(just_finished)[0]:
                    map_w = max(float(final_stats[i, 1]), 1.0)
                    prog = min(100.0, (max_x_reached[i] / map_w) * 100.0)
                    outcome = int(final_stats[i, 5])

                    recent_prog_pct.append(prog)
                    recent_wins.append(1.0 if outcome == 2 else 0.0)
                    recent_stalls.append(1.0 if outcome == 0 else 0.0)

                    max_x_reached[i] = 0.0
                    stall_steps[i] = 0

                env_dead |= just_finished

                if env_dead.sum() >= 6:
                    status, next_rec = pool.reset(
                        seed=random.randint(0, current_seed_pool - 1),
                        length=LEVEL_LENGTH,
                        level_type="normal",
                        n=NUM_ENVS
                    )
                    env_dead.fill(False)
                    max_x_reached.fill(0.0)
                    stall_steps.fill(0)

            state = extract_batch_state(next_rec)

        with torch.no_grad():
            _, last_vals_tensor = agent.policy(state)
            last_vals = last_vals_tensor.numpy()
            last_vals[env_dead] = 0.0

        for i in range(NUM_ENVS):
            buf = env_buffers[i]
            if len(buf["rewards"]) > 0:
                agent.add_trajectory(
                    buf["states"],
                    buf["actions"],
                    buf["log_probs"],
                    buf["rewards"],
                    buf["dones"],
                    buf["values"],
                    last_value=float(last_vals[i]),
                )

        loss = agent.update()

        if update % 25 == 0 and len(recent_wins) >= 20:
            winrate = np.mean(recent_wins[-150:]) * 100.0
            stall_rate = np.mean(recent_stalls[-150:]) * 100.0
            avg_prog = np.mean(recent_prog_pct[-150:])

            print(
                f"[FT] {update:4d}/{TOTAL_UPDATES} | Seeds: {current_seed_pool:4d} | "
                f"Len: {LEVEL_LENGTH} | Train WR: {winrate:5.1f}% | Stall: {stall_rate:4.1f}% | "
                f"Prog: {avg_prog:5.1f}% | Loss: {loss:5.3f}"
            )

        if update % 100 == 0:
            val_wr, val_st, val_prog = evaluate_deterministic(agent, eval_pool, val_seeds_120, length=LEVEL_LENGTH)
            val_score = val_wr * 2.0 + val_prog - val_st * 2.0
            is_best = val_score >= best_score
            if is_best:
                best_score = val_score
                best_wr = val_wr
                best_st = val_st
                best_prog = val_prog
                torch.save(agent.policy.state_dict(), BEST_WEIGHTS)
            print(
                f"   >>> VAL (Len=120, det=True) | WR: {val_wr:5.1f}% | Stall: {val_st:4.1f}% | "
                f"Prog: {val_prog:5.1f}% {'[NEW BEST!]' if is_best else f'(Best: {best_wr:.1f}%)'}"
            )

    if Path(BEST_WEIGHTS).exists():
        shutil.copy2(BEST_WEIGHTS, BASE_WEIGHTS)
        print(
            f"\nFinished! Saved best model for Len=120 "
            f"(Val WR: {best_wr:.1f}%, Stall: {best_st:.1f}%, Prog: {best_prog:.1f}%) to {BASE_WEIGHTS}."
        )
    pool.close()
    eval_pool.close()


if __name__ == "__main__":
    finetune()