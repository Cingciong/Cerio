"""How hard is each map segment for the bots? Every segment of levels/normal/ is played on its own by whole trained
populations (several runs), and gets a difficulty 0-1000 from how many bots get through it and how far they get.

    python bot-evo/segments.py --runs es_300 es_big2 exp_med2

0 = every bot gets through, 1000 = no bot moves past the start. Result: bot-evo/SEGMENTY.md and bot-evo/segments.json.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime

import numpy as np
import torch

from evo import config, fitness
from evo.evaluate import play_level
from evo.layout import ROOT, Arch
from evo.pool import WorkerPool

LEVELS = ROOT / "levels" / "normal"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True, help="runs whose last population plays every segment")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()

    device = "cuda" if torch.cuda.is_available() else "cpu"
    segments = sorted(p.stem for p in LEVELS.glob("*.json"))
    widths = {s: max(len(r) for r in json.loads((LEVELS / f"{s}.json").read_text(encoding="utf8"))["rows"]) for s in segments}
    passed: dict[str, list[float]] = {s: [] for s in segments}  # share of bots through it, one value per run
    progress: dict[str, list[float]] = {s: [] for s in segments}
    bots = 0
    pool = WorkerPool(args.workers)
    try:
        for run in args.runs:
            run_dir = ROOT / "bot-evo" / "runs" / run
            cfg = config.load(run_dir)
            arch = Arch.from_cfg(cfg["network"])
            fitness.configure(cfg["score"])
            pop = torch.load(run_dir / "state.pt", map_location=device)["pop"]
            bots += pop.shape[0]
            for s in segments:
                limits = {"stallDecisions": cfg["evolution"]["stallDecisions"], "maxDecisions": max(200, widths[s] * 8), "segment": s}
                r = play_level(pool, pop, 0, widths[s], "normal", limits, arch)
                passed[s].append(float(r.stats[:, 3].mean()))
                progress[s].append(float(fitness.progress(r.stats).mean()))
            print(f"{run}: {pop.shape[0]} bots played {len(segments)} segments", flush=True)
    finally:
        pool.close()

    rows = []
    for s in segments:
        p, g = float(np.mean(passed[s])), float(np.mean(progress[s]))
        rows.append({"segment": s, "difficulty": round(1000 * (1 - (p + g) / 2)), "passed": p, "progress": g, "width": widths[s]})
    rows.sort(key=lambda r: (r["difficulty"], r["segment"]))
    (ROOT / "bot-evo" / "segments.json").write_text(json.dumps({r["segment"]: r["difficulty"] for r in rows}, indent=1), encoding="utf8")

    lines = [
        "# Trudność segmentów dla botów",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}. Każdy segment z `levels/normal/` zagrały osobno całe populacje modeli "
        f"{', '.join(f'`{r}`' for r in args.runs)} ({bots} botów).",
        "",
        "Trudność 0-1000 = 1000 x (1 - (część botów, które przeszły + średni postęp) / 2). 0 = przechodzą wszystkie, 1000 = nikt nie rusza ze startu.",
        "",
        "| # | segment | trudność | przeszło botów | średni postęp | szerokość (kafle) |",
        "|---|---|---|---|---|---|",
        *[f"| {i} | {r['segment']} | {r['difficulty']} | {r['passed']:.0%} | {r['progress']:.0%} | {r['width']} |" for i, r in enumerate(rows, 1)],
        "",
        "Wartości są też w `bot-evo/segments.json` (segment -> trudność).",
    ]
    (ROOT / "bot-evo" / "SEGMENTY.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
