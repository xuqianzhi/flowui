"""What each use cost us at the providers, to check the credit prices against.

OpenAI reports the tokens a call used, so its cost is worked out from them,
at the list prices here (US dollars): update them with OpenAI's. OpenRouter
reports the cost itself (the 5.5% fee it adds when you buy credits is not in
it). Work on Volcengine Ark has no cost recorded.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

# Per million tokens: (text in, image in, out).
TOKEN_USD = {
    "gpt-6-luna": (0.10, 0.10, 0.50),
    "gpt-6.1-terra": (1.0, 1.0, 5.0),
    "gpt-image-2.6-sunburst": (5.0, 8.0, 30.0),
    "gpt-image-2.6-flare": (5.0, 8.0, 30.0),
}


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


def report_usd(cost: object) -> None:
    """Add a cost a provider gave in dollars (ignored if it gave none)."""
    current = _current.get()
    if current is not None and isinstance(cost, int | float):
        current.usd = (current.usd or 0) + cost
