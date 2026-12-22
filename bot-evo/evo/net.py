# Evolved policy network: flat genome to weights, batched forward pass.
from __future__ import annotations

import torch
import torch.nn.functional as F

from . import layout as L
from .layout import DEFAULT_ARCH, Arch


def unpack(pop: torch.Tensor, arch: Arch = DEFAULT_ARCH) -> dict[str, torch.Tensor]:
    P, offsets, sizes = pop.shape[0], arch.offsets, arch.sizes
    return {n: pop[:, offsets[n]:offsets[n] + sizes[n]].reshape(P, *shape) for n, shape in arch.spec}


def init_population(P: int, device: str, generator: torch.Generator, arch: Arch = DEFAULT_ARCH) -> torch.Tensor:
    pop = torch.zeros(P, arch.dim, device=device)
    offsets, sizes, fan_in = arch.offsets, arch.sizes, arch.fan_in
    for name, _ in arch.spec:
        if name in ("te", "ee"):
            std = 0.5
        elif name in fan_in:
            std = (2.0 / fan_in[name]) ** 0.5
        else:
            continue
        pop[:, offsets[name]:offsets[name] + sizes[name]] = torch.randn(P, sizes[name], device=device, generator=generator) * std
    pop[:, offsets["do"] + L.BUTTONS.index("right")] = 1.0
    return pop


class Obs:
    def __init__(self, rec, device: str):
        t = lambda a, dt=None: torch.from_numpy(a).to(device, non_blocking=True) if dt is None else torch.from_numpy(a).to(device).to(dt)
        self.tiles = t(rec["tiles"].copy(), torch.long)
        self.ents = t(rec["ents"].copy(), torch.long)
        self.etype = t(rec["etype"].copy(), torch.long)
        self.sc = t(rec["sc"].copy())
        self.en = t(rec["en"].copy())


def conv(x: torch.Tensor, weight: torch.Tensor, bias: torch.Tensor) -> torch.Tensor:
    # [P, in, H, W] -> [P, out, H/2, W/2]
    P, out_ch, in_ch = weight.shape[:3]
    y = F.conv2d(x.reshape(1, P * in_ch, *x.shape[2:]), weight.reshape(P * out_ch, in_ch, 3, 3), bias.reshape(-1),
                 stride=2, padding=1, groups=P)
    return torch.relu(y.reshape(P, out_ch, *y.shape[2:]))


def linear(x: torch.Tensor, weight: torch.Tensor, bias: torch.Tensor) -> torch.Tensor:
    # [P, in] -> [P, out]
    return torch.einsum("pi,pio->po", x, weight) + bias


def forward_grad(pop: torch.Tensor, obs: Obs, trace: bool = False, arch: Arch = DEFAULT_ARCH):
    w = unpack(pop, arch)
    genome = torch.arange(pop.shape[0], device=pop.device)[:, None, None]

    ids = (lambda t: t if arch.slots >= L.SLOTS else t.clamp(max=arch.slots - 1))  # older, smaller tables: newer types share the last row
    tiles = w["te"][genome, ids(obs.tiles)]  # 15x32 ids -> [P, 15, 32, tile_emb]
    ents = w["ee"][genome, ids(obs.ents)]  # 15x32 ids -> [P, 15, 32, ent_emb]
    view = torch.cat([tiles, ents], dim=-1).permute(0, 3, 1, 2)  # [P, tile_emb + ent_emb, 15, 32]

    maps, a = [], view
    for i in range(1, len(arch.convs) + 1):
        a = conv(a, w[f"c{i}"], w[f"b{i}"])  # [P, previous, H, W] -> [P, conv_i, H/2, W/2]  (15x32 -> 8x16 -> 4x8 -> 2x4 -> 1x2)
        maps.append(a)

    enemy_type = w["ee"][genome[:, :, 0], ids(obs.etype)]  # 16 enemies -> [P, 16, ent_emb]
    enemy = torch.relu(torch.einsum("pme,pef->pmf", torch.cat([obs.en, enemy_type], -1), w["we"]) + w["be"][:, None, :])  # [P, 16, 5 + ent_emb] -> [P, 16, enemy_hidden]
    enemies = (enemy * (obs.etype > 0).unsqueeze(-1)).amax(1)  # [P, 16, enemy_hidden] -> [P, enemy_hidden]

    scalars = obs.sc[:, :arch.n_scalars]  # [P, 37] -> [P, 15, 24 or 37]
    x = torch.cat([a.flatten(1), enemies, scalars], 1)  # [P, flat + enemy_hidden + n_scalars]
    if arch.norm:  # every genome sees inputs of the same scale: mutations change behaviour more evenly
        x = (x - x.mean(1, keepdim=True)) / (x.std(1, keepdim=True) + 1e-5)
    hidden = []
    for i in range(1, len(arch.hidden) + 1):
        x = torch.relu(linear(x, w[f"w{i}"], w[f"d{i}"]))  # [P, previous] -> [P, dense_i]
        hidden.append(x)
    out = linear(x, w["wo"], w["do"])  # [P, last dense] -> [P, 6]
    if not trace:
        return out
    return out, {"conv1": maps[0], "conv2": maps[1], "enemies": enemies, "dense1": hidden[0], "dense2": hidden[1], "out": out}


forward = torch.no_grad()(forward_grad)  # evolution never needs gradients; bc.py does


_BITS = None


def to_buttons(logits: torch.Tensor):
    global _BITS
    if _BITS is None or _BITS.device != logits.device:
        _BITS = torch.tensor(L.BUTTON_BITS, device=logits.device, dtype=torch.int32)
    return ((logits > 0).int() * _BITS).sum(1).to(torch.uint8).cpu().numpy()
