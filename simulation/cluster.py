"""Size a cluster run before starting it: nodes, hours, memory and cost (part 08).

Level C runs on AWS ParallelCluster with `hpc7g.16xlarge` nodes (64 cores,
128 GiB, EFA), started for the run and torn down after (decision 10), at about
one core per 50,000 to 100,000 cells. The time is the measured pace on the
laptop (5 µs of core time per cell and iteration, PR 12) and assumes a
Graviton core keeps it, which no run has checked yet; meshing is serial, on
one node, at the pace and memory the halls took (PR 13). The cost needs the
on-demand price per node-hour, which this code doesn't guess: pass it, or
the script looks it up in the AWS price list before asking to go ahead.
"""

import math
from dataclasses import asdict, dataclass

from simulation.case.resources import (
    CORE_SECONDS_PER_CELL_ITERATION,
    TYPICAL_ITERATIONS,
    estimate_peak_mb,
)

NODE_TYPE = "hpc7g.16xlarge"
NODE_CORES = 64
NODE_MEMORY_GB = 128
CELLS_PER_CORE = 75_000
MESH_SECONDS_PER_CELL = 3.3e-5
"""Serial meshing pace: the check-in zone (332,000 cells) took 10 s and the atrium
(599,000) 20 s, PR 13."""
MESH_BYTES_PER_CELL = 1_400
"""Meshing peak: the atrium's 806 MB for 599,000 cells, PR 13."""
STARTUP_HOURS = 0.25
"""Creating the cluster and starting the nodes, before any solving."""
RESTART_SECONDS = 7_200
"""Restart files about every two hours, so a lost node costs at most that."""


@dataclass(frozen=True)
class ClusterPlan:
    """What a run would take on the cluster."""

    cells: int
    nodes: int
    cores: int
    mesh_hours: float
    solve_hours: float
    hours: float
    node_hours: float
    mesh_memory_gb: float
    solve_memory_gb_per_node: float
    fits: bool
    price_per_node_hour: float | None
    cost: float | None

    def as_dict(self) -> dict:
        """Return the plan as plain numbers."""
        return asdict(self)

    def describe(self) -> str:
        """Return the plan in a sentence or two, for the confirmation prompt."""
        cost = (
            f", about {self.cost:,.0f} at {self.price_per_node_hour:g} a node-hour"
            if self.cost is not None
            else " (pass the node-hour price for a cost)"
        )
        fit = "" if self.fits else " It doesn't fit in the nodes' memory."
        return (
            f"{self.cells:,} cells on {self.nodes} {NODE_TYPE} nodes "
            f"({self.cores} cores): "
            f"about {self.hours:.1f} hours ({self.mesh_hours:.1f} meshing, "
            f"{self.solve_hours:.1f} solving), {self.node_hours:.0f} node-hours"
            f"{cost}.{fit}"
        )


def plan_cluster(
    cells: int,
    grid_cells: int | None = None,
    iterations: int = TYPICAL_ITERATIONS,
    price_per_node_hour: float | None = None,
    cells_per_core: int = CELLS_PER_CORE,
) -> ClusterPlan:
    """Return the nodes, hours, memory and (with a price) cost of a run.

    `cells` are the air cells the solver works on; `grid_cells`, all the cells
    the mesher builds before the solid is cut away (the same when not given).
    """
    built = grid_cells or cells
    nodes = max(1, math.ceil(cells / cells_per_core / NODE_CORES))
    cores = nodes * NODE_CORES
    mesh_hours = built * MESH_SECONDS_PER_CELL / 3600
    solve_hours = cells * iterations * CORE_SECONDS_PER_CELL_ITERATION / cores / 3600
    hours = STARTUP_HOURS + mesh_hours + solve_hours
    mesh_memory = built * MESH_BYTES_PER_CELL / 1e9
    solve_memory = estimate_peak_mb(cells, cores) / 1000 / nodes
    node_hours = nodes * hours
    return ClusterPlan(
        cells=cells,
        nodes=nodes,
        cores=cores,
        mesh_hours=round(mesh_hours, 2),
        solve_hours=round(solve_hours, 2),
        hours=round(hours, 2),
        node_hours=round(node_hours, 1),
        mesh_memory_gb=round(mesh_memory, 1),
        solve_memory_gb_per_node=round(solve_memory, 1),
        fits=max(mesh_memory, solve_memory) <= 0.8 * NODE_MEMORY_GB,
        price_per_node_hour=price_per_node_hour,
        cost=None if price_per_node_hour is None else node_hours * price_per_node_hour,
    )
