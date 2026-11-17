"""What a room file says about its supply ducts (part 04): segments, fittings, fan."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class DuctFitting(BaseModel):
    """A local loss, K times the velocity head.

    `tee_branch` is referenced to the main duct's velocity just upstream of the
    take-off; every other kind to the segment's own velocity. Typical K: bend
    0.2-0.4, tee straight-through 0.1-0.3, tee branch about 1, diffuser 1-2.
    """

    kind: Literal["bend", "tee_straight", "tee_branch", "damper", "diffuser", "other"]
    k: float = Field(ge=0)


class DuctSegment(BaseModel):
    """A run of duct from one node to another (or to a supply, by its name)."""

    start: str = Field(alias="from")
    to: str
    length_m: float = Field(ge=0)
    diameter_m: float | None = Field(default=None, gt=0)
    size: tuple[float, float] | None = Field(
        default=None, description="Width x height of a rectangular duct, m"
    )
    roughness_m: float = Field(default=0.00009, ge=0, description="Galvanised steel")
    fittings: list[DuctFitting] = []
    terminal: bool = Field(
        default=False, description="Ends at a supply diffuser named `to`"
    )

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _one_shape(self) -> Self:
        if (self.diameter_m is None) == (self.size is None):
            raise ValueError("give a duct either diameter_m or size")
        return self


class DuctNetwork(BaseModel):
    """A supply fan and the ducts to the diffusers.

    `fan_curve` is [[flow m³/h, static pressure Pa], ...]; without it the fan
    delivers the scenario's total supply flow.
    """

    fan_node: str = "fan"
    fan_curve: list[tuple[float, float]] | None = None
    segments: list[DuctSegment] = Field(min_length=1)
