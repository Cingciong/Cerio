"""Results against the project requirements (docs/report/documentation.tex): on the 10 test levels the bot must
complete at least 70% of them, each in less than 3x the human time.

    python bot-evo/requirements.py --runs ft_es ft_ga ft_inny     # planner results come from bot-evo/testset.json

Test levels: bot-evo/testset.json (seeds, length, planner results), also saved as levels/generated/test-01..10.
Human times: bot-evo/human_times.json, written by the game when a saved level test-XX is completed (npm run dev, ?generated=test-01).
Result: bot-evo/final/wymagania.png and bot-evo/final/WYMAGANIA.md.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch

from evo import config, fitness
from evo.evaluate import evaluate, replay_of
from evo.layout import ROOT, Arch
from evo.pool import WorkerPool

HERE = ROOT / "bot-evo"
OUT = HERE / "final"
FPS = 60
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#8a5cd1"]
INK, MUTED, GRID, BG = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
PASS_GOAL, TIME_GOAL = 0.7, 3.0


def play_run(run: str, seeds: list[int], length: int, pool: WorkerPool) -> list[dict]:
    """The validated network of a run on every level: won, progress, frames."""
    run_dir = HERE / "runs" / run
    cfg = config.load(run_dir)
    arch = Arch.from_cfg(cfg["network"])
    fitness.configure(cfg["score"])
    device = "cpu"  # the GPU does not give exactly the same numbers every run, and these bots are on the edge: one rounding changes a jump
    vec = torch.load(run_dir / "best_val.pt", map_location=device)[None]
    limits = {"stallDecisions": cfg["evolution"]["stallDecisions"], "maxDecisions": length * 8}
    ev = evaluate(pool, vec, seeds, length, limits=limits, arch=arch)
    (OUT / "testowe").mkdir(parents=True, exist_ok=True)  # replay of every level, for the videos (video_testowe.py)
    (OUT / "testowe" / f"{run}.json").write_text(json.dumps(replay_of(ev, 0, length, "normal", {"run": run, "gen": -1, "score": 0})), encoding="utf8")
    return [{"seed": r.seed, "won": bool(r.stats[0, 3]), "progress": float(fitness.progress(r.stats)[0]), "frames": int(r.stats[0, 4])} for r in ev.runs]


def replay_run(path: str) -> list[dict]:
    """A finished replay (e.g. RL: bot-evo/runs/rl_ppo/best_val_replay.json) checked again in the simulation."""
    import subprocess
    out = subprocess.run(["node", str(HERE / "analyzeReplay.ts"), str(Path(path).resolve()), "100000"], capture_output=True, text=True, cwd=ROOT, check=True).stdout
    rows = [json.loads(l) for l in out.splitlines() if l.startswith("{")]
    return [{"seed": r["seed"], "won": r["outcome"] == "won", "progress": float(r["progress"]), "frames": int(r["frames"])} for r in rows]


def label(run: str) -> str:
    cfg = config.load(HERE / "runs" / run)
    algo = "ES" if int(cfg["evolution"]["algorithm"]) == 1 else "GA"
    dim = json.loads((HERE / "runs" / run / "run.json").read_text(encoding="utf8")).get("dim", 0)
    return f"{algo} ({run}, {dim / 1000:.0f} tys. wag)"


def style(ax, title: str) -> None:
    ax.set_title(title, loc="left", fontsize=11, color=INK, pad=10)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.set_axisbelow(True)


def main() -> None:
    torch.backends.cudnn.deterministic, torch.backends.cudnn.benchmark = True, False  # the same result every time
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--labels", nargs="*", default=None, help="names on the chart, one per run")
    ap.add_argument("--replays", nargs="*", default=[], metavar="LABEL=PATH", help="agents given as replays, e.g. RL")
    args = ap.parse_args()
    test = json.loads((HERE / "testset.json").read_text(encoding="utf8"))
    seeds, length, names = test["seeds"], test["length"], test["names"]
    human_file = HERE / "human_times.json"
    human_raw = json.loads(human_file.read_text(encoding="utf8")) if human_file.exists() else {}
    human = {s: min(human_raw[n]) / FPS if human_raw.get(n) else None for s, n in zip(seeds, names)}

    agents = {"planer A*": [{"seed": p["seed"], "won": p["won"], "progress": 1.0 if p["won"] else 0.0, "frames": p["frames"]} for p in test["planner"]]}
    pool = WorkerPool(5)
    try:
        for i, run in enumerate(args.runs):
            agents[args.labels[i] if args.labels else label(run)] = play_run(run, seeds, length, pool)
    finally:
        pool.close()
    for spec in args.replays:
        name, path = spec.split("=", 1)
        agents[name] = replay_run(path)
    if all(human.values()):
        agents = {"człowiek": [{"seed": s, "won": True, "progress": 1.0, "frames": round(human[s] * FPS)} for s in seeds], **agents}

    rows = {}
    for agent, res in agents.items():
        won = [r for r in res if r["won"]]
        ratios = [r["frames"] / FPS / human[r["seed"]] for r in won if human[r["seed"]]]
        in_time = sum(1 for r in won if human[r["seed"]] and r["frames"] / FPS < TIME_GOAL * human[r["seed"]])
        rows[agent] = {"res": res, "passed": len(won) / len(res), "progress": np.mean([r["progress"] for r in res]),
                       "ratio": float(np.max(ratios)) if ratios else None, "in_time": in_time, "has_human": all(human.values())}
    chart(rows, names, seeds, human, length)
    heatmaps(rows, names, seeds, length)
    report(rows, names, seeds, human, length)


def chart(rows: dict, names: list[str], seeds: list[int], human: dict, length: int) -> None:
    agents = list(rows)
    fig, axes = plt.subplots(1, 2, figsize=(15, 6), constrained_layout=True, gridspec_kw={"width_ratios": [1, 2]})
    fig.patch.set_facecolor(BG)

    ax = axes[0]
    xs = np.arange(len(agents))
    vals = [rows[a]["passed"] * 100 for a in agents]
    ax.bar(xs, vals, width=0.6, color=COLORS[:len(agents)], edgecolor="white", linewidth=2)
    for x, v, a in zip(xs, vals, agents):
        ax.text(x, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=10, color=INK)
    ax.axhline(PASS_GOAL * 100, color=INK, linestyle="--", linewidth=1.2)
    ax.text(len(agents) - 0.5, PASS_GOAL * 100 + 1.5, "wymaganie: 70%", ha="right", fontsize=9, color=INK)
    ax.set_xticks(xs, [a.replace(" (", "\n(").replace(", ", ",\n") for a in agents], fontsize=7)
    ax.set_ylim(0, 110)
    ax.set_ylabel("przechodzi poziomów (%)", color=MUTED, fontsize=9)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    style(ax, f"Przechodzi poziom (10 testowych, po {length} kafli)")

    ax = axes[1]
    have_human = all(human.values())
    width = 0.8 / len(agents)
    for i, a in enumerate(agents):
        ys, hatch = [], []
        for s in seeds:
            r = next(r for r in rows[a]["res"] if r["seed"] == s)
            t = r["frames"] / FPS
            ys.append((t / human[s] if have_human else t) if r["won"] else 0)
        pos = np.arange(len(seeds)) + (i - (len(agents) - 1) / 2) * width
        ax.bar(pos, ys, width=width * 0.92, color=COLORS[i], label=a)
        for x, y, s in zip(pos, ys, seeds):
            if y == 0:
                ax.text(x, 0.02 if have_human else 0.5, "x", ha="center", va="bottom", fontsize=8, color=COLORS[i])
    if have_human:
        ax.axhline(TIME_GOAL, color=INK, linestyle="--", linewidth=1.2)
        ax.axhline(1, color=MUTED, linestyle=":", linewidth=1)
        ax.text(len(seeds) - 0.5, TIME_GOAL + 0.05, "wymaganie: < 3x czas człowieka", ha="right", fontsize=9, color=INK)
        ax.text(len(seeds) - 0.5, 1.05, "czas człowieka", ha="right", fontsize=8, color=MUTED)
        ax.set_ylabel("czas bota / czas człowieka", color=MUTED, fontsize=9)
        title = "Czas przejścia względem człowieka (x = nie przeszedł)"
    else:
        ax.set_ylabel("czas przejścia (s)", color=MUTED, fontsize=9)
        title = "Czas przejścia w sekundach (x = nie przeszedł; brak czasów człowieka)"
    ax.set_xticks(range(len(seeds)), names, fontsize=8)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.legend(frameon=False, fontsize=8, ncol=len(agents), loc="upper center", bbox_to_anchor=(0.5, -0.07))
    style(ax, title)
    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / "wymagania.png", dpi=130, facecolor=BG)
    plt.close(fig)


def heatmaps(rows: dict, names: list[str], seeds: list[int], length: int) -> None:
    """Like postep_poziomy.png of compare.py: one row per agent, one column per level. Progress and time."""
    agents = list(rows)
    at = lambda a, s: next(r for r in rows[a]["res"] if r["seed"] == s)
    prog = np.array([[at(a, s)["progress"] * 100 for s in seeds] for a in agents])
    secs = np.array([[at(a, s)["frames"] / FPS if at(a, s)["won"] else np.nan for s in seeds] for a in agents])
    blue = matplotlib.colors.LinearSegmentedColormap.from_list("blue", ["#cde2fb", "#2a78d6", "#0d366b"])
    for file, grid, title, cbar, fmt, vmax in [
        ("postep_testowe.png", prog, f"Postęp na każdym poziomie testowym (%, {length} kafli)", "postęp %", lambda v: f"{v:.0f}", 100),
        ("czasy_testowe.png", secs, "Czas przejścia (s), puste = nie przeszedł", "sekundy", lambda v: f"{v:.1f}", np.nanmax(secs)),
    ]:
        fig, ax = plt.subplots(figsize=(12, 1.2 + 0.6 * len(agents)), constrained_layout=True)
        fig.patch.set_facecolor(BG)
        im = ax.imshow(np.ma.masked_invalid(grid), cmap=blue if file.startswith("postep") else blue.reversed(), vmin=0, vmax=vmax, aspect="auto")
        for (y, x), v in np.ndenumerate(grid):
            if not np.isnan(v):
                dark = v > 45 if file.startswith("postep") else v < vmax * 0.55
                ax.text(x, y, fmt(v), ha="center", va="center", fontsize=8, color="white" if dark else INK)
            else:
                ax.text(x, y, "x", ha="center", va="center", fontsize=8, color=MUTED)
        ax.set_xticks(range(len(seeds)), [f"{n}\n{s}" for n, s in zip(names, seeds)], fontsize=7, color=MUTED)
        ax.set_yticks(range(len(agents)), [f"{a}: przeszedł {sum(r['won'] for r in rows[a]['res'])}/{len(seeds)}" for a in agents], fontsize=8, color=INK)
        fig.colorbar(im, ax=ax, label=cbar, shrink=0.8)
        ax.set_title(title, loc="left", fontsize=11, color=INK)
        fig.savefig(OUT / file, dpi=130, facecolor=BG)
        plt.close(fig)


def report(rows: dict, names: list[str], seeds: list[int], human: dict, length: int) -> None:
    yes = lambda ok: "TAK" if ok else "NIE"
    lines = [f"# Wyniki a wymagania projektu (10 poziomów testowych po {length} kafli)", "",
             "Wymagania (docs/report/documentation.tex): bot przechodzi co najmniej 70% z 10 poziomów testowych, każdy w czasie krótszym niż 3x czas człowieka.", "",
             "Czas człowieka: najlepszy czas przejścia poziomu, zmierzony po kilku próbach. Liczą się tylko próby zakończone przejściem poziomu; próby nieudane nie były mierzone.", "",
             "| agent | przeszedł | średni postęp | najgorszy czas / czas człowieka | przeszedł w < 3x czasu człowieka | wymaganie 70% | wymaganie czasu |",
             "|---|---|---|---|---|---|---|"]
    for a, r in rows.items():
        ratio = f"{r['ratio']:.2f}x" if r["ratio"] is not None else "-"
        time_ok = yes(r["in_time"] / len(seeds) >= PASS_GOAL) if r["has_human"] else "brak czasów człowieka"
        lines.append(f"| {a} | {r['passed'] * len(seeds):.0f}/{len(seeds)} | {r['progress']:.0%} | {ratio} | {r['in_time']}/{len(seeds)} | {yes(r['passed'] >= PASS_GOAL)} | {time_ok} |")
    lines += ["", "Czas na poziomie (s), x = nie przeszedł:", "", "| poziom | ziarno | człowiek | " + " | ".join(a for a in rows if a != "człowiek") + " |", "|---|---|---|" + "---|" * (len(rows) - ("człowiek" in rows))]
    for n, s in zip(names, seeds):
        cells = []
        for a in (a for a in rows if a != "człowiek"):
            r = next(r for r in rows[a]["res"] if r["seed"] == s)
            cells.append(f"{r['frames'] / FPS:.1f}" if r["won"] else f"x ({r['progress']:.0%})")
        lines.append(f"| {n} | {s} | {human[s]:.1f} | " if human[s] else f"| {n} | {s} | - | ")
        lines[-1] += " | ".join(cells) + " |"
    lines += ["", "![wymagania](wymagania.png)", "", "![postęp](postep_testowe.png)", "", "![czasy](czasy_testowe.png)"]
    (OUT / "WYMAGANIA.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
