"""A 1D supply duct network: how the fan's air splits between diffusers (part 04).

Ducts don't split air in proportion to design flows: in [MED] the first of
four outlets got 12 % instead of 25 %. Each segment loses

    dp = (f L / D_h + sum K) rho v^2 / 2

with f from Haaland's explicit form of Colebrook (64 / Re when laminar) and
v the segment's own velocity, plus, at a branch take-off (`tee_branch`), a loss
referenced to the main duct's velocity just upstream, `K rho v_main^2 / 2`
(K about 1: turning into the branch loses the main's velocity head). Fast air
in the trunk near the fan therefore starves the first branches. Terminals end
at the room (0 Pa); a diffuser's own drop is a fitting on its segment.

Node pressures (total, Pa) and segment flows are solved together, Newton-like
(`scipy.optimize.root`), from mass balance at each node and the loss on each
segment. The fan gives a fixed flow or a curve of pressure against flow.
`balance` sets damper K on the terminal segments until every terminal is
within a tolerance of its design flow.
"""

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import root

from simulation.constants import AIR_DENSITY_KG_M3
from simulation.duct_models import DuctFitting, DuctNetwork, DuctSegment

AIR_VISCOSITY_M2_S = 1.5e-5
LAMINAR_RE = 2300.0
NOISE_SPEED_M_S = 5.0
"""Duct speed above which [MED] flags noise in occupied spaces."""
LOW_SHARE = 0.8
"""A terminal under 80 % of its design flow is flagged (part 04)."""


@dataclass(frozen=True)
class NetworkResult:
    """What the network gives: flow per terminal, fan pressure, duct speeds."""

    terminal_m3_s: dict[str, float]
    """By supply name."""
    fan_pa: float
    segment_m3_s: list[float]
    max_speed_m_s: float
    warnings: list[str]


def area_m2(segment: DuctSegment) -> float:
    """Return a segment's cross-section."""
    if segment.diameter_m:
        return math.pi * segment.diameter_m**2 / 4
    width, height = segment.size or (0.0, 0.0)
    return width * height


def hydraulic_diameter_m(segment: DuctSegment) -> float:
    """Return a segment's hydraulic diameter, 4 A / perimeter."""
    if segment.diameter_m:
        return segment.diameter_m
    width, height = segment.size or (0.0, 0.0)
    return 2 * width * height / (width + height)


def friction_factor(reynolds: float, relative_roughness: float) -> float:
    """Return the Darcy friction factor: Haaland's form of Colebrook, 64/Re laminar."""
    reynolds = max(reynolds, 1.0)
    if reynolds < LAMINAR_RE:
        return 64.0 / reynolds
    term = (relative_roughness / 3.7) ** 1.11 + 6.9 / reynolds
    return (-1.8 * math.log10(term)) ** -2


def segment_loss_pa(
    segment: DuctSegment,
    flow_m3_s: float,
    upstream_m3_s: float | None = None,
    upstream: DuctSegment | None = None,
) -> float:
    """Return the total-pressure loss along a segment at a flow (signed with it)."""
    area = area_m2(segment)
    diameter = hydraulic_diameter_m(segment)
    speed = abs(flow_m3_s) / area
    friction = friction_factor(
        speed * diameter / AIR_VISCOSITY_M2_S, segment.roughness_m / diameter
    )
    k_own = sum(f.k for f in segment.fittings if f.kind != "tee_branch")
    loss = (
        (friction * segment.length_m / diameter + k_own)
        * 0.5
        * AIR_DENSITY_KG_M3
        * speed**2
    )
    if upstream_m3_s is not None and upstream is not None:
        k_branch = sum(f.k for f in segment.fittings if f.kind == "tee_branch")
        main_speed = abs(upstream_m3_s) / area_m2(upstream)
        loss += k_branch * 0.5 * AIR_DENSITY_KG_M3 * main_speed**2
    return math.copysign(loss, flow_m3_s)


def solve(network: DuctNetwork, total_m3_s: float | None = None) -> NetworkResult:
    """Return the network's flows: at `total_m3_s` from the fan, or on its curve."""
    segments = network.segments
    terminals = {s.to for s in segments if s.terminal}
    nodes = sorted({s.start for s in segments} | {s.to for s in segments} - terminals)
    if network.fan_node not in nodes:
        raise ValueError(f"The fan node {network.fan_node} isn't in the network")
    node_index = {name: i for i, name in enumerate(nodes)}
    feeding = {s.to: i for i, s in enumerate(segments)}
    upstream = [
        feeding.get(s.start)
        if any(f.kind == "tee_branch" for f in s.fittings)
        else None
        for s in segments
    ]
    curve = network.fan_curve
    fixed = total_m3_s if curve is None else None
    if curve is None and fixed is None:
        raise ValueError("Give the fan's flow or a fan curve")

    def fan_flow(pressure: float) -> float:
        flows = [q / 3600 for q, _ in curve]
        pressures = [p for _, p in curve]
        # The curve falls with flow: interpolate flow against rising pressure.
        order = np.argsort(pressures)
        return float(
            np.interp(pressure, np.take(pressures, order), np.take(flows, order))
        )

    count = len(segments)

    def residuals(x: np.ndarray) -> np.ndarray:
        flows, pressures = x[:count], x[count:]

        def pressure(name: str) -> float:
            return 0.0 if name in terminals else pressures[node_index[name]]

        out = np.zeros(count + len(nodes))
        scale = 100.0
        for i, s in enumerate(segments):
            j = upstream[i]
            loss = segment_loss_pa(
                s,
                flows[i],
                None if j is None else flows[j],
                None if j is None else segments[j],
            )
            out[i] = (pressure(s.start) - pressure(s.to) - loss) / scale
        balance = np.zeros(len(nodes))
        for i, s in enumerate(segments):
            if s.start in node_index:
                balance[node_index[s.start]] += flows[i]
            if s.to in node_index:
                balance[node_index[s.to]] -= flows[i]
        fan = node_index[network.fan_node]
        supplied = fixed if fixed is not None else fan_flow(pressures[fan])
        balance[fan] -= supplied
        out[count:] = balance * 100.0
        return out

    guess_total = fixed if fixed is not None else max(q for q, _ in curve) / 3600 / 2
    first = [guess_total / max(len(terminals), 1)] * count
    guess = np.concatenate([first, np.full(len(nodes), 100.0)])
    solution = root(residuals, guess, method="hybr", options={"maxfev": 20000})
    if not solution.success or np.max(np.abs(residuals(solution.x))) > 1e-6:
        solution = root(residuals, guess, method="lm", options={"maxiter": 20000})
    if np.max(np.abs(residuals(solution.x))) > 1e-4:
        raise ValueError(f"The duct network didn't solve: {solution.message}")
    flows = solution.x[:count]
    pressures = solution.x[count:]
    by_terminal = {s.to: float(flows[i]) for i, s in enumerate(segments) if s.terminal}
    speeds = [abs(q) / area_m2(s) for q, s in zip(flows, segments, strict=True)]
    warnings = []
    fastest = max(speeds)
    if fastest > NOISE_SPEED_M_S:
        warnings.append(
            f"Duct speed {fastest:.1f} m/s, over {NOISE_SPEED_M_S:g} m/s: noisy"
        )
    return NetworkResult(
        terminal_m3_s=by_terminal,
        fan_pa=float(pressures[node_index[network.fan_node]]),
        segment_m3_s=[float(q) for q in flows],
        max_speed_m_s=fastest,
        warnings=warnings,
    )


def balance(
    network: DuctNetwork,
    design_m3_s: dict[str, float],
    tolerance: float = 0.05,
    rounds: int = 60,
) -> DuctNetwork:
    """Return the network with damper K on each terminal so flows match design.

    Each round raises the damper on every terminal getting more than its share
    of the total, by the square of the ratio (loss goes with flow squared), the
    way dampers are set on site, until all are within `tolerance`.
    """
    total = sum(design_m3_s.values())
    current = network
    for _ in range(rounds):
        result = solve(current, total)
        ratios = {n: result.terminal_m3_s[n] / design_m3_s[n] for n in design_m3_s}
        lowest = min(ratios.values())
        if max(ratios.values()) / lowest - 1 <= tolerance:
            return current
        segments = []
        for s in current.segments:
            if s.terminal and s.to in ratios:
                extra = max(((ratios[s.to] / lowest) ** 2 - 1), 0.0) * _loss_k(s)
                damper = next((f for f in s.fittings if f.kind == "damper"), None)
                k = (damper.k if damper else 0.0) + 0.5 * extra
                fittings = [f for f in s.fittings if f.kind != "damper"]
                fittings.append(DuctFitting(kind="damper", k=k))
                s = s.model_copy(update={"fittings": fittings})
            segments.append(s)
        current = current.model_copy(update={"segments": segments})
    return current


def _loss_k(segment: DuctSegment) -> float:
    """Return a segment's K, friction included, to scale the damper by."""
    friction = 0.02 * segment.length_m / hydraulic_diameter_m(segment)
    return friction + sum(f.k for f in segment.fittings) + 1.0
