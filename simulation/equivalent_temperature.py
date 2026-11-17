"""Equivalent temperature per body segment, and the votes it predicts (part 15, C105).

Car comfort is non-uniform and changing, so the industry scores the
equivalent temperature: "the uniform temperature of an imaginary enclosure with
air velocity equal to zero in which a person will exchange the same dry heat by
radiation and convection as in the actual non-uniform environment" [Nilsson and
Holmér 2002, via Hintea14]. Measured, it is a heated sensor's surface
temperature less its flux over a calibration coefficient, Teq = Ts - q / h_cal
(ISO 14505-2, whose dummy calibration constants we haven't bought).

Here each segment is a virtual sensor at a constant 200 W/m², the flux Rolle's
dummy runs at [Rolle22]: its surface temperature is solved from the local air,
mean radiant temperature and air speed, and its equivalent temperature is the
still, uniform surroundings in which it would lose the same flux at that surface
temperature. The calibration is then the model's own still-air coefficient, so
in still uniform air Teq is the air temperature, as the definition requires.

Convection: the larger of natural, 2.38 |Ts - Ta|^0.25, and forced, 12.1 sqrt(v)
(ISO 7730's forms, as in PMV). Radiation: a linear 4.7 W/m²K (to verify against
ASHRAE Fundamentals' value for a seated person).

Votes: Rolle's regressions of mean thermal vote on equivalent temperature per
segment (83 subjects, 0.72 clo; his Fig. 32), with comfort zones at votes of
±0.5 and ±1.5 [Rolle22]. The whole-body value is the segments' mean, as his
dummy's 16 sensors were averaged.
"""

from dataclasses import dataclass

from scipy.optimize import brentq

SENSOR_FLUX_W_M2 = 200.0
RADIATIVE_W_M2K = 4.7
VOTE_FITS = {
    "head": (0.1831, 4.031),
    "upper body": (0.1727, 3.992),
    "upper arms": (0.1793, 3.955),
    "hands": (0.1634, 3.653),
    "thighs": (0.1745, 4.29),
    "shins": (0.1418, 3.563),
    "feet": (0.129, 3.006),
    "whole body": (0.2029, 4.704),
}
"""Mean thermal vote = a Teq - b, per segment [Rolle22, Fig. 32]."""
SEGMENT_HEIGHTS = {
    "feet": (0.0, 0.15),
    "shins": (0.15, 0.45),
    "thighs": (0.45, 0.65),
    "hands": (0.65, 0.8),
    "upper arms": (0.8, 1.05),
    "upper body": (0.8, 1.05),
    "head": (1.05, 1.3),
}
"""Where each segment sits in a seated occupant's 1.3 m box, from its floor."""


def convection_w_m2k(surface_c: float, air_c: float, speed_m_s: float) -> float:
    """Return the convective coefficient: natural or forced, whichever is larger."""
    natural = 2.38 * abs(surface_c - air_c) ** 0.25
    forced = 12.1 * max(speed_m_s, 0.0) ** 0.5
    return max(natural, forced)


def sensor_surface_c(air_c: float, radiant_c: float, speed_m_s: float) -> float:
    """Return a 200 W/m² sensor's surface temperature in the local conditions."""

    def balance(surface: float) -> float:
        h = convection_w_m2k(surface, air_c, speed_m_s)
        loss = h * (surface - air_c) + RADIATIVE_W_M2K * (surface - radiant_c)
        return loss - SENSOR_FLUX_W_M2

    low = min(air_c, radiant_c)
    return brentq(balance, low, low + 200.0)


def equivalent_c(air_c: float, radiant_c: float, speed_m_s: float) -> float:
    """Return the equivalent temperature for local air, radiation and speed."""
    surface = sensor_surface_c(air_c, radiant_c, speed_m_s)

    def still(teq: float) -> float:
        h = convection_w_m2k(surface, teq, 0.0) + RADIATIVE_W_M2K
        return h * (surface - teq) - SENSOR_FLUX_W_M2

    return brentq(still, surface - 200.0, surface - 1e-6)


def vote(segment: str, teq_c: float) -> float:
    """Return the mean thermal vote a segment's equivalent temperature predicts."""
    a, b = VOTE_FITS[segment]
    return a * teq_c - b


def zone(predicted_vote: float) -> str:
    """Return Rolle's comfort zone for a vote: comfortable, tolerable or not."""
    size = abs(predicted_vote)
    if size <= 0.5:
        return "comfortable"
    if size <= 1.5:
        return "tolerable"
    return "uncomfortable"


@dataclass(frozen=True)
class SegmentComfort:
    """One segment's equivalent temperature and the vote it predicts."""

    segment: str
    teq_c: float
    vote: float
    zone: str


def segments(conditions: dict[str, tuple[float, float, float]]) -> list[SegmentComfort]:
    """Return each segment's comfort, and the whole body's, from (air, MRT, speed)."""
    found = []
    for name, (air, radiant, speed) in conditions.items():
        teq = equivalent_c(air, radiant, speed)
        v = vote(name, teq)
        found.append(SegmentComfort(name, round(teq, 2), round(v, 2), zone(v)))
    if found:
        whole = sum(s.teq_c for s in found) / len(found)
        v = vote("whole body", whole)
        found.append(
            SegmentComfort("whole body", round(whole, 2), round(v, 2), zone(v))
        )
    return found
