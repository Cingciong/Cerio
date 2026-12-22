"""Where and why does a bot fail? Plays one saved genome on many levels and writes an ordered list of problem places.

    python bot-evo/diagnose.py --run es_300 --levels 40 --length 300

Every level is replayed in TypeScript (analyzeReplay.ts) to find the outcome: died (pit / lava / enemy),
stuck (standing still / walking back and forth without progress) or ran out of time, and the segment it happened in.
Result: bot-evo/runs/<run>/problemy.md (and problemy.json).
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter, defaultdict
from datetime import datetime

import torch

from evo import config, fitness
from evo.evaluate import evaluate, replay_of
from evo.layout import ROOT, Arch
from evo.pool import WorkerPool

LABELS = {
    ("dead", "pit"): "umiera: spada w dziurę",
    ("dead", "lava"): "umiera: lawa",
    ("dead", "enemy"): "umiera: wróg / pocisk",
    ("stuck", "still"): "nie rusza się",
    ("stuck", "circling"): "nie może przejść (chodzi w tę i z powrotem)",
    ("timeout", "still"): "koniec czasu (stoi)",
    ("timeout", "circling"): "koniec czasu (nie może przejść)",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--genome", choices=["val", "gen"], default="val")
    ap.add_argument("--levels", type=int, default=40)
    ap.add_argument("--length", type=int, default=300)
    ap.add_argument("--first-seed", type=int, default=700_000, help="levels first-seed .. first-seed + levels - 1")
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()

    run_dir = ROOT / "bot-evo" / "runs" / args.run
    cfg = config.load(run_dir)
    evo = cfg["evolution"]
    arch = Arch.from_cfg(cfg["network"])
    fitness.configure(cfg["score"])
    device = "cuda" if torch.cuda.is_available() else "cpu"
    vec = torch.load(run_dir / ("best_val.pt" if args.genome == "val" else "best_gen.pt"), map_location=device)[None]

    per_tile = int(evo.get("decisionsPerTile", 0))
    max_decisions = min(evo["maxDecisions"], args.length * per_tile) if per_tile else evo["maxDecisions"]
    limits = {"stallDecisions": evo["stallDecisions"], "maxDecisions": max_decisions}
    seeds = list(range(args.first_seed, args.first_seed + args.levels))
    pool = WorkerPool(args.workers)
    try:
        ev = evaluate(pool, vec, seeds, args.length, limits=limits, arch=arch)
    finally:
        pool.close()

    replay = replay_of(ev, 0, args.length, "normal", {"run": args.run, "gen": -1, "score": float(ev.scores[0])})
    replay["maxDecisions"] = max_decisions
    replay_path = run_dir / "diagnose_replay.json"
    replay_path.write_text(json.dumps(replay), encoding="utf8")
    out = subprocess.run(["node", str(ROOT / "bot-evo" / "analyzeReplay.ts"), str(replay_path), str(evo["stallDecisions"])],
                         capture_output=True, text=True, cwd=ROOT, check=True)
    rows = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
    (run_dir / "problemy.json").write_text(json.dumps(rows, indent=1), encoding="utf8")

    won = [r for r in rows if r["outcome"] == "won"]
    failed = [r for r in rows if r["outcome"] != "won"]
    by_segment: dict[str, list] = defaultdict(list)
    for r in failed:
        by_segment[r["segment"] if r["area"] == "overworld" else f"jaskinia ({r['segment']})"].append(r)

    lines = [
        f"# Problemy bota `{args.run}` ({args.genome})",
        "",
        f"{datetime.now():%Y-%m-%d %H:%M}, {len(rows)} poziomów po {args.length} kafli (ziarna {seeds[0]}-{seeds[-1]}), "
        f"limit {max_decisions} decyzji. Przeszedł {len(won)}/{len(rows)}, średni postęp {sum(r['progress'] for r in rows) / max(len(rows), 1):.0%}.",
        "",
        "## Dlaczego odpada",
        "",
        "| przyczyna | ile razy |",
        "|---|---|",
        *[f"| {LABELS.get(k, '/'.join(k))} | {n} |" for k, n in Counter((r["outcome"], r["cause"]) for r in failed).most_common()],
        "",
        "## Segmenty, na których odpada (od najczęstszego)",
        "",
        "| segment | ile razy | umiera | nie może przejść | nie rusza się | kafel w segmencie (mediana) |",
        "|---|---|---|---|---|---|",
    ]
    for name, rs in sorted(by_segment.items(), key=lambda kv: -len(kv[1])):
        dead = sum(r["outcome"] == "dead" for r in rs)
        still = sum(r["outcome"] != "dead" and r["cause"] == "still" for r in rs)
        tiles = sorted(r["segmentTile"] for r in rs)
        lines.append(f"| {name} | {len(rs)} | {dead} | {len(rs) - dead - still} | {still} | {tiles[len(tiles) // 2]} |")
    lines += ["", "## Każdy poziom", "", "| ziarno | wynik | segment | kafel | postęp | decyzje |", "|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["progress"]):
        what = "przeszedł" if r["outcome"] == "won" else LABELS.get((r["outcome"], r["cause"]), r["outcome"])
        lines.append(f"| {r['seed']} | {what} | {r['segment']} | {r['tile']} | {r['progress']:.0%} | {r['decisions']} |")
    lines += ["", f"Powtórka wszystkich poziomów: `{replay_path.relative_to(ROOT).as_posix()}`."]
    (run_dir / "problemy.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines[:40]))


if __name__ == "__main__":
    main()
