"""Behavioural cloning: teach the bot-evo network to press what the planner (teacher.ts) pressed.
The result is a starting genome for evolution:  train.py --run <name> --init bot-evo/runs/<name>/bc.pt

    python bot-evo/bc.py --run bc_1 --data bot-evo/runs/teacher/*.bin --epochs 6

The network size comes from bot-evo/defaults.json (section "network"). At the end the copied network plays the 20
validation levels, the same ones training validates on, so its score can be compared with trained models.
"""

from __future__ import annotations

import argparse
import glob
import json
import time

import numpy as np
import torch

from evo import config, fitness, net
from evo import layout as L
from evo.evaluate import evaluate
from evo.layout import ROOT, Arch
from evo.pool import WorkerPool

SAMPLE = np.dtype([("obs", L.OBS_DTYPE), ("buttons", "u1")])
VALIDATION_SEEDS = list(range(900_000, 900_020))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--data", nargs="+", required=True, help="files written by teacher.ts")
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--length", type=int, default=300, help="length of the validation levels")
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    run_dir = ROOT / "bot-evo" / "runs" / args.run
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = config.load(run_dir)
    config.save(run_dir, cfg)
    arch = Arch.from_cfg(cfg["network"])
    fitness.configure(cfg["score"])

    files = [f for pattern in args.data for f in glob.glob(pattern)]
    data = np.concatenate([np.fromfile(f, dtype=SAMPLE) for f in files])
    bits = np.array(L.BUTTON_BITS, dtype=np.uint8)
    target = ((data["buttons"][:, None] & bits) > 0).astype(np.float32)  # [N, 6]
    rng = np.random.default_rng(0)
    order = rng.permutation(len(data))
    n_test = max(1, len(data) // 10)
    test, train = order[:n_test], order[n_test:]
    print(f"{len(data)} decisions from {len(files)} files, {arch.dim} weights", flush=True)
    print("how often the teacher presses: " + ", ".join(f"{b} {m:.0%}" for b, m in zip(L.BUTTONS, target.mean(0))), flush=True)

    g = torch.Generator(device=device)
    g.manual_seed(0)
    theta = net.init_population(1, device, g, arch)[0].clone().requires_grad_(True)
    opt = torch.optim.Adam([theta], lr=args.lr)
    loss_fn = torch.nn.BCEWithLogitsLoss()

    def logits(idx: np.ndarray) -> torch.Tensor:
        return net.forward_grad(theta.expand(len(idx), -1), net.Obs(data["obs"][idx], device), arch=arch)

    def test_accuracy() -> tuple[float, float]:
        with torch.no_grad():
            hits, exact = 0.0, 0.0
            for i in range(0, len(test), 1024):
                idx = test[i:i + 1024]
                pred = (logits(idx) > 0).float().cpu().numpy()
                hits += (pred == target[idx]).sum()
                exact += (pred == target[idx]).all(1).sum()
            return hits / (len(test) * len(L.BUTTONS)), exact / len(test)

    for epoch in range(args.epochs):
        t, total = time.time(), 0.0
        rng.shuffle(train)
        for i in range(0, len(train), args.batch):
            idx = train[i:i + args.batch]
            loss = loss_fn(logits(idx), torch.from_numpy(target[idx]).to(device))
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += float(loss) * len(idx)
        per_button, exact = test_accuracy()
        print(f"epoch {epoch + 1}: loss {total / len(train):.4f}  test: buttons right {per_button:.1%}, all 6 right {exact:.1%}  ({time.time() - t:.0f}s)", flush=True)

    vec = theta.detach()
    torch.save(vec.cpu(), run_dir / "bc.pt")
    torch.save(vec.cpu(), run_dir / "best_val.pt")

    evo = cfg["evolution"]
    per_tile = int(evo["decisionsPerTile"])
    limits = {"stallDecisions": evo["stallDecisions"], "maxDecisions": min(evo["maxDecisions"], args.length * per_tile) if per_tile else evo["maxDecisions"]}
    pool = WorkerPool(evo["workers"])
    try:
        val = evaluate(pool, vec[None], VALIDATION_SEEDS, args.length, limits=limits, arch=arch)
    finally:
        pool.close()
    result = {"score": float(val.scores[0]), "progress": float(val.progress[0]), "wins": int(val.wins[0]), "levels": len(VALIDATION_SEEDS), "length": args.length,
              "decisions": int(len(data)), "files": files}
    (run_dir / "bc.json").write_text(json.dumps(result, indent=1), encoding="utf8")
    print(f"validation ({len(VALIDATION_SEEDS)} levels x {args.length}): score {result['score']:.1f}  progress {result['progress']:.2f}  wins {result['wins']}/20", flush=True)


if __name__ == "__main__":
    main()
