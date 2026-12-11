"""What each use cost us at the providers, to check the credit prices against.

OpenAI reports the tokens a call used, so its cost is worked out from them.
fal reports none, so its cost is estimated from what was asked for. Both use
the list prices here (US dollars): update them with the providers'. Work on
Volcengine Ark has no cost recorded.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from ..contract import ImageParams, NodeParams, VideoParams

# Per million tokens: (text in, image in, out).
TOKEN_USD = {
    "gpt-6-luna": (0.10, 0.10, 0.50),
    "gpt-6.1-terra": (1.0, 1.0, 5.0),
    "gpt-image-2.6-sunburst": (5.0, 8.0, 30.0),
    "gpt-image-2.6-flare": (5.0, 8.0, 30.0),
}
FLUX_USD_PER_MEGAPIXEL = 0.005
IMAGE_USD = {"seedream-4.5": 0.04, "nano-banana-pro": 0.15}
VIDEO_USD_PER_SECOND = {
    "seedance-2.0": {"480p": 0.1406, "720p": 0.3024, "1080p": 0.7484},
    "seedance-2.5": {"480p": 0.2205, "720p": 0.473, "1080p": 1.164},
    "wan-3.0": {"480p": 0.05, "720p": 0.10, "1080p": 0.20},
    "magi-2": {"1080p": 0.10},
    "veo-3.1": {"720p": 0.40, "1080p": 0.40},
}
# A video input's seconds, billed at this share (Wan bills them in full).
VIDEO_INPUT_SHARE = {"seedance-2.0": 0.614, "seedance-2.5": 0.614}
# These bill the output's seconds only.
FREE_VIDEO_INPUTS = {"magi-2"}


@dataclass
class Usage:
    """What one job or text request used, added up over its calls."""

    usd: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0


_current: ContextVar[Usage | None] = ContextVar("usage", default=None)


@contextmanager
def measure() -> Iterator[Usage]:
    """Collect what the provider calls made inside report (tasks started
    inside it too)."""
    usage = Usage()
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def report_tokens(model: str, usage: dict | None) -> None:
    """Add an OpenAI response's `usage` (chat or images shape)."""
    current = _current.get()
    if current is None or not isinstance(usage, dict):
        return
    tokens_in = int(usage.get("prompt_tokens", usage.get("input_tokens", 0)) or 0)
    tokens_out = int(usage.get("completion_tokens", usage.get("output_tokens", 0)) or 0)
    current.input_tokens += tokens_in
    current.output_tokens += tokens_out
    if model not in TOKEN_USD or not (tokens_in or tokens_out):
        return
    text_rate, image_rate, out_rate = TOKEN_USD[model]
    details = usage.get("input_tokens_details") or {}
    images_in = int(details.get("image_tokens", 0) or 0)
    cost = (
        (tokens_in - images_in) * text_rate + images_in * image_rate + tokens_out * out_rate
    ) / 1_000_000
    current.usd = (current.usd or 0) + cost


def estimate_fal(
    params: NodeParams, image_inputs: int, video_input_s: float = 0
) -> float | None:
    """fal's list price for a finished image or video."""
    if isinstance(params, ImageParams):
        if params.model == "flux-2-flash":
            width, height = (
                (int(n) for n in params.size.split("x"))
                if params.size != "auto"
                else (1024, 1024)
            )
            # Each input is resized to a megapixel.
            return FLUX_USD_PER_MEGAPIXEL * (width * height / 1_048_576 + image_inputs)
        return IMAGE_USD.get(params.model)
    if isinstance(params, VideoParams):
        rate = VIDEO_USD_PER_SECOND.get(params.model, {}).get(params.resolution)
        if rate is None:
            return None
        if params.model in FREE_VIDEO_INPUTS:
            video_input_s = 0
        share = VIDEO_INPUT_SHARE.get(params.model)
        if share and video_input_s:
            return rate * share * (params.duration_s + video_input_s)
        return rate * (params.duration_s + video_input_s)
    return None
