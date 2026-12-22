# RL models: PPO actor-critic for the player, Q-network for enemies.
import os
import random
from collections import deque
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
import torch.nn.functional as F
from torch.distributions import Categorical
from frame import GameFrame, ServerReply, EnemyFrame
from game_config import GAME, Buttons, Tiles


ENEMY_TYPE_MAP = (
    {name: idx + 1 for idx, name in enumerate(vars(GAME.enemies).keys())}
    if hasattr(GAME, "enemies")
    else {}
)

TILE_SIZE = getattr(GAME, "tileSize", 16)


class EnemyQNetwork(nn.Module):
    """Double DQN architecture for individual enemies.

    Processes a local 9x15 tile grid centered on the enemy via tile embeddings and
    convolutional layers, fused with physical kinematics and an enemy-type embedding.
    """

    def __init__(self, num_tiles=32, num_enemy_types=16, output_dim=5):
        """Initialize the enemy Q-network layers."""
        super().__init__()
        self.tile_emb = nn.Embedding(num_embeddings=max(num_tiles + 2, 32), embedding_dim=4)
        self.type_emb = nn.Embedding(num_embeddings=max(num_enemy_types + 2, 16), embedding_dim=4)

        self.conv1 = nn.Conv2d(4, 16, kernel_size=3, stride=2, padding=1)
        self.conv2 = nn.Conv2d(16, 32, kernel_size=3, stride=2, padding=1)

        self.state_fc = nn.Linear(9, 16)

        self.fc1 = nn.Linear(384 + 16, 64)
        self.head = nn.Linear(64, output_dim)

    def forward(self, tiles_patch, phys_vec, etype_id):
        """Compute Q-values for each discrete enemy action given local tiles and state."""
        emb = self.tile_emb(tiles_patch).permute(0, 3, 1, 2)
        c1 = F.relu(self.conv1(emb))
        c2 = F.relu(self.conv2(c1))
        flat_view = c2.flatten(start_dim=1)

        safe_etype = torch.clamp(etype_id, 0, self.type_emb.num_embeddings - 1)
        t_emb = self.type_emb(safe_etype)
        st = F.relu(self.state_fc(torch.cat([phys_vec, t_emb], dim=-1)))

        x = F.relu(self.fc1(torch.cat([flat_view, st], dim=-1)))
        return self.head(x)


class ActorCriticNetwork(nn.Module):
    """Actor-Critic neural network for the player agent using PPO."""

    def __init__(self, num_actions=6):
        """Initialize spatial embeddings, convolutional backbone, and policy/value heads."""
        super().__init__()

        self.tile_emb = nn.Embedding(num_embeddings=32, embedding_dim=6)
        self.ent_emb = nn.Embedding(num_embeddings=32, embedding_dim=4)

        self.conv1 = nn.Conv2d(in_channels=10, out_channels=16, kernel_size=3, stride=2, padding=1)
        self.conv2 = nn.Conv2d(in_channels=16, out_channels=32, kernel_size=3, stride=2, padding=1)
        self.enemy_linear = nn.Linear(in_features=9, out_features=16)

        fc_input_dim = 1024 + 16 + 15

        self.fc1 = nn.Linear(fc_input_dim, 128)
        self.fc2 = nn.Linear(128, 64)
        self.policy_head = nn.Linear(64, num_actions)
        self.value_head = nn.Linear(64, 1)

        self._init_weights()

    def _init_weights(self):
        """Apply Kaiming and orthogonal weight initialization across layers."""
        nn.init.normal_(self.tile_emb.weight, mean=0.0, std=0.2)
        nn.init.normal_(self.ent_emb.weight, mean=0.0, std=0.2)

        for module in [self.conv1, self.conv2, self.enemy_linear, self.fc1, self.fc2]:
            nn.init.kaiming_normal_(module.weight, mode="fan_in", nonlinearity="relu")
            if module.bias is not None:
                nn.init.zeros_(module.bias)

        nn.init.orthogonal_(self.policy_head.weight, gain=0.01)
        nn.init.zeros_(self.policy_head.bias)

        nn.init.orthogonal_(self.value_head.weight, gain=1.0)
        nn.init.zeros_(self.value_head.bias)

    def _encode(self, state_dict):
        """Encode spatial grid observations, enemy features, and scalar telemetry into a latent vector."""
        tiles = state_dict["tiles"]
        ents = state_dict["ents"]
        etype = state_dict["etype"]
        en = state_dict["en"]
        sc = state_dict["sc"]

        t_emb = self.tile_emb(tiles)
        e_emb = self.ent_emb(ents)

        view = torch.cat([t_emb, e_emb], dim=-1).permute(0, 3, 1, 2)
        c1 = F.relu(self.conv1(view))
        c2 = F.relu(self.conv2(c1))
        flat_view = c2.flatten(start_dim=1)

        etype_emb = self.ent_emb(etype)
        enemy_feat = torch.cat([en, etype_emb], dim=-1)
        enemy_hidden = F.relu(self.enemy_linear(enemy_feat))

        mask = (etype > 0).unsqueeze(-1).float()
        enemies_pooled = (enemy_hidden * mask).amax(dim=1)

        x = torch.cat([flat_view, enemies_pooled, sc], dim=1)
        x = F.relu(self.fc1(x))
        return F.relu(self.fc2(x))

    def forward(self, state_dict):
        """Return action logits and state value estimates."""
        hidden = self._encode(state_dict)
        logits = self.policy_head(hidden)
        value = self.value_head(hidden).squeeze(-1)
        return logits, value

    def act(self, state_dict, deterministic=False):
        """Sample or select greedily an action along with its log probability and value."""
        logits, value = self.forward(state_dict)
        if deterministic:
            action = torch.argmax(logits, dim=-1)
            act_out = action.item() if action.numel() == 1 else action.detach()
            return act_out, None, value.detach()

        dist = Categorical(logits=logits)
        action = dist.sample()
        log_prob = dist.log_prob(action)
        act_out = action.item() if action.numel() == 1 else action.detach()
        return act_out, log_prob.detach(), value.detach()

    def evaluate_actions(self, state_dict, actions):
        """Evaluate log probabilities, state values, and policy entropy for given actions."""
        logits, values = self.forward(state_dict)
        dist = Categorical(logits=logits)
        log_probs = dist.log_prob(actions)
        entropy = dist.entropy()
        return log_probs, values, entropy


class PlayerRLModel:
    """Proximal Policy Optimization (PPO) agent wrapper for controlling the player."""

    def __init__(
        self,
        num_actions=6,
        lr=3e-4,
        gamma=0.99,
        gae_lambda=0.95,
        clip_eps=0.2,
        ppo_epochs=4,
        batch_size=256,
        value_coef=0.5,
        entropy_coef=0.02,
        weights_path="ppo_model_weights.pth",
        load_if_exists=False,
    ):
        """Initialize the PPO policy network, optimizer, hyperparameters, and rollout buffers."""
        self.num_actions = num_actions
        self.policy = ActorCriticNetwork(num_actions=num_actions)
        self.optimizer = optim.Adam(self.policy.parameters(), lr=lr)

        self.gamma = gamma
        self.gae_lambda = gae_lambda
        self.clip_eps = clip_eps
        self.ppo_epochs = ppo_epochs
        self.batch_size = batch_size
        self.value_coef = value_coef
        self.entropy_coef = entropy_coef
        self.weights_path = weights_path

        if load_if_exists and weights_path and os.path.exists(weights_path):
            self.policy.load_state_dict(torch.load(weights_path, map_location="cpu"))

        self.clear_rollout()

    def clear_rollout(self):
        """Reset stored rollout trajectories."""
        self.states = []
        self.actions = []
        self.log_probs = []
        self.advantages = []
        self.returns = []

    def add_trajectory(self, states, actions, log_probs, rewards, dones, values, last_value=0.0):
        """Compute Generalized Advantage Estimation (GAE) for a single environment and append to buffer."""
        if len(rewards) == 0:
            return

        vals = values + [float(last_value)]
        advs = [0.0] * len(rewards)
        gae = 0.0

        for t in reversed(range(len(rewards))):
            non_terminal = 0.0 if dones[t] else 1.0
            delta = rewards[t] + self.gamma * vals[t + 1] * non_terminal - vals[t]
            gae = delta + self.gamma * self.gae_lambda * non_terminal * gae
            advs[t] = gae

        rets = [advs[t] + values[t] for t in range(len(rewards))]

        self.states.extend(states)
        self.actions.extend(actions)
        self.log_probs.extend(log_probs)
        self.advantages.extend(advs)
        self.returns.extend(rets)

    def update(self):
        """Perform mini-batch PPO policy and value updates over the collected rollout buffer."""
        if len(self.actions) == 0:
            return 0.0

        states_batch = {
            k: torch.stack([s[k] for s in self.states])
            for k in self.states[0].keys()
        }
        actions_tensor = torch.tensor(self.actions, dtype=torch.long)
        old_log_probs_tensor = torch.tensor(self.log_probs, dtype=torch.float32)
        advantages_tensor = torch.tensor(self.advantages, dtype=torch.float32)
        returns_tensor = torch.tensor(self.returns, dtype=torch.float32)

        if advantages_tensor.numel() > 1:
            advantages_tensor = (advantages_tensor - advantages_tensor.mean()) / (
                advantages_tensor.std() + 1e-8
            )

        total_steps = len(self.actions)
        total_loss_val = 0.0
        num_updates = 0

        self.policy.train()
        for _ in range(self.ppo_epochs):
            indices = torch.randperm(total_steps)
            for start in range(0, total_steps, self.batch_size):
                idx = indices[start : start + self.batch_size]
                mb_states = {k: v[idx] for k, v in states_batch.items()}
                mb_actions = actions_tensor[idx]
                mb_old_log_probs = old_log_probs_tensor[idx]
                mb_advantages = advantages_tensor[idx]
                mb_returns = returns_tensor[idx]

                new_log_probs, new_values, entropy = self.policy.evaluate_actions(
                    mb_states, mb_actions
                )

                ratio = torch.exp(new_log_probs - mb_old_log_probs)
                surr1 = ratio * mb_advantages
                surr2 = (
                    torch.clamp(ratio, 1.0 - self.clip_eps, 1.0 + self.clip_eps)
                    * mb_advantages
                )

                policy_loss = -torch.min(surr1, surr2).mean()
                value_loss = F.mse_loss(new_values, mb_returns)
                entropy_loss = -entropy.mean()

                loss = (
                    policy_loss
                    + self.value_coef * value_loss
                    + self.entropy_coef * entropy_loss
                )

                self.optimizer.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.policy.parameters(), max_norm=0.5)
                self.optimizer.step()

                total_loss_val += loss.item()
                num_updates += 1

        self.clear_rollout()
        return total_loss_val / max(num_updates, 1)


class EnemyRLModel:
    """Double DQN controller for enemies with local 9x15 tile perception and online learning."""

    PATCH_H = 9
    PATCH_W = 15

    def __init__(
        self,
        num_actions=5,
        weights_path="enemy_q_weights.pth",
        load_if_exists=True,
        online_train=True,
        lr=1e-3,
    ):
        """Initialize online and target Q-networks, replay buffer, and exploration parameters."""
        self.num_actions = num_actions
        self.weights_path = weights_path
        self.online_train = online_train

        num_types = max(len(ENEMY_TYPE_MAP) + 2, 32)
        self.q_network = EnemyQNetwork(num_tiles=Tiles.COUNT, num_enemy_types=num_types, output_dim=num_actions)
        self.target_network = EnemyQNetwork(num_tiles=Tiles.COUNT, num_enemy_types=num_types, output_dim=num_actions)
        self.optimizer = optim.Adam(self.q_network.parameters(), lr=lr)
        self.criterion = nn.SmoothL1Loss()

        self.gamma = 0.99
        self.epsilon = 0.25 if load_if_exists and os.path.exists(weights_path) else 1.0
        self.epsilon_min = 0.08
        self.epsilon_decay = 0.9995

        self.memory = deque(maxlen=30000)
        self.batch_size = 64
        self.train_steps = 0
        self.target_sync_every = 250
        self.save_every = 1000

        self.last_state = {}
        self.last_action = {}

        if load_if_exists and weights_path and os.path.exists(weights_path):
            try:
                self.q_network.load_state_dict(torch.load(weights_path, map_location="cpu"))
            except RuntimeError:
                self.epsilon = 1.0

        self.target_network.load_state_dict(self.q_network.state_dict())
        self.target_network.eval()

    def extract_state(self, enemy: EnemyFrame, frame: GameFrame):
        """Extract a 9x15 tile grid centered on the enemy along with normalized physical features."""
        cx = int((enemy.x + enemy.w * 0.5) // TILE_SIZE)
        cy = int((enemy.y + enemy.h * 0.5) // TILE_SIZE)

        view = frame.view
        grid = np.array(view.tiles, dtype=np.int64).reshape(view.height, view.width)

        half_w = self.PATCH_W // 2
        half_h = self.PATCH_H // 2

        patch = np.zeros((self.PATCH_H, self.PATCH_W), dtype=np.int64)

        for dy_idx, dy in enumerate(range(-half_h, half_h + 1)):
            vy = (cy + dy) - view.top
            if 0 <= vy < view.height:
                for dx_idx, dx in enumerate(range(-half_w, half_w + 1)):
                    vx = (cx + dx) - view.left
                    if 0 <= vx < view.width:
                        tid = grid[vy, vx]
                        patch[dy_idx, dx_idx] = tid if 0 <= tid < Tiles.COUNT else 0

        dx = np.clip((frame.player.x - enemy.x) / 160.0, -2.0, 2.0)
        dy = np.clip((frame.player.y - enemy.y) / 160.0, -2.0, 2.0)
        on_ground = 1.0 if enemy.onGround else 0.0

        phys = torch.tensor(
            [dx, dy, enemy.vx / 10.0, enemy.vy / 10.0, on_ground],
            dtype=torch.float32,
        )
        etype_id = torch.tensor(ENEMY_TYPE_MAP.get(enemy.type, 0), dtype=torch.long)
        return torch.from_numpy(patch), phys, etype_id

    def remember_and_train(self, enemy_id: int, reward: float, next_state, done: bool):
        """Store transition in replay memory and perform a Double DQN gradient update."""
        if not self.online_train or enemy_id not in self.last_state:
            return

        self.memory.append((
            self.last_state[enemy_id],
            self.last_action[enemy_id],
            float(reward),
            next_state,
            bool(done),
        ))

        if len(self.memory) < self.batch_size:
            return

        batch = random.sample(self.memory, self.batch_size)
        p_s = torch.stack([b[0][0] for b in batch])
        f_s = torch.stack([b[0][1] for b in batch])
        t_s = torch.stack([b[0][2] for b in batch])

        actions = torch.tensor([b[1] for b in batch], dtype=torch.long)
        rewards = torch.tensor([b[2] for b in batch], dtype=torch.float32)

        p_ns = torch.stack([b[3][0] for b in batch])
        f_ns = torch.stack([b[3][1] for b in batch])
        t_ns = torch.stack([b[3][2] for b in batch])
        dones = torch.tensor([b[4] for b in batch], dtype=torch.float32)

        self.q_network.train()
        q_values = self.q_network(p_s, f_s, t_s)
        q_taken = q_values.gather(1, actions.unsqueeze(1)).squeeze(1)

        with torch.no_grad():
            next_actions = torch.argmax(self.q_network(p_ns, f_ns, t_ns), dim=1)
            next_q = (
                self.target_network(p_ns, f_ns, t_ns)
                .gather(1, next_actions.unsqueeze(1))
                .squeeze(1)
            )
            target_q = rewards + self.gamma * next_q * (1.0 - dones)

        loss = self.criterion(q_taken, target_q)
        self.optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.q_network.parameters(), 1.0)
        self.optimizer.step()

        self.train_steps += 1
        if self.train_steps % self.target_sync_every == 0:
            self.target_network.load_state_dict(self.q_network.state_dict())

        if self.weights_path and self.train_steps % self.save_every == 0:
            torch.save(self.q_network.state_dict(), self.weights_path)

    def get_action(self, enemy: EnemyFrame, frame: GameFrame, reward: float) -> int:
        """Select an epsilon-greedy action for the enemy and update replay memory."""
        enemy_id = enemy.id
        current_state = self.extract_state(enemy, frame)

        self.remember_and_train(enemy_id, reward, current_state, done=False)

        if self.online_train and self.epsilon > self.epsilon_min:
            self.epsilon *= self.epsilon_decay

        if self.online_train and random.random() < self.epsilon:
            action_idx = random.randint(0, self.num_actions - 1)
        else:
            self.q_network.eval()
            with torch.no_grad():
                p, f, t = current_state
                q_vals = self.q_network(p.unsqueeze(0), f.unsqueeze(0), t.unsqueeze(0))
                action_idx = int(torch.argmax(q_vals, dim=-1).item())

        self.last_state[enemy_id] = current_state
        self.last_action[enemy_id] = action_idx

        return self.action_to_buttons(action_idx, enemy, frame.player.x)

    @staticmethod
    def action_to_buttons(action_idx: int, enemy: EnemyFrame, player_x: float) -> int:
        """Map a discrete action index into a controller button bitmask."""
        has_jump = "jump" in Buttons.masks
        if action_idx == 1:
            return Buttons.press("left")
        elif action_idx == 2:
            return Buttons.press("right")
        elif action_idx == 3 and has_jump and enemy.onGround:
            return Buttons.press("jump")
        elif action_idx == 4 and has_jump and enemy.onGround:
            dir_btn = "left" if player_x < enemy.x else "right"
            return Buttons.press(dir_btn, "jump")
        return 0


class RLTrainer:
    """Server-side reinforcement learning coordinator for player and enemy agents."""

    def __init__(self, online_train_enemies=True):
        """Initialize player and enemy RL models along with per-episode tracking state."""
        self.player_model = PlayerRLModel(load_if_exists=True)
        self.enemy_model = EnemyRLModel(
            load_if_exists=True,
            online_train=online_train_enemies,
        )
        self.prev_enemy_pos = {}
        self.prev_enemy_dist = {}
        self.prev_player_x = 0.0

    def _compute_enemy_reward(self, enemy: EnemyFrame, frame: GameFrame) -> float:
        """Calculate step reward based on player elimination, approach distance, and stall penalties."""
        eid = enemy.id
        reward = 0.0

        if frame.status == "dead" or not frame.player.alive:
            reward += 10.0

        dist_now = abs(enemy.x - frame.player.x) + 0.5 * abs(enemy.y - frame.player.y)
        if eid in self.prev_enemy_dist:
            diff = self.prev_enemy_dist[eid] - dist_now
            if diff > 0.2:
                reward += min(0.25, diff * 0.02)
            elif diff < -0.2:
                reward -= 0.08

        if eid in self.prev_enemy_pos:
            moved = abs(enemy.x - self.prev_enemy_pos[eid][0]) + abs(enemy.y - self.prev_enemy_pos[eid][1])
            if moved < 0.15:
                reward -= 0.25

        self.prev_enemy_dist[eid] = dist_now
        self.prev_enemy_pos[eid] = (enemy.x, enemy.y)
        return reward

    def decide(self, frame: GameFrame) -> ServerReply:
        """Process the current game frame, compute enemy actions, and update online learners."""
        done = frame.status in ["dead", "won"]

        player_buttons = 0
        if frame.player.alive and not done:
            pass

        enemy_buttons = {}
        alive_ids = set()

        for enemy in frame.enemies:
            eid = enemy.id
            if not enemy.alive:
                if eid in self.enemy_model.last_state:
                    dummy_state = self.enemy_model.last_state[eid]
                    self.enemy_model.remember_and_train(eid, reward=-5.0, next_state=dummy_state, done=True)
                    self.enemy_model.last_state.pop(eid, None)
                    self.enemy_model.last_action.pop(eid, None)
                    self.prev_enemy_pos.pop(eid, None)
                    self.prev_enemy_dist.pop(eid, None)
                continue

            alive_ids.add(eid)
            reward = self._compute_enemy_reward(enemy, frame)
            enemy_buttons[eid] = self.enemy_model.get_action(enemy, frame, reward)

        for stale_id in list(self.enemy_model.last_state.keys()):
            if stale_id not in alive_ids:
                dummy_state = self.enemy_model.last_state[stale_id]
                self.enemy_model.remember_and_train(stale_id, reward=-3.0, next_state=dummy_state, done=True)
                self.enemy_model.last_state.pop(stale_id, None)
                self.enemy_model.last_action.pop(stale_id, None)
                self.prev_enemy_pos.pop(stale_id, None)
                self.prev_enemy_dist.pop(stale_id, None)

        if done:
            if self.enemy_model.online_train and self.enemy_model.weights_path:
                torch.save(self.enemy_model.q_network.state_dict(), self.enemy_model.weights_path)
            self.enemy_model.last_state.clear()
            self.enemy_model.last_action.clear()
            self.prev_enemy_pos.clear()
            self.prev_enemy_dist.clear()
            self.prev_player_x = 0.0

        return ServerReply(
            frame=frame.frame,
            player=player_buttons,
            enemies=enemy_buttons,
        )