"""Fan thrust from a measured centreline speed (part 04).

A round jet's centreline speed decays as u_c(x) = B U0 D / x, with B about 5.8
[Hussein94] (to verify against the paper), where U0 is the equivalent uniform
exit speed over diameter D. Thrust is T = rho U0^2 pi D^2 / 4, so from a speed
u_c measured at a distance x of 1 to 2 m:

    T = rho (pi / 4) (u_c x / B)^2

The pi / 4 matters: leaving it out changes thrust by about 27 %. Record what
each calibration was based on: calibrating to one figure can fit an assumed
input (README, risks).
"""

import argparse
import math

from simulation.constants import AIR_DENSITY_KG_M3

JET_DECAY_B = 5.8


def thrust_from_centreline(
    speed_m_s: float, distance_m: float, decay: float = JET_DECAY_B
) -> float:
    """Return the thrust (N) giving `speed_m_s` on the jet axis at `distance_m`."""
    if speed_m_s <= 0 or distance_m <= 0:
        raise ValueError("speed and distance must be positive")
    return AIR_DENSITY_KG_M3 * math.pi / 4 * (speed_m_s * distance_m / decay) ** 2


def centreline_speed(
    thrust_n: float, distance_m: float, decay: float = JET_DECAY_B
) -> float:
    """Return the centreline speed a thrust gives at a distance (the inverse)."""
    return decay * math.sqrt(thrust_n / (AIR_DENSITY_KG_M3 * math.pi / 4)) / distance_m


def main() -> None:
    """Print the thrust for a measured speed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("speed", type=float, help="Measured centreline speed, m/s")
    parser.add_argument("distance", type=float, help="Distance from the fan, m")
    args = parser.parse_args()
    print(f"thrust_n: {thrust_from_centreline(args.speed, args.distance):.4f}")


if __name__ == "__main__":
    main()
