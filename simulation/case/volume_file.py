"""Write and read the room's air as a volume: every (sampled) cell's T and U.

A volume file is gzip of:

- the magic bytes `HCSV`, then a little-endian uint32 header length;
- a JSON header: format version, grid lines (or the stride the cells were
  sampled at), the dense array shape, field names, temperature offset, and the
  iteration;
- one float16 array per field, dense over the sampled grid in label order
  (x fastest), with NaN where there is no air.

Temperature is stored as T - 25 °C: float16 then keeps 15 to 35 °C to within
0.004 K (plain °C would round by up to 0.016 K near 30 °C). Velocity is stored
as it is. The page reads it with a DataView; nothing here needs a library.
"""

import gzip
import json
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

MAGIC = b"HCSV"
VOLUME_FORMAT = 1
TEMPERATURE_OFFSET_C = 25.0
FIELDS = ("T", "Ux", "Uy", "Uz")


@dataclass(frozen=True)
class Volume:
    """Dense fields on a (sampled) structured grid, NaN outside the air."""

    x: NDArray[np.float64]
    y: NDArray[np.float64]
    z: NDArray[np.float64]
    temperature_c: NDArray[np.float64]
    velocity: NDArray[np.float64]
    iteration: int | None = None
    stride: int = 1

    @property
    def shape(self) -> tuple[int, int, int]:
        """Return the cell counts (nx, ny, nz) of the dense arrays."""
        return (len(self.x) - 1, len(self.y) - 1, len(self.z) - 1)


def write_volume(path: Path, volume: Volume) -> None:
    """Write a volume file (gzip)."""
    nx, ny, nz = volume.shape
    header = {
        "format": VOLUME_FORMAT,
        "shape": [nx, ny, nz],
        "x": [round(float(v), 5) for v in volume.x],
        "y": [round(float(v), 5) for v in volume.y],
        "z": [round(float(v), 5) for v in volume.z],
        "fields": list(FIELDS),
        "temperature_offset_c": TEMPERATURE_OFFSET_C,
        "iteration": volume.iteration,
        "stride": volume.stride,
    }
    encoded = json.dumps(header, separators=(",", ":")).encode()
    arrays = [
        volume.temperature_c - TEMPERATURE_OFFSET_C,
        volume.velocity[:, 0],
        volume.velocity[:, 1],
        volume.velocity[:, 2],
    ]
    with gzip.open(path, "wb", compresslevel=6) as file:
        file.write(MAGIC + struct.pack("<I", len(encoded)) + encoded)
        for array in arrays:
            file.write(np.asarray(array, dtype="<f2").tobytes())


def read_volume(path: Path) -> Volume:
    """Read a volume file.

    Raises:
        ValueError: Not a volume file, or a format this code can't read.
    """
    data = gzip.decompress(path.read_bytes())
    if data[:4] != MAGIC:
        raise ValueError(f"{path.name} isn't a volume file")
    (length,) = struct.unpack("<I", data[4:8])
    header = json.loads(data[8 : 8 + length])
    if header["format"] != VOLUME_FORMAT:
        raise ValueError(f"{path.name} is volume format {header['format']}")
    nx, ny, nz = header["shape"]
    cells = nx * ny * nz
    offset = 8 + length
    arrays = []
    for _ in header["fields"]:
        arrays.append(
            np.frombuffer(data, dtype="<f2", count=cells, offset=offset).astype(float)
        )
        offset += 2 * cells
    temperature, ux, uy, uz = arrays
    return Volume(
        x=np.asarray(header["x"]),
        y=np.asarray(header["y"]),
        z=np.asarray(header["z"]),
        temperature_c=temperature + header["temperature_offset_c"],
        velocity=np.column_stack([ux, uy, uz]),
        iteration=header["iteration"],
        stride=header["stride"],
    )
