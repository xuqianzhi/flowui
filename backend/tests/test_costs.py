"""What each use cost at the providers is kept beside what it was charged."""

from __future__ import annotations

import pytest

from canvas_api.billing import costs
from canvas_api.contract import ImageParams, VideoParams

from .conftest import open_store, wait_for_job
from .helpers import run_step
from .test_api import new_project
from .test_billing import generate, give, video_node


def rows(settings) -> list[dict]:
    store = open_store(settings)
    try:
        return store._all(
            "SELECT model, cost_usd, input_tokens, output_tokens FROM charges ORDER BY model"
        )
    finally:
        store.close()


def test_openai_tokens_are_priced():
    with costs.measure() as usage:
        costs.report_tokens("gpt-6.1-terra", {"prompt_tokens": 3000, "completion_tokens": 2000})
        costs.report_tokens(
            "gpt-image-2.6-flare",
            {
                "input_tokens": 1000,
                "output_tokens": 1000,
                "input_tokens_details": {"image_tokens": 800},
            },
        )
    assert usage.input_tokens == 4000 and usage.output_tokens == 3000
    assert usage.usd == pytest.approx(0.013 + (200 * 5 + 800 * 8 + 1000 * 30) / 1e6)
    costs.report_tokens("gpt-6-luna", {"prompt_tokens": 5})  # nothing collecting


@pytest.mark.parametrize(
    ("params", "images", "video_s", "usd"),
    [
        (ImageParams(model="flux-2-flash", size="1024x1024"), 2, 0, 0.015),
        (ImageParams(model="seedream-4.5"), 3, 0, 0.04),
        (VideoParams(model="wan-3.0", resolution="720p", duration_s=8), 0, 2, 1.0),
        (VideoParams(model="magi-2", resolution="1080p", duration_s=8), 0, 2, 0.8),
        (
            VideoParams(model="seedance-2.0", resolution="480p", duration_s=4),
            0,
            6,
            0.1406 * 0.614 * 10,
        ),
    ],
)
def test_fal_is_estimated_from_what_was_asked(params, images, video_s, usd):
    assert costs.estimate_fal(params, images, video_s) == pytest.approx(usd)


def test_each_use_keeps_its_cost(paid, billing_settings, fake_text):  # noqa: F811
    give(billing_settings, 500)
    complete = fake_text.complete

    async def counted(*args, **kwargs):
        costs.report_tokens("gpt-6-luna", {"prompt_tokens": 1000, "completion_tokens": 100})
        return await complete(*args, **kwargs)

    fake_text.complete = counted
    project = new_project(paid)
    assert run_step(paid, project, "dishes", "soups", 1).status_code == 200
    wait_for_job(paid, generate(paid, video_node(paid, project)).json()["id"])
    text, video = rows(billing_settings)
    assert (text["model"], text["input_tokens"], text["output_tokens"]) == (
        "gpt-6-luna",
        1000,
        100,
    )
    assert text["cost_usd"] == pytest.approx(0.00015)
    assert (video["model"], video["cost_usd"]) == ("wan-3.0", pytest.approx(0.2))
