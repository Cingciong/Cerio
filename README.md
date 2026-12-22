# Cerio

A 2D platformer in the style of Super Mario Bros., running in the browser, with procedurally generated levels and bots that complete them on their own. The bots are trained with neuroevolution (genetic algorithm, evolution strategy (ES)) and reinforcement learning (PPO) and compared with a search-based A* planner and a human player.

📄 **Project documentation: [docs/report/documentation.pdf](docs/report/documentation.pdf)**

## Features

- Game: running, jumping, crouching, attacking, blocks, coins and red coins, score, pipes leading to caves, moving platforms, lava, flagpole.
- 8 power-ups from SMB1 and SMB3: Super Mushroom, Fire Flower, Super Star, Stopwatch, Super Leaf, Tanooki Suit, Frog Suit, Hammer Suit.
- About 20 enemy types: Goomba, Para-Goomba, Koopa Troopa, Koopa Paratroopa, Buzzy Beetle, Spiny, Piranha Plant, Venus Fire Trap, Hammer Bro, Boomerang Bro, Bullet Bill, Cheep Cheep, Podoboo, Bowser and more.
- Procedural levels assembled from segments of the original SMB1 and SMB3 levels (overworld, caves, castles); the same seed gives the same level.
- SMB1 and SMB3 sprites, music and sound effects, switching with the segment.
- Bots: genetic algorithm and evolution strategy (ES) (`bot-evo/`), PPO (`server/`), A* planner; a small network can also drive the enemies.
- Bot menu in the game: watch training live, replays of the best bots (`?watch=`), TensorBoard.

## Results

10 test levels of 120 tiles (`bot-evo/testset.json`), requirement: at least 70% completed, each in less than 3× the human time.

| Agent | Completed | Mean progress | Worst time / human time |
|---|---|---|---|
| Human | 10/10 | 100% | 1.00 |
| A* planner | 10/10 | 100% | 0.77 |
| GA | 9/10 | 93% | 0.93 |
| ES | 9/10 | 98% | 0.93 |
| RL (PPO) | 9/10 | 95% | 0.84 |

All bots meet both requirements. Details and charts: [docs/report/documentation.pdf](docs/report/documentation.pdf).

## Stack

- Client: TypeScript, Vite, HTML5 Canvas. The game works without the server.
- Headless game core for training: Node.js, the same deterministic code as in the client.
- Training: Python, PyTorch, TensorBoard.
- Server: Python, FastAPI, WebSocket (live bot and enemies in the browser).

## Run

```
npm install
npm run dev          # game: http://localhost:5173
npm run headless     # game in Node, no graphics, speed test
npm test             # tests (determinism, observation)

pip install -r server/requirements.txt
python -m uvicorn main:app --port 8000 --app-dir server     # optional: live RL bot

python bot-evo/train.py                                     # evolution bot training (settings: bot-evo/USTAWIENIA.md)
python server/rl_testset.py --minutes 40                    # PPO on the test levels
python bot-evo/requirements.py --runs ft_es ft_ga --replays RL=bot-evo/runs/rl_ppo/best_val_replay.json   # results vs requirements
```

## Code

| Folder | Content |
|---|---|
| `shared/game.json` | all constants: units, buttons, tiles, physics, enemies, items, rules, view (read by TS and Python) |
| `core/` | game: tiles, level loader and generator, physics, player, enemies, power-ups, pipes, `step.ts`, bot observation |
| `levels/` | segments and levels as JSON |
| `client/` | browser: game loop, keyboard, sprites, sound, bot menu, replays, WebSocket |
| `headless/` | the same game in Node without graphics, level tools |
| `bot-evo/` | evolution bots (GA, ES), A* planner, test set, comparison |
| `server/` | Python: PPO for the player and the enemies, WebSocket server |
| `tests/` | Vitest |

## Files

| File | Description |
|---|---|
| `docs/report/documentation.pdf` | **Project documentation** (LaTeX source `documentation.tex`) |
| `docs/report/status_*.pdf` | Status reports (22.10, 19.11) |
| `docs/architecture.md` | Modules, stack, communication graph |
| `docs/game.md` | Game: sizes, level generation, pipes, power-ups |
| `docs/requirements.md` | Game requirements, objects, task list |
| `docs/report/gantt.py` | Generates the schedule (`gantt-chart.png`, `gantt-chart.xlsx`) |
| `docs/presentations/` | Presentations |
