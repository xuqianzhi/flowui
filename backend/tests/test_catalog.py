"""Which models are offered, their prices and their limits."""

from __future__ import annotations

import pytest

from canvas_api.catalog import Catalog
from canvas_api.contract import (
    ImageParams,
    MediaKind,
    Node,
    Provider,
    TextParams,
    VideoParams,
)
from canvas_api.domain.planner import plan
from canvas_api.errors import ApiError


@pytest.mark.parametrize(
    ("kind", "model", "params", "price"),
    [
        ("text", "gpt-6-luna", TextParams(), 1),
        ("text", "gpt-6.1-terra", TextParams(), 1),
        ("image", "flux-2-flash", ImageParams(), 2),
        ("image", "gpt-image-2.6-flare", ImageParams(quality="high"), 15),
        # "auto" is priced, and sent, as medium.
        ("image", "gpt-image-2.6-sunburst", ImageParams(quality="auto"), 5),
        ("video", "seedance-2.0", VideoParams(resolution="720p", duration_s=8), 296),
        ("video", "wan-3.0", VideoParams(resolution="480p", duration_s=8), 48),
    ],
)
def test_prices(kind, model, params, price):
    assert Catalog().get(MediaKind(kind), model).price(params) == price


def test_a_video_input_is_billed_by_its_length():
    model = Catalog().get(MediaKind.video, "seedance-2.0")
    params = VideoParams(resolution="480p", duration_s=4)
    assert model.price(params, video_input_s=5) == 119  # 17 x (4 + 0.6 x 5)
    magi = Catalog().get(MediaKind.video, "magi-2")
    params = VideoParams(resolution="1080p", duration_s=4)
    assert magi.price(params, video_input_s=5) == 48  # inputs aren't billed


def test_what_is_offered_depends_on_the_keys():
    without_fal = Catalog(openai=True, fal=False, ark=True)
    assert without_fal.default(MediaKind.image).id == "gpt-image-2.6-sunburst"
    video = without_fal.default(MediaKind.video)
    assert (video.id, without_fal.provider(video)) == ("seedance-2.0", Provider.seedance)
    assert "wan-3.0" not in [m.id for m in without_fal.models()]
    with_fal = Catalog()
    assert with_fal.default(MediaKind.image).id == "flux-2-flash"
    assert with_fal.provider(with_fal.default(MediaKind.video)) == Provider.fal


def test_the_beijing_model_is_for_admins():
    catalog = Catalog(ark=True)
    beijing = catalog.get(MediaKind.video, "seedance-2.0-beijing")
    assert catalog.provider(beijing) == Provider.seedance
    assert list(beijing.by_resolution) == ["480p"]
    assert beijing.id in [m.id for m in catalog.info(admin=True)]
    assert beijing.id not in [m.id for m in catalog.info()]
    assert beijing.id not in [m.id for m in Catalog().info(admin=True)]  # no Ark key
    node = Node(
        id="nod_1",
        project_id="prj_1",
        kind=MediaKind.video,
        position={"x": 0, "y": 0},
        prompt="a fox",
        params=VideoParams(model=beijing.id),
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )

    def runs(admin: bool) -> tuple[str, Provider]:
        planned = plan(node, [], catalog, admin)
        return planned.job_input.params.model, planned.provider

    assert runs(admin=True) == (beijing.id, Provider.seedance)
    assert runs(admin=False) == ("seedance-2.0", Provider.fal)


@pytest.mark.parametrize(
    ("model", "params", "images", "videos"),
    [
        ("flux-2-flash", ImageParams(), 5, 0),
        ("veo-3.1", VideoParams(resolution="480p", ratio="16:9", duration_s=8), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="1:1", duration_s=8), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=5), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=6), 1, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=8), 0, 1),
    ],
)
def test_limits(model, params, images, videos):
    catalog = Catalog()
    kind = MediaKind(params.kind)
    with pytest.raises(ApiError):
        catalog.check(catalog.get(kind, model), params, images, videos)


def test_an_unknown_model_or_the_wrong_kind_is_refused():
    for model in ("nope", "gpt-6-luna"):
        with pytest.raises(ApiError):
            Catalog().get(MediaKind.image, model)
