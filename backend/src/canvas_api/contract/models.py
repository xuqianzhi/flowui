"""The models a node can use, and their prices in credits."""

from __future__ import annotations

from .common import CompleteModel, MediaKind


class ModelInfo(CompleteModel):
    id: str
    kind: MediaKind
    label: str
    # Used by a node that names no model.
    default: bool
    # Free (no credits) within a plan's daily allowance.
    free: bool
    # Credits a call or image; 0 where one of the tables below applies.
    credits: int
    # Image quality -> credits.
    credits_by_quality: dict[str, int]
    # Video resolution -> credits a second.
    credits_by_second: dict[str, int]
    max_images: int
    max_videos: int
    # Video only; null: any.
    ratios: list[str] | None = None
    durations: list[int] | None = None
    # Whether a video model takes a white model reference.
    white_model: bool = False
    # Video: each second of a video input costs this share of a second made.
    video_input_rate: float = 0


class ModelInfoV2(ModelInfo):
    """Extended picker metadata. Keep the original /models response closed."""

    requires_quote: bool = False
    credits_per_input_image: int = 0
    resolution_by_quality: dict[str, str] | None = None
    aspect_ratio_by_size: dict[str, str] | None = None
