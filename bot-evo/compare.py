"""Trained networks and the planner on the same random levels: metrics, charts and videos.

    python bot-evo/compare.py --runs exp_med2 es_big2 --planner --levels 20 --length 120

Result in bot-evo/runs/compare/: compare.csv, PORÓWNANIE.md, wykresy.png, postep_poziomy.png, <agent>.mp4.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

from evo import config, fitness
from evo.evaluate import evaluate, replay_of
from evo.layout import ROOT, Arch
from evo.pool import WorkerPool

OUT = ROOT / "bot-evo" / "runs" / "compare"
COLORS = ["#2a78d6", "#eb6834", "#1baf7a"]  # categorical slots 1-3 (validated, light surface)
OUTCOME_COLORS = {"przeszedł": "#2a78d6", "dziura": "#eb6834", "wróg": "#1baf7a", "utknął": "#eda100"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
NAMES = {"exp_med2": "GA (exp_med2)", "es_big2": "ES (es_big2)", "planner": "planer A*"}


def network_replay(run: str, seeds: list[int], length: int, limits: dict) -> dict:
    run_dir = ROOT / "bot-evo" / "runs" / run
    cfg = config.load(run_dir)
    arch = Arch.from_cfg(cfg["network"])
    fitness.configure(cfg["score"])
    device = "cuda" if torch.cuda.is_available() else "cpu"
    vec = torch.load(run_dir / "best_val.pt", map_location=device)[None]
    pool = WorkerPool(3)
    try:
        ev = evaluate(pool, vec, seeds, length, limits=limits, arch=arch)
    finally:
        pool.close()
    return replay_of(ev, 0, length, "normal", {"run": run, "gen": -1, "score": float(ev.scores[0])})


def analyse(path, stall: int) -> list[dict]:
    out = subprocess.run(["node", str(ROOT / "bot-evo" / "analyzeReplay.ts"), str(path), str(stall)], capture_output=True, text=True, cwd=ROOT, check=True)
    return [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", default=["exp_med2", "es_big2"])
    ap.add_argument("--planner", action="store_true")
    ap.add_argument("--levels", type=int, default=20)
    ap.add_argument("--length", type=int, default=120)
    ap.add_argument("--first-seed", type=int, default=500_000)
    ap.add_argument("--videos", type=int, default=4, help="levels per agent in the videos")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    seeds = list(range(args.first_seed, args.first_seed + args.levels))
    evo = config.defaults()["evolution"]
    limits = {"stallDecisions": evo["stallDecisions"], "maxDecisions": args.length * 8}
    score_cfg = config.defaults()["score"]

    agents = list(args.runs) + (["planner"] if args.planner else [])
    planner_job = None
    with ThreadPoolExecutor(1) as pool:
        if args.planner:  # the planner runs on the CPU while the networks play
            planner_job = pool.submit(subprocess.run, ["node", str(ROOT / "bot-evo" / "planReplay.ts"), str(seeds[0]), str(len(seeds)), str(args.length),
                                                        str(OUT / "planner.json")], cwd=ROOT, check=True, capture_output=True)
        for run in args.runs:
            (OUT / f"{run}.json").write_text(json.dumps(network_replay(run, seeds, args.length, limits)), encoding="utf8")
            print(f"{run}: played {len(seeds)} levels", flush=True)
        if planner_job:
            planner_job.result()
            print("planner: played", flush=True)

    rows = []
    think = {}
    if args.planner:
        think = {l["seed"]: l["thinkSeconds"] for l in json.loads((OUT / "planner.json").read_text(encoding="utf8"))["levels"]}
    fitness.configure(score_cfg)
    for agent in agents:
        for r in analyse(OUT / f"{agent}.json", evo["stallDecisions"]):
            seconds = r["frames"] / 60
            won, dead = r["outcome"] == "won", r["outcome"] == "dead"
            t = fitness.TERMS
            pace = min(1.0, r["tile"] * 16 / max(r["frames"], 1) / t["speedRef"])
            score = (t["levelScore"] * r["progress"] + t["gameScore"] * r["gameScore"] + t["winBonus"] * won
                     + t["speedBonus"] * r["progress"] * pace - t["deathPenalty"] * dead)
            outcome = "przeszedł" if won else "dziura" if r["cause"] == "pit" else "wróg" if dead else "utknął"
            rows.append({"agent": agent, "seed": r["seed"], "outcome": outcome, "progress": r["progress"], "seconds": seconds,
                         "tiles_per_s": max(0, r["tile"] - 2) / max(seconds, 1e-6), "segment": r["segment"],
                         "score": score, "think_s": think.get(r["seed"], 0.0) if agent == "planner" else 0.0})
    with open(OUT / "compare.csv", "w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    summary = []
    for agent in agents:
        rs = [r for r in rows if r["agent"] == agent]
        won = [r for r in rs if r["outcome"] == "przeszedł"]
        summary.append({
            "agent": agent, "wins": len(won), "n": len(rs), "progress": np.mean([r["progress"] for r in rs]),
            "speed": np.mean([r["tiles_per_s"] for r in rs]), "finish_s": np.median([r["seconds"] for r in won]) if won else float("nan"),
            "score": np.mean([r["score"] for r in rs]), "think": np.mean([r["think_s"] for r in rs]),
            "outcomes": {k: sum(r["outcome"] == k for r in rs) for k in OUTCOME_COLORS},
        })
    charts(rows, summary, agents, args)
    report(summary, args, seeds)
    for agent in agents:
        clips = [f"{OUT / (agent + '.json')}:{i}" for i in range(min(args.videos, len(seeds)))]
        subprocess.run(["node", str(ROOT / "bot-evo" / "video.ts"), str(OUT / f"{agent}.mp4"), *clips], cwd=ROOT, check=True, capture_output=True)
        print(f"video: {agent}.mp4", flush=True)


def style(ax, title: str) -> None:
    ax.set_title(title, loc="left", fontsize=11, color=INK, pad=10)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def bars(ax, labels, values, fmt, title, ylabel):
    xs = np.arange(len(labels))
    ax.bar(xs, values, width=0.55, color=COLORS[:len(labels)], edgecolor="white", linewidth=2)
    for x, v in zip(xs, values):
        ax.text(x, v, fmt(v), ha="center", va="bottom", fontsize=10, color=INK)
    ax.set_xticks(xs, labels)
    ax.set_ylabel(ylabel, color=MUTED, fontsize=9)
    style(ax, title)


def charts(rows, summary, agents, args) -> None:
    labels = [NAMES.get(a, a) for a in agents]
    fig, axes = plt.subplots(2, 2, figsize=(13, 9), constrained_layout=True)
    fig.patch.set_facecolor("#fcfcfb")
    bars(axes[0, 0], labels, [s["wins"] / s["n"] * 100 for s in summary], lambda v: f"{v:.0f}%", f"Przechodzi poziom ({args.levels} losowych map po {args.length} kafli)", "% poziomów")
    ax = axes[0, 1]
    for i, a in enumerate(agents):
        ys = [r["progress"] * 100 for r in rows if r["agent"] == a]
        xs = i + (np.random.default_rng(i).random(len(ys)) - 0.5) * 0.3
        ax.scatter(xs, ys, s=40, color=COLORS[i], edgecolor="white", linewidth=1.5, zorder=3)
        ax.hlines(np.mean(ys), i - 0.3, i + 0.3, color=INK, linewidth=2, zorder=4)
        ax.text(i + 0.32, np.mean(ys), f"śr. {np.mean(ys):.0f}%", va="center", fontsize=9, color=INK)
    ax.set_xticks(range(len(agents)), labels)
    ax.set_ylim(0, 105)
    ax.set_ylabel("postęp w poziomie (%)", color=MUTED, fontsize=9)
    style(ax, "Jak daleko dochodzi (kropka = jedna mapa, kreska = średnia)")
    bars(axes[1, 0], labels, [s["speed"] for s in summary], lambda v: f"{v:.1f}", "Tempo: kafle na sekundę gry (wszystkie mapy)", "kafle / s")
    ax = axes[1, 1]
    left = np.zeros(len(agents))
    for k, c in OUTCOME_COLORS.items():
        vals = np.array([s["outcomes"][k] for s in summary], dtype=float)
        ax.barh(range(len(agents)), vals, left=left, color=c, edgecolor="white", linewidth=2, label=k, height=0.55)
        for y, (l, v) in enumerate(zip(left, vals)):
            if v >= 2:
                ax.text(l + v / 2, y, f"{v:.0f}", ha="center", va="center", fontsize=9, color="white")
        left += vals
    ax.set_yticks(range(len(agents)), labels)
    ax.invert_yaxis()
    ax.set_xlabel("liczba map", color=MUTED, fontsize=9)
    ax.legend(ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.3), frameon=False, fontsize=9)
    style(ax, "Jak kończy się gra")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.grid(axis="y", visible=False)
    fig.savefig(OUT / "wykresy.png", dpi=130, facecolor=fig.get_facecolor())
    plt.close(fig)

    seeds = sorted({r["seed"] for r in rows})
    grid = np.array([[next(r["progress"] for r in rows if r["agent"] == a and r["seed"] == s) * 100 for s in seeds] for a in agents])
    fig, ax = plt.subplots(figsize=(13, 1.0 + 0.6 * len(agents)), constrained_layout=True)
    fig.patch.set_facecolor("#fcfcfb")
    im = ax.imshow(grid, cmap=matplotlib.colors.LinearSegmentedColormap.from_list("blue", ["#cde2fb", "#2a78d6", "#0d366b"]), vmin=0, vmax=100, aspect="auto")
    for (y, x), v in np.ndenumerate(grid):
        ax.text(x, y, f"{v:.0f}", ha="center", va="center", fontsize=8, color="white" if v > 45 else INK)
    ax.set_xticks(range(len(seeds)), [str(s) for s in seeds], rotation=90, fontsize=8, color=MUTED)
    ax.set_yticks(range(len(agents)), labels, fontsize=9, color=INK)
    fig.colorbar(im, ax=ax, label="postęp %", shrink=0.8)
    ax.set_title("Postęp na każdej mapie (ziarno poziomu)", loc="left", fontsize=11, color=INK)
    fig.savefig(OUT / "postep_poziomy.png", dpi=130, facecolor=fig.get_facecolor())
    plt.close(fig)


def report(summary, args, seeds) -> None:
    lines = [f"# Porównanie: {args.levels} losowych map po {args.length} kafli (ziarna {seeds[0]}-{seeds[-1]})", "",
             "| agent | przeszedł | średni postęp | tempo (kafle/s) | czas przejścia (mediana, s) | średni wynik | dziura | wróg | utknął | czas myślenia na mapę (s) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for s in summary:
        o = s["outcomes"]
        finish = "-" if np.isnan(s["finish_s"]) else f"{s['finish_s']:.1f}"
        lines.append(f"| {NAMES.get(s['agent'], s['agent'])} | {s['wins']}/{s['n']} | {s['progress']:.0%} | {s['speed']:.2f} | "
                     f"{finish} | {s['score']:.0f} | {o['dziura']} | {o['wróg']} | {o['utknął']} | "
                     f"{s['think']:.1f} |")
    lines += ["", "Tempo = kafle przebyte / sekundy gry (60 klatek = 1 s). Wynik liczony obecnym wzorem z defaults.json (postęp, wynik z gry, kara za śmierć, premia za tempo).",
              "Sieci myślą ułamek milisekundy na decyzję; planer przeszukuje symulację, stąd czas myślenia.",
              "", "![wykresy](wykresy.png)", "", "![postęp na mapach](postep_poziomy.png)"]
    (OUT / "PORÓWNANIE.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines[:3 + len(summary)]))


if __name__ == "__main__":
    main()
