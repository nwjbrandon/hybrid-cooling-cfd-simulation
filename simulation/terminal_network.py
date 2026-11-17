"""Level A of the terminal: spaces as well-mixed zones joined by openings (part 08).

Each space is one zone, or two when it is taller than 6 m: an occupied zone up
to the highest supply or 2 m over the highest floor (at least 3 m), and a roof
zone above it, as stratified-zone models take the supply height to set the
stratification. A roof zone under 1 m deep is merged into one zone. The
unknowns are each space's pressure at height 0 and each zone's temperature;
heat and mass balances are solved together by Newton's method (SciPy's
`root`), the CONTAM approach [WangChen07]:

- **Openings.** The pressure on each side varies with height by its air's
  density, so the flow is integrated over the opening in horizontal strips,
  each an orifice `q = C_d dA sqrt(2 |dp| / rho)` (C_d 0.6). Air flows both
  ways when the pressures cross inside the opening; with the neutral plane at
  mid-height the strips add up to the exchange formula `(C_d / 3) W sqrt(g'
  H^3)` [LaneSerff87, KielWilson89] exactly, and a pressure difference alone
  gives `C_d A sqrt(2 dp / rho)`.
- **Mass.** Each space's supply less its return (`pressurisation_m3_h`) leaves
  through its openings. A space with no open connection has nothing to set its
  pressure, so it is held at 0.
- **Heat.** Each zone: internal gains, the envelope, the supply, air coming in
  through openings at the temperature of the zone it came from, and, in a tall
  space, air moving between the zones: the net flow up or down that the
  zone's mass balance needs, plus mixing both ways, a share of the supply
  (`mixing`). Convective gains stay in their zone; the radiant part of a roof
  zone's sources (lights) lands on the floor, in the occupied zone; sun through
  glass lands on the floor too.
- **CO2.** With the flows solved, one linear solve: people's CO2, the supply's
  recirculated share, and air carried in from each neighbour.

Where a space has a drill-down CFD run, its results replace the well-mixed
assumptions (C77, `DrillResult`): the occupied zone's temperature and CO2
against the exhaust's, the air beside each opening against the exhaust, and
the mixing between the occupied and roof zones. Running fans raise the inside
surface coefficient (C77): convection rises a median 47 % at top speed
[Solmaz26], applied to the convective part of ISO 6946's 7.7 W/m²K.
"""

import time
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import root

from simulation.constants import (
    AIR_CP_J_KG_K,
    AIR_DENSITY_KG_M3,
    AIR_EXPANSION_1_K,
    GRAVITY_M_S2,
    INSIDE_SURFACE_W_M2K,
    STILL_AIR_M_S,
    TALL_ROOM_M,
    TARGET_ROOM_C,
    TYPICAL_FAN_ZONE_M_S,
)
from simulation.energy_balance import zone_energy_balance
from simulation.loads import Loads, _face_area, resolve_loads
from simulation.mean_radiant import mean_radiant_c
from simulation.openings import DISCHARGE_COEFFICIENT
from simulation.room import Room
from simulation.room_comfort import room_comfort
from simulation.terminal import Link, ResolvedTerminal

RHO_CP = AIR_DENSITY_KG_M3 * AIR_CP_J_KG_K
REFERENCE_C = 20.0
STRIPS = 24
SMOOTH_PA = 1e-4
"""Pressure differences below this are smoothed so Newton's method has a slope."""
OCCUPIED_ABOVE_FLOOR_M = 2.0
LOWEST_SPLIT_M = 3.0
THINNEST_ROOF_M = 1.0
DEFAULT_MIXING = 50.0
"""Air mixed between a tall space's occupied and roof zones, as a share of its
supply, until a drill-down measures it. Fitted to the arrival hall's drill-down
(8 m, nozzles at 4 m): 61 and 46 on two passes, a roof only 0.2 K over the
occupied zone, so the zones are nearly mixed (PR 14). A hall built to stratify
(the departure hall) will be warmer up than this says until it is drilled."""
FIT_PASSES, FIT_K = 15, 0.01
FAN_CONVECTION_RISE = 0.47
"""Rise in inside convection with fans at top speed, median [Solmaz26]."""
INSIDE_CONVECTION_W_M2K = 2.5
"""The convective part of the inside surface coefficient, horizontal heat flow
(ISO 6946); the rest of the 7.7 W/m²K is radiation."""


@dataclass
class DrillResult:
    """What a drill-down CFD run tells the network about its space (C77)."""

    run_id: str
    occupied_share: float
    """(occupied - supply) / (exhaust - supply) in the CFD."""
    co2_share: float
    """Occupied CO2 over the exhaust's, both above outdoor."""
    side_k: dict[str, float] = field(default_factory=dict)
    """Air beside each opening less the exhaust, K, by opening name."""
    roof_rise_k: float | None = None
    """Roof zone less occupied zone, mean of the CFD's height bands."""
    exhaust_c: float | None = None
    occupied_c: float | None = None
    opening_flows: dict[str, float] = field(default_factory=dict)
    """The CFD's exchange through each opening, m³/s each way."""


@dataclass
class Zone:
    """A well-mixed zone: one space's whole volume, or its occupied or roof part."""

    space: str
    part: str
    low_m: float
    high_m: float
    supply_m3_s: float = 0.0
    supply_heat: float = 0.0
    """Sum of supply flow times temperature, m³/s °C."""
    return_m3_s: float = 0.0
    gains_w: float = 0.0
    conductance_w_k: float = 0.0
    co2_m3_s: float = 0.0


@dataclass
class SpaceResult:
    """The network's answer for one space."""

    id: str
    name: str
    room_c: float
    """The occupied zone's temperature (the CFD's share where drilled)."""
    mixed_c: float
    roof_c: float | None
    supply_c: float
    load_w: float
    capacity_w: float
    spare_w: float
    pmv_still: float
    pmv_fans: float | None
    co2_ppm: float
    pressure_pa: float
    drilled: str | None
    flag: str


@dataclass
class LinkResult:
    """The flows through one connection."""

    name: str
    a: str
    b: str
    a_to_b_m3_s: float
    b_to_a_m3_s: float
    neutral_plane_m: float | None
    heat_to_a_w: float


@dataclass
class NetworkResult:
    """Every space and connection, and how the solve went."""

    spaces: list[SpaceResult]
    links: list[LinkResult]
    converged: bool
    iterations: int
    seconds: float
    outdoor_c: float
    total_load_w: float
    zones: dict[str, list[float]] = field(default_factory=dict)
    co2: dict[str, list[float]] = field(default_factory=dict)

    def space(self, space_id: str) -> SpaceResult:
        """Return one space's result.

        Raises:
            KeyError: No such space.
        """
        for s in self.spaces:
            if s.id == space_id:
                return s
        raise KeyError(space_id)


def density_ratio(temperature_c: np.ndarray | float) -> np.ndarray | float:
    """Return rho / rho_ref, Boussinesq, as the CFD takes it."""
    return 1 - AIR_EXPANSION_1_K * (np.asarray(temperature_c) - REFERENCE_C)


class Network:
    """The terminal's zones and openings, ready to solve."""

    def __init__(
        self,
        terminal: ResolvedTerminal,
        drills: dict[str, DrillResult] | None = None,
    ) -> None:
        """Build zones from each space's loads and links from its connections."""
        self.terminal = terminal
        self.drills = drills or {}
        self.space_ids = [s.id for s in terminal.terminal.spaces]
        self.index = {sid: i for i, sid in enumerate(self.space_ids)}
        self.outdoor_c = terminal.outdoor_c
        self.loads: dict[str, Loads] = {}
        self.zones: list[Zone] = []
        self.lower: list[int] = []
        self.upper: list[int] = []
        self.split: list[float] = []
        self.mixing: list[float] = []
        self.supply_c: list[float] = []
        self.oa_share: list[float] = []
        for space in terminal.terminal.spaces:
            self._add_space(space.id, space.origin[2])
        self._build_links()

    # --- building -----------------------------------------------------------

    def _add_space(self, space_id: str, z0: float) -> None:
        room = self.terminal.rooms[space_id]
        scenario = self.terminal.scenarios[space_id]
        loads = resolve_loads(room, scenario)
        self.loads[space_id] = loads
        local_split = occupied_top_m(room)
        tall = local_split is not None
        split = z0 + local_split if local_split is not None else np.inf
        local_split = np.inf if local_split is None else local_split
        low = Zone(space_id, "occupied" if tall else "room", z0, z0 + room.height_m)
        parts = [low]
        if tall:
            low.high_m = split
            parts.append(Zone(space_id, "roof", split, z0 + room.height_m))

        def part(z_local: float) -> Zone:
            return parts[-1] if z_local > local_split else parts[0]

        for s in loads.supplies:
            zone = parts[0]  # the split is at or above every supply
            zone.supply_m3_s += s.flow_m3_s
            zone.supply_heat += s.flow_m3_s * s.temperature_c
        for heat in loads.heat:
            zone = part(heat.centre[2])
            zone.gains_w += heat.convective_w
            parts[0].gains_w += heat.radiant_w  # lands on the floor
        surface = _surface_factor(room, bool(loads.fans))
        for wall in loads.walls:
            parts[0].gains_w += wall.solar_w
            ua = wall.conductance_w_k * surface
            if tall:
                share = local_split / room.height_m
                parts[0].conductance_w_k += ua * share
                parts[1].conductance_w_k += ua * (1 - share)
            else:
                parts[0].conductance_w_k += ua
        for group in loads.people:
            part(group.centre[2]).co2_m3_s += group.co2_m3_s
        supply = loads.supply_flow_m3_s()
        pressurisation = (
            self.terminal.space(space_id).pressurisation_m3_h / 3600 if supply else 0
        )
        returned = max(supply - pressurisation, 0.0)
        weights = _return_weights(room)
        if weights:
            total = sum(w for _, w in weights)
            for z_local, w in weights:
                part(z_local).return_m3_s += returned * w / total
        first = len(self.zones)
        self.zones.extend(parts)
        self.lower.append(first)
        self.upper.append(first + len(parts) - 1)
        self.split.append(split)
        mixing = self.terminal.mixing.get(space_id)
        self.mixing.append(
            (DEFAULT_MIXING if mixing is None else mixing) * supply if tall else 0.0
        )
        self.supply_c.append(
            sum(s.flow_m3_s * s.temperature_c for s in loads.supplies) / supply
            if supply
            else self.outdoor_c
        )
        self.oa_share.append(scenario.outdoor_air_fraction)

    def _build_links(self) -> None:
        heights, widths, sides_a, sides_b, names = [], [], [], [], []
        self.link_list: list[Link] = []
        origins = {s.id: s.origin for s in self.terminal.terminal.spaces}
        for link in self.terminal.links:
            opening = link.a.opening
            width = opening.width_m() * link.open_fraction
            if width <= 0 or opening.state != "open":
                continue
            z0 = origins[link.a.space][2]
            bottom = z0 + opening.centre[2] - opening.height_m() / 2
            dz = opening.height_m() / STRIPS
            heights.append(bottom + dz * (np.arange(STRIPS) + 0.5))
            widths.append(width * dz)
            sides_a.append(self.index[link.a.space])
            sides_b.append(
                self.index[link.b.space] if link.b is not None else len(self.space_ids)
            )
            names.append(
                (
                    link.a.opening.name,
                    link.b.opening.name if link.b is not None else None,
                )
            )
            self.link_list.append(link)
        n = len(heights)
        self.z = np.array(heights).reshape(n, STRIPS)
        self.area = np.array(widths).reshape(n, 1) * np.ones((1, STRIPS))
        self.side_a = np.array(sides_a, dtype=int)
        self.side_b = np.array(sides_b, dtype=int)
        self.opening_names = names
        self.free = _free_pressures(len(self.space_ids), self.side_a, self.side_b)

    # --- solving ------------------------------------------------------------

    def _state(self, x: np.ndarray):
        n = len(self.space_ids)
        pressure = np.append(x[:n] * self.free, 0.0)
        temps = x[n:]
        return pressure, temps

    def _zone_at(self, space: np.ndarray, z: np.ndarray) -> np.ndarray:
        """Return the zone index of each space at each height (outdoors: -1)."""
        n = len(self.space_ids)
        out = space >= n
        safe = np.where(out, 0, space)
        lower = np.asarray(self.lower)[safe]
        upper = np.asarray(self.upper)[safe]
        split = np.asarray(self.split)[safe]
        zone = np.where(z >= split, upper, lower)
        return np.where(out, -1, zone)

    def _side_temperature(
        self, temps: np.ndarray, space: np.ndarray, zone: np.ndarray, which: int
    ) -> np.ndarray:
        values = np.where(zone >= 0, temps[np.maximum(zone, 0)], self.outdoor_c)
        offsets = np.zeros(len(self.link_list))
        for k, link in enumerate(self.link_list):
            side = link.a if which == 0 else link.b
            if side is None:
                continue
            drill = self.drills.get(side.space)
            if drill is not None:
                offsets[k] = drill.side_k.get(side.opening.name, 0.0)
        return values + offsets[:, None]

    def _pressure_at(
        self, pressure: np.ndarray, temps: np.ndarray, space: np.ndarray, z: np.ndarray
    ) -> np.ndarray:
        """Return each side's static pressure at height z, Pa above a common datum."""
        n = len(self.space_ids)
        out = space >= n
        safe = np.where(out, 0, space)
        lower_t = temps[np.asarray(self.lower)[safe]]
        upper_t = temps[np.asarray(self.upper)[safe]]
        split = np.asarray(self.split)[safe]
        below = np.minimum(z, split)
        above = np.maximum(z - split, 0.0)
        head = density_ratio(lower_t) * below + density_ratio(upper_t) * above
        head = np.where(out, density_ratio(self.outdoor_c) * z, head)
        return pressure[space] - AIR_DENSITY_KG_M3 * GRAVITY_M_S2 * head

    def strip_flows(self, x: np.ndarray):
        """Return each strip's flow a to b (m³/s) and its source temperature."""
        pressure, temps = self._state(x)
        a = np.broadcast_to(self.side_a[:, None], self.z.shape)
        b = np.broadcast_to(self.side_b[:, None], self.z.shape)
        zone_a, zone_b = self._zone_at(a, self.z), self._zone_at(b, self.z)
        ta = self._side_temperature(temps, a, zone_a, 0)
        tb = self._side_temperature(temps, b, zone_b, 1)
        dp = self._pressure_at(pressure, temps, a, self.z) - self._pressure_at(
            pressure, temps, b, self.z
        )
        speed = np.sqrt(2 / AIR_DENSITY_KG_M3) * dp / (dp**2 + SMOOTH_PA**2) ** 0.25
        q = DISCHARGE_COEFFICIENT * self.area * speed
        return q, dp, zone_a, zone_b, ta, tb

    def residuals(self, x: np.ndarray) -> np.ndarray:
        """Return the mass balance of each space and the heat balance of each zone."""
        n = len(self.space_ids)
        _, temps = self._state(x)
        q, _, zone_a, zone_b, ta, tb = self.strip_flows(x)
        zones = len(self.zones)
        net_in = np.zeros(zones)
        heat = np.zeros(zones)
        forward, backward = np.maximum(q, 0), np.maximum(-q, 0)
        # a to b: out of zone_a at its side temperature, into zone_b.
        inside_a, inside_b = zone_a >= 0, zone_b >= 0
        np.add.at(net_in, zone_a[inside_a], -q[inside_a])
        np.add.at(net_in, zone_b[inside_b], q[inside_b])
        za, zb = np.maximum(zone_a, 0), np.maximum(zone_b, 0)
        gain_b = RHO_CP * forward * (ta - temps[zb])
        gain_a = RHO_CP * backward * (tb - temps[za])
        # Air leaving at a side temperature other than its zone's (drilled spaces).
        gain_a -= RHO_CP * forward * (ta - temps[za])
        gain_b -= RHO_CP * backward * (tb - temps[zb])
        np.add.at(heat, zone_b[inside_b], gain_b[inside_b])
        np.add.at(heat, zone_a[inside_a], gain_a[inside_a])
        mass = np.zeros(n)
        for i, zone in enumerate(self.zones):
            s = self.index[zone.space]
            supply_t = zone.supply_heat / zone.supply_m3_s if zone.supply_m3_s else 0
            heat[i] += (
                zone.gains_w
                + zone.conductance_w_k * (self.outdoor_c - temps[i])
                + RHO_CP * zone.supply_m3_s * (supply_t - temps[i])
            )
            net_in[i] += zone.supply_m3_s - zone.return_m3_s
            mass[s] += net_in[i] if self.lower[s] == self.upper[s] else 0.0
        for s in range(n):
            lo, hi = self.lower[s], self.upper[s]
            if lo == hi:
                continue
            up = net_in[lo]  # what the occupied zone doesn't take, rises
            mass[s] = net_in[lo] + net_in[hi]
            rising = _positive(up)
            falling = _positive(-up)
            mix = self.mixing[s]
            heat[hi] += RHO_CP * (rising + mix) * (temps[lo] - temps[hi])
            heat[lo] += RHO_CP * (falling + mix) * (temps[hi] - temps[lo])
        scale = max(sum(z.supply_m3_s for z in self.zones), 1.0)
        mass_residual = np.where(self.free, mass / scale, x[:n])
        return np.concatenate([mass_residual, heat / (RHO_CP * scale)])

    def initial(self) -> np.ndarray:
        """Start from each space's own well-mixed estimate and equal pressures."""
        temps = []
        for sid in self.space_ids:
            try:
                start = zone_energy_balance(self.loads[sid]).room_c
            except ValueError:
                start = self.outdoor_c
            lo, hi = self.lower[self.index[sid]], self.upper[self.index[sid]]
            temps.extend([start] * (hi - lo + 1))
        return np.concatenate([np.zeros(len(self.space_ids)), temps])

    def solve(self) -> NetworkResult:
        """Solve the network and report every space and connection.

        A drilled tall space's mixing is refitted after each solve so that its
        roof zone sits above its occupied zone by what the CFD found, to
        0.01 K.
        """
        started = time.perf_counter()
        x = self.initial()
        evaluations = 0
        fitted = [
            self.index[sid]
            for sid, drill in self.drills.items()
            if drill.roof_rise_k is not None
            and sid in self.index
            and self.lower[self.index[sid]] != self.upper[self.index[sid]]
        ]
        for _ in range(FIT_PASSES if fitted else 1):
            x, converged, count = self._solve_from(x)
            evaluations += count
            if not converged or all([self._fit_mixing(s, x) for s in fitted]):
                break
        self.x = x
        result = self._report(x, converged, evaluations)
        result.seconds = time.perf_counter() - started
        return result

    def _solve_from(self, x0: np.ndarray) -> tuple[np.ndarray, bool, int]:
        solution = root(self.residuals, x0, method="hybr", options={"xtol": 1e-10})
        x = solution.x
        if solution.success or np.max(np.abs(self.residuals(x))) < 1e-6:
            return x, True, int(solution.nfev)
        retry = root(self.residuals, x0, method="lm")
        ok = bool(np.max(np.abs(self.residuals(retry.x))) < 1e-6)
        return retry.x, ok, int(solution.nfev + retry.nfev)

    def _fit_mixing(self, s: int, x: np.ndarray) -> bool:
        """Set a drilled tall space's mixing for the CFD's roof rise (C77).

        Returns whether the rise already matches.
        """
        drill = self.drills[self.space_ids[s]]
        _, temps = self._state(x)
        lo, hi = self.lower[s], self.upper[s]
        rise = temps[hi] - temps[lo]
        target = drill.roof_rise_k or 0.0
        if abs(rise) < 1e-6 or target <= 0.05 or abs(rise - target) < FIT_K:
            return True
        up = self._occupied_net_in(x, s)
        carried = _positive(up) + self.mixing[s]
        # The roof zone's other heat is balanced by what the exchange carries.
        needed = carried * rise / target - _positive(up)
        self.mixing[s] = max(float(needed), 0.0)
        return False

    def _occupied_net_in(self, x: np.ndarray, s: int) -> float:
        q, _, zone_a, zone_b, _, _ = self.strip_flows(x)
        lo = self.lower[s]
        zone = self.zones[lo]
        return float(
            zone.supply_m3_s
            - zone.return_m3_s
            - q[zone_a == lo].sum()
            + q[zone_b == lo].sum()
        )

    # --- reporting ----------------------------------------------------------

    def _report(self, x: np.ndarray, converged: bool, evaluations: int):
        pressure, temps = self._state(x)
        q, dp, zone_a, zone_b, _ta, tb = self.strip_flows(x)
        co2 = self._co2(x, q, zone_a, zone_b)
        links = []
        for k, link in enumerate(self.link_list):
            forward, backward = q[k][q[k] > 0].sum(), -q[k][q[k] < 0].sum()
            # Heat brought into side a: air coming in less the air it displaces.
            own = temps[np.maximum(zone_a[k], 0)]
            heat = RHO_CP * (np.maximum(-q[k], 0) * (tb[k] - own)).sum()
            links.append(
                LinkResult(
                    name=link.name,
                    a=link.a.space,
                    b=link.b.space if link.b else "outdoors",
                    a_to_b_m3_s=round(float(forward), 4),
                    b_to_a_m3_s=round(float(backward), 4),
                    neutral_plane_m=_neutral(self.z[k], dp[k]),
                    heat_to_a_w=round(float(heat)),
                )
            )
        spaces = [
            self._space_result(sid, temps, co2, pressure) for sid in self.space_ids
        ]
        return NetworkResult(
            spaces=spaces,
            links=links,
            converged=converged,
            iterations=evaluations,
            seconds=0.0,
            outdoor_c=self.outdoor_c,
            total_load_w=round(sum(s.load_w for s in spaces)),
            zones={
                sid: [
                    round(float(temps[i]), 3)
                    for i in range(self.lower[s], self.upper[s] + 1)
                ]
                for s, sid in enumerate(self.space_ids)
            },
            co2={
                sid: [
                    round(float(co2[i]), 1)
                    for i in range(self.lower[s], self.upper[s] + 1)
                ]
                for s, sid in enumerate(self.space_ids)
            },
        )

    def _space_result(self, sid, temps, co2, pressure) -> SpaceResult:
        s = self.index[sid]
        room = self.terminal.rooms[sid]
        scenario = self.terminal.scenarios[sid]
        loads = self.loads[sid]
        lo, hi = self.lower[s], self.upper[s]
        zones = self.zones[lo : hi + 1]
        returned = sum(z.return_m3_s for z in zones)
        return_c = (
            sum(z.return_m3_s * temps[lo + i] for i, z in enumerate(zones)) / returned
            if returned
            else float(temps[lo])
        )
        supply = loads.supply_flow_m3_s()
        supply_c = self.supply_c[s]
        load = RHO_CP * supply * (return_c - supply_c)
        capacity = RHO_CP * supply * (TARGET_ROOM_C - supply_c)
        drill = self.drills.get(sid)
        mixed = float(temps[lo])
        occupied = mixed
        co2_occupied = float(co2[lo])
        if drill is not None:
            occupied = supply_c + drill.occupied_share * (return_c - supply_c)
            co2_return = (
                sum(z.return_m3_s * co2[lo + i] for i, z in enumerate(zones)) / returned
                if returned
                else co2_occupied
            )
            co2_occupied = drill.co2_share * co2_return
        radiant = mean_radiant_c(room, self.outdoor_c, occupied)
        speeds = [STILL_AIR_M_S] + ([TYPICAL_FAN_ZONE_M_S] if loads.fans else [])
        comfort = room_comfort(
            [occupied] * len(speeds),
            radiant,
            speeds,
            scenario.rh_pct,
            scenario.met,
            scenario.clo,
        )
        pmv_still = float(comfort.pmv_adjusted[0])
        pmv_fans = float(comfort.pmv_adjusted[1]) if loads.fans else None
        return SpaceResult(
            id=sid,
            name=room.name,
            room_c=round(occupied, 2),
            mixed_c=round(mixed, 2),
            roof_c=round(float(temps[hi]), 2) if hi != lo else None,
            supply_c=round(supply_c, 2),
            load_w=round(load),
            capacity_w=round(capacity),
            spare_w=round(capacity - load),
            pmv_still=round(pmv_still, 2),
            pmv_fans=None if pmv_fans is None else round(pmv_fans, 2),
            co2_ppm=round(scenario.outdoor_co2_ppm + co2_occupied),
            pressure_pa=round(float(pressure[s]), 4),
            drilled=drill.run_id if drill else None,
            flag=_flag(
                occupied,
                capacity - load,
                pmv_fans if pmv_fans is not None else pmv_still,
            ),
        )

    def _co2(self, x, q, zone_a, zone_b) -> np.ndarray:
        """Solve each zone's CO2 above outdoor, ppm, with the flows fixed."""
        _, _temps = self._state(x)
        zones = len(self.zones)
        matrix = np.zeros((zones, zones))
        source = np.zeros(zones)
        for k in range(q.shape[0]):
            for j in range(q.shape[1]):
                flow, za, zb = q[k, j], zone_a[k, j], zone_b[k, j]
                src, dst = (za, zb) if flow > 0 else (zb, za)
                flow = abs(flow)
                if src >= 0:
                    matrix[src, src] -= flow
                if dst >= 0 and src >= 0:
                    matrix[dst, src] += flow
        net = np.zeros(zones)
        for k in range(q.shape[0]):
            np.add.at(net, zone_a[k][zone_a[k] >= 0], -q[k][zone_a[k] >= 0])
            np.add.at(net, zone_b[k][zone_b[k] >= 0], q[k][zone_b[k] >= 0])
        for i, zone in enumerate(self.zones):
            source[i] -= zone.co2_m3_s * 1e6
            matrix[i, i] -= zone.return_m3_s
            net[i] += zone.supply_m3_s - zone.return_m3_s
        for s in range(len(self.space_ids)):
            lo, hi = self.lower[s], self.upper[s]
            members = range(lo, hi + 1)
            returned = sum(self.zones[i].return_m3_s for i in members)
            recirculated = 1 - self.oa_share[s]
            for i in members:
                supply = self.zones[i].supply_m3_s * recirculated
                if returned:
                    for j in members:
                        matrix[i, j] += supply * self.zones[j].return_m3_s / returned
                else:
                    matrix[i, lo] += supply
            if lo != hi:
                up = net[lo]
                mix = self.mixing[s]
                rising, falling = max(up, 0) + mix, max(-up, 0) + mix
                matrix[lo, lo] -= rising
                matrix[hi, lo] += rising
                matrix[hi, hi] -= falling
                matrix[lo, hi] += falling
        for i in range(zones):
            if matrix[i, i] == 0:
                matrix[i, i] = -1.0  # no air through it: hold at outdoor
        return np.linalg.solve(matrix, source)


def solve_network(
    terminal: ResolvedTerminal, drills: dict[str, DrillResult] | None = None
) -> NetworkResult:
    """Solve the terminal's network once."""
    return Network(terminal, drills).solve()


def occupied_top_m(room: Room) -> float | None:
    """Return where a tall room's occupied zone ends, or None for one zone."""
    if room.height_m <= TALL_ROOM_M:
        return None
    floor = max(f[0] for f in room.floors())
    top = max(
        [LOWEST_SPLIT_M, floor + OCCUPIED_ABOVE_FLOOR_M]
        + [s.centre[2] for s in room.supplies]
    )
    return None if top > room.height_m - THINNEST_ROOF_M else top


def _free_pressures(n: int, side_a: np.ndarray, side_b: np.ndarray) -> np.ndarray:
    """Return which spaces' pressures are solved; the rest are held at 0.

    A group of spaces joined to each other but not to outdoors has no pressure
    level of its own, so its first space is held at 0 (and a space with no
    open connection at all likewise).
    """
    group = list(range(n + 1))  # n is outdoors

    def find(i: int) -> int:
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for a, b in zip(side_a, side_b, strict=True):
        group[find(int(a))] = find(int(b))
    free = np.ones(n, dtype=bool)
    pinned: set[int] = set()
    for i in range(n):
        root_i = find(i)
        if root_i != find(n) and root_i not in pinned:
            pinned.add(root_i)
            free[i] = False
    return free


def _positive(value: float) -> float:
    """Return max(value, 0), smoothed near 0 so the Jacobian is continuous."""
    small = 1e-4
    return 0.5 * (value + (value * value + small * small) ** 0.5)


def _neutral(z: np.ndarray, dp: np.ndarray) -> float | None:
    for k in range(1, len(dp)):
        if (dp[k - 1] < 0) != (dp[k] < 0):
            share = dp[k - 1] / (dp[k - 1] - dp[k])
            return round(float(z[k - 1] + share * (z[k] - z[k - 1])), 2)
    return None


def _return_weights(room: Room) -> list[tuple[float, float]]:
    """Return each return grille's height and its share weight (flow or area)."""
    if not room.returns:
        return []
    if all(r.flow_m3_h for r in room.returns):
        return [(r.centre[2], float(r.flow_m3_h or 0)) for r in room.returns]
    return [(r.centre[2], _face_area(r.size)) for r in room.returns]


def _surface_factor(room: Room, fans: bool) -> float:
    """Return how much running fans raise the envelope's conductance (C77)."""
    if not fans or not room.external_walls:
        return 1.0
    inside = INSIDE_SURFACE_W_M2K + FAN_CONVECTION_RISE * INSIDE_CONVECTION_W_M2K
    before = after = 0.0
    for wall in room.external_walls:
        area = room.edge_length_m(wall.edge) * room.height_m
        for u, share in (
            (wall.u_value, 1 - wall.window_fraction),
            (wall.window_u_value, wall.window_fraction),
        ):
            before += u * area * share
            raised = 1 / (1 / u - 1 / INSIDE_SURFACE_W_M2K + 1 / inside)
            after += raised * area * share
    return after / before if before else 1.0


def _flag(room_c: float, spare_w: float, pmv: float) -> str:
    if spare_w < 0 or room_c > TARGET_ROOM_C:
        return "short"
    if pmv > 0.5:
        return "warm"
    if pmv < -0.5:
        return "cool"
    return "ok"
