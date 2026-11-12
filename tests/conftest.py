import pytest

from simulation.room import Room


@pytest.fixture
def box_room() -> Room:
    return Room.model_validate(
        {
            "id": "box",
            "name": "Box",
            "footprint": [[0, 0], [4, 0], [4, 3], [0, 3]],
            "height_m": 2.5,
            "supplies": [
                {
                    "name": "Supply",
                    "centre": [1, 1.5, 2.5],
                    "size": [0.5, 0.5, 0],
                    "flow_m3_h": 360,
                    "temperature_c": 15,
                }
            ],
            "returns": [
                {"name": "Return", "centre": [3.5, 1.5, 2.5], "size": [0.5, 0.5, 0]}
            ],
            "fans": [
                {
                    "name": "Fan",
                    "centre": [2, 1.5, 2.2],
                    "diameter_m": 0.3,
                    "flow_m3_h": 600,
                }
            ],
            "obstacles": [
                {"name": "Table", "centre": [2, 1.5, 0.4], "size": [1, 1, 0.8]}
            ],
            "people": [
                {
                    "name": "People",
                    "centre": [2, 1.5, 0.6],
                    "size": [2, 2, 1.2],
                    "count": 4,
                }
            ],
            "heat_sources": [
                {
                    "name": "Lights",
                    "kind": "lights",
                    "centre": [2, 1.5, 2.4],
                    "size": [3, 2, 0.1],
                    "watts": 100,
                },
                {
                    "name": "Laptop",
                    "kind": "equipment",
                    "centre": [2, 1.5, 0.9],
                    "size": [0.3, 0.3, 0.05],
                    "watts": 60,
                },
            ],
            "external_walls": [
                {"edge": 0, "u_value": 0.5, "window_fraction": 0.5, "solar_w": 200}
            ],
        }
    )
