# Evaluates a PPO player model on unseen levels.
import sys
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import torch

from rl import PlayerRLModel
from rl_train import ACTION_MAP, extract_batch_state

CURRENT_DIR = Path(__file__).resolve().parent
ROOT_DIR = CURRENT_DIR.parent
BOT_EVO_DIR = ROOT_DIR / "bot-evo"
sys.path.append(str(BOT_EVO_DIR))
from evo.pool import WorkerPool


def evaluate_model(weights_path="ppo_model_p1_best.pth", num_levels=20, action_repeat=2):
    """Evaluate a trained PPO player model deterministically on unseen levels and save a progress heatmap."""
    agent = PlayerRLModel(num_actions=len(ACTION_MAP))
    agent.policy.load_state_dict(torch.load(weights_path, map_location="cpu"))
    agent.policy.eval()

    pool = WorkerPool(workers=1)
    rng = np.random.default_rng(42)
    seeds = rng.integers(900000, 910000, size=num_levels).tolist()

    print(f"Testing on {num_levels} unseen levels (seeds: {seeds})...")

    wins = 0
    progresses = []

    for i, seed in enumerate(seeds):
        status, rec = pool.reset(seed=int(seed), length=120, level_type="normal", n=1)

        while not status.all():
            state_batch = extract_batch_state(rec)
            with torch.no_grad():
                action_idx, _, _ = agent.policy.act(state_batch, deterministic=True)

            buttons = ACTION_MAP[int(action_idx)]

            for _ in range(action_repeat):
                status, rec = pool.step(np.array([buttons], dtype=np.uint8))
                if status.all():
                    break

        stats = pool.results()

        max_right = stats[0, 0]
        map_width = max(stats[0, 1], 1.0)
        prog_pct = int(min(100.0, max(0.0, (max_right / map_width) * 100)))
        progresses.append(prog_pct)

        outcome = int(stats[0, 5])
        won = (outcome == 2)
        wins += 1 if won else 0
        print(f"Level {i+1} (Seed {seed}): {'Won' if won else 'Lost'} ({prog_pct}%) | status={status[0]}, x={max_right:.1f}/{map_width:.1f}")

    winrate = (wins / num_levels) * 100
    print(f"\nWinrate: {winrate:.1f}% ({wins}/{num_levels})")
    print(f"Average progress: {np.mean(progresses):.1f}%")

    if winrate >= 70:
        print("Reached expected values")
    else:
        print("Didn't reach expected values")

    pool.close()

    fig, ax = plt.subplots(figsize=(max(8, num_levels * 0.7), 3))
    data = np.array([progresses])
    cax = ax.imshow(data, cmap="Blues", vmin=0, vmax=100, aspect="auto")

    ax.set_xticks(np.arange(num_levels))
    ax.set_xticklabels(seeds, rotation=90)
    ax.set_yticks([0])
    ax.set_yticklabels(["RL"])
    ax.set_title("Progress on each map (level seed)", loc="left")

    for j in range(num_levels):
        val = progresses[j]
        color = "white" if val > 60 else "black"
        ax.text(j, 0, str(val), ha="center", va="center", color=color, fontsize=10)

    cbar = fig.colorbar(cax, ax=ax, fraction=0.02, pad=0.02)
    cbar.set_label("progress %")
    plt.tight_layout()
    plt.savefig("progress_heatmap.png", dpi=150)


if __name__ == "__main__":
    evaluate_model()