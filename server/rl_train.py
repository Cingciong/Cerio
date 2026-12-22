# PPO training of the player on generated levels.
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


def train():
    """Train the PPO player agent across parallel WorkerPool environments on length-120 levels."""
    NUM_ENVS = 8
    TOTAL_UPDATES = 10000
    ROLLOUT_STEPS = 256
    ACTION_REPEAT = 2
    SEED_POOL_SIZE = 100
    LEVEL_LENGTH = 120

    torch.set_num_threads(4)

    pool = WorkerPool(workers=NUM_ENVS)
    agent = PlayerRLModel(
        num_actions=len(ACTION_MAP),
        lr=3e-4,
        gamma=0.99,
        gae_lambda=0.955,
        clip_eps=0.2,
        ppo_epochs=4,
        batch_size=256,
        value_coef=0.5,
        entropy_coef=0.02,
        weights_path="ppo_model_weights.pth",
        load_if_exists=False,
    )

    recent_rewards = []
    recent_dists = []
    recent_wins = []
    episode_count = 0

    status, rec = pool.reset(
        seed=random.randint(0, SEED_POOL_SIZE - 1),
        length=LEVEL_LENGTH,
        level_type="normal",
        n=NUM_ENVS
    )
    state = extract_batch_state(rec)

    ep_rewards = np.zeros(NUM_ENVS, dtype=np.float32)
    max_x_reached = np.zeros(NUM_ENVS, dtype=np.float32)
    env_dead = np.zeros(NUM_ENVS, dtype=bool)

    for update in range(1, TOTAL_UPDATES + 1):
        agent.policy.eval()

        env_buffers = [
            {"states": [], "actions": [], "log_probs": [], "rewards": [], "dones": [], "values": []}
            for _ in range(NUM_ENVS)
        ]

        for _ in range(ROLLOUT_STEPS):
            with torch.no_grad():
                actions, log_probs, values = agent.policy.act(state, deterministic=False)

            actions_np = actions.numpy() if torch.is_tensor(actions) else np.array([actions])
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

                step_rewards[active_mask] += progress_gain[active_mask] * 0.01 - 0.005

                newly_done = (status != 0) & active_mask
                won_now = newly_done & (outcomes == 2)
                died_now = newly_done & (outcomes == 1)
                stall_now = newly_done & (outcomes == 0)

                step_rewards[won_now] += 10.0
                step_rewards[died_now] -= 2.0
                step_rewards[stall_now] -= 2.5

                just_finished |= newly_done

                if (env_dead | just_finished).all():
                    break

            ep_rewards += step_rewards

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
                    outcome = int(final_stats[i, 5])
                    recent_rewards.append(float(ep_rewards[i]))
                    recent_dists.append(float(max_x_reached[i]))
                    recent_wins.append(1.0 if outcome == 2 else 0.0)
                    ep_rewards[i] = 0.0
                    max_x_reached[i] = 0.0
                    episode_count += 1

                env_dead |= just_finished

                if env_dead.all():
                    status, next_rec = pool.reset(
                        seed=random.randint(0, SEED_POOL_SIZE - 1),
                        length=LEVEL_LENGTH,
                        level_type="normal",
                        n=NUM_ENVS
                    )
                    env_dead.fill(False)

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

        if update % 10 == 0 and len(recent_rewards) > 0:
            avg_r = np.mean(recent_rewards[-100:])
            avg_d = np.mean(recent_dists[-100:])
            max_d = np.max(recent_dists[-100:])
            wr = np.mean(recent_wins[-100:]) * 100.0
            print(
                f"Update {update:5d} | Episodes: {episode_count:5d} | Loss: {loss:6.3f} | "
                f"WR: {wr:5.1f}% | Avg Reward: {avg_r:6.2f} | Avg Dist: {avg_d:5.1f} | Max Dist: {max_d:5.1f}"
            )

        if update % 50 == 0:
            torch.save(agent.policy.state_dict(), agent.weights_path)

    torch.save(agent.policy.state_dict(), agent.weights_path)
    print(f"Saved model to {agent.weights_path}")
    pool.close()


if __name__ == "__main__":
    train()