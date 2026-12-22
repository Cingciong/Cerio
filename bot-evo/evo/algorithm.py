"""Genetic algorithm on the GPU: elitism, tournament selection, uniform crossover, gaussian mutation.
Parameters come from the run config (evolution section) and may change between generations."""

from __future__ import annotations

import torch


class GA:
    def __init__(self, device: str, seed: int, cfg: dict):
        self.device = device
        self.gen = torch.Generator(device=device)
        self.gen.manual_seed(seed)
        self.best = None  # best smoothed elite score so far
        self.ema = None
        self.stale = 0
        self.base_sigma = None
        self.sigma = cfg["sigma"]
        self.configure(cfg)

    def configure(self, c: dict) -> None:
        self.c = c
        if self.base_sigma is not None and c["sigma"] != self.base_sigma:
            self.sigma = c["sigma"]  # edited by hand
        self.base_sigma = c["sigma"]

    def n_elite(self, P: int) -> int:
        return max(1, int(P * self.c["elite"]))

    def _n_parents(self, P: int) -> int:
        return max(2, int(P * self.c["parents"]))

    def reset_progress(self) -> None:
        self.best = self.ema = None
        self.stale = 0

    def adapt_sigma(self, elite_mean: float) -> None:
        """Shrink the mutation every generation; widen it when the smoothed elite score has stalled for 20 generations.
        (Levels change every generation, so single scores are noisy: a moving average is compared, not the best score.)"""
        self.ema = elite_mean if self.ema is None else 0.8 * self.ema + 0.2 * elite_mean
        if self.best is None or self.ema > self.best + 0.01 * abs(self.best):
            self.best, self.stale = self.ema, 0
        else:
            self.stale += 1
        self.sigma = max(0.01, self.sigma * self.c["sigmaDecay"])
        if self.stale >= 20:
            self.sigma = min(2 * self.base_sigma, self.sigma * self.c["staleBoost"])
            self.stale = 0

    def evolve(self, pop: torch.Tensor, scores: torch.Tensor, probe=None) -> torch.Tensor:
        P, D = pop.shape
        n_el, n_par = self.n_elite(P), self._n_parents(P)
        ranked = pop[torch.argsort(scores, descending=True)]
        n = P - n_el

        def pick():  # tournament over ranks 0..n_par-1, rank 0 = best
            r = torch.randint(0, n_par, (n, int(self.c["tournament"])), device=self.device, generator=self.gen)
            return r.min(1).values

        a, b = ranked[pick()], ranked[pick()]
        mix = torch.rand(n, 1, device=self.device, generator=self.gen) < self.c["crossover"]
        mask = torch.rand(n, D, device=self.device, generator=self.gen) < 0.5
        child = torch.where(mix & mask, b, a)
        noise = torch.randn(child.shape, device=self.device, generator=self.gen) * self.sigma
        rate = float(self.c["mutRate"])
        if rate < 1:  # mutate only this share of the weights: a big network survives a mutation more often
            noise *= torch.rand(child.shape, device=self.device, generator=self.gen) < rate
        target = float(self.c["safeMutation"])
        if target > 0 and probe is not None:  # safe mutation (Lehman et al. 2018, SM-R): rescale so the answers change by about `target`
            with torch.no_grad():
                change = (torch.tanh(probe(child + noise)) - torch.tanh(probe(child))).abs().mean((1, 2))
            noise *= (target / (change + 1e-6)).clamp(0.05, 4.0)[:, None]
        child = child + noise
        return torch.cat([ranked[:n_el], child])


class ES:
    """Evolution strategy (ES): one network (row 0 of the population) plus mirrored noisy copies around it.
    The network moves (Adam) in the direction in which the noise improved the score. No single unlucky mutation
    can destroy what it has learned, so it suits big networks better than the genetic algorithm."""

    def __init__(self, device: str, seed: int, cfg: dict):
        self.device = device
        self.gen = torch.Generator(device=device)
        self.gen.manual_seed(seed)
        self.best = self.ema = None
        self.stale = 0
        self.theta = self.eps = self.m = self.v = None
        self.t = 0
        self.configure(cfg)

    def configure(self, c: dict) -> None:
        self.c = c
        self.sigma = float(c["esSigma"])

    def n_elite(self, P: int) -> int:
        return max(1, int(P * self.c["elite"]))

    def reset_progress(self) -> None:
        self.best = self.ema = None
        self.stale = 0

    def adapt_sigma(self, elite_mean: float) -> None:
        self.ema = elite_mean if self.ema is None else 0.8 * self.ema + 0.2 * elite_mean

    def evolve(self, pop: torch.Tensor, scores: torch.Tensor, probe=None) -> torch.Tensor:
        P, D = pop.shape
        if self.eps is None or self.eps.shape != (P - 1, D):  # first generation or resumed: start from the best one
            self.theta = pop[int(torch.argmax(scores))].clone()
            self.m = self.v = None
        else:
            s = scores[1:].float()
            rank = torch.empty_like(s)
            rank[torch.argsort(s)] = torch.arange(len(s), device=self.device, dtype=torch.float32)
            u = rank / max(len(s) - 1, 1) - 0.5  # centred ranks: only the order of the scores matters
            grad = (u[:, None] * self.eps).sum(0) / (len(s) * self.sigma) - float(self.c["esDecay"]) * self.theta
            if self.m is None:
                self.m, self.v, self.t = torch.zeros_like(grad), torch.zeros_like(grad), 0
            self.t += 1
            self.m = 0.9 * self.m + 0.1 * grad
            self.v = 0.999 * self.v + 0.001 * grad * grad
            step = (self.m / (1 - 0.9 ** self.t)) / ((self.v / (1 - 0.999 ** self.t)).sqrt() + 1e-8)
            self.theta = self.theta + float(self.c["esLr"]) * step
        half = (P - 1) // 2
        e = torch.randn(half, D, device=self.device, generator=self.gen)
        parts = [e, -e] + ([torch.randn(1, D, device=self.device, generator=self.gen)] if (P - 1) % 2 else [])
        self.eps = torch.cat(parts)
        return torch.cat([self.theta[None], self.theta + self.sigma * self.eps])
