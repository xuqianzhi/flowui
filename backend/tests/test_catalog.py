"""Which models are offered, their prices and their limits."""

from __future__ import annotations

import json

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
from canvas_api.store.schema import MIGRATIONS

from .conftest import open_store
from .helpers import graph_of
from .test_api import default_collection, new_node, new_project


@pytest.mark.parametrize(
    ("kind", "model", "params", "price"),
    [
        ("text", "gpt-6-luna", TextParams(), 1),
        ("text", "gpt-6.1-terra", TextParams(), 1),
        ("image", "flux-2-klein", ImageParams(), 2),
        ("image", "gpt-image-2.6-flare", ImageParams(quality="high"), 15),
        # "auto" is priced, and sent, as medium.
        ("image", "gpt-image-2.6-sunburst", ImageParams(quality="auto"), 5),
        ("video", "seedance-2.0", VideoParams(resolution="720p", duration_s=8), 208),
        ("video", "wan-3.0", VideoParams(resolution="480p", duration_s=8), 48),
    ],
)
def test_prices(kind, model, params, price):
    assert Catalog().get(MediaKind(kind), model).price(params) == price


def test_a_video_input_is_billed_by_its_length():
    model = Catalog().get(MediaKind.video, "seedance-2.0")
    params = VideoParams(resolution="480p", duration_s=4)
    assert model.price(params, video_input_s=5) == 84  # 12 x (4 + 0.6 x 5)
    wan = Catalog().get(MediaKind.video, "wan-3.0")
    assert wan.price(params, video_input_s=5) == 54  # 6 x (4 + 5): in full


def test_what_is_offered_depends_on_the_keys():
    without_key = Catalog(openai=True, openrouter=False, ark=True)
    assert without_key.default(MediaKind.image).id == "gpt-image-2.6-sunburst"
    video = without_key.default(MediaKind.video)
    assert (video.id, without_key.provider(video)) == ("seedance-2.0", Provider.seedance)
    assert "wan-3.0" not in [m.id for m in without_key.models()]
    with_key = Catalog()
    assert with_key.default(MediaKind.image).id == "flux-2-klein"
    assert with_key.provider(with_key.default(MediaKind.video)) == Provider.openrouter


def video_node(params: VideoParams) -> Node:
    return Node(
        id="nod_1",
        project_id="prj_1",
        kind=MediaKind.video,
        position={"x": 0, "y": 0},
        prompt="a fox",
        params=params,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def test_the_beijing_model_is_for_admins():
    catalog = Catalog(ark=True)
    beijing = catalog.get(MediaKind.video, "seedance-2.0-beijing")
    assert catalog.provider(beijing) == Provider.seedance
    assert list(beijing.by_resolution) == ["480p"]
    assert beijing.id in [m.id for m in catalog.info(admin=True)]
    assert beijing.id not in [m.id for m in catalog.info()]
    assert beijing.id not in [m.id for m in Catalog().info(admin=True)]  # no Ark key
    node = video_node(VideoParams(model=beijing.id))

    def runs(admin: bool) -> tuple[str, Provider]:
        planned = plan(node, [], catalog, admin)
        return planned.job_input.params.model, planned.provider

    assert runs(admin=True) == (beijing.id, Provider.seedance)
    assert runs(admin=False) == ("seedance-2.0", Provider.openrouter)


@pytest.mark.parametrize(
    ("model", "params", "images", "videos"),
    [
        ("flux-2-klein", ImageParams(), 5, 0),
        ("veo-3.1", VideoParams(resolution="480p", ratio="16:9", duration_s=8), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="1:1", duration_s=8), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=5), 0, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=6), 1, 0),
        ("veo-3.1", VideoParams(resolution="720p", ratio="16:9", duration_s=8), 4, 0),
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


def test_a_retired_model_means_the_default():
    catalog = Catalog()
    assert catalog.get(MediaKind.image, "flux-2-flash").id == "flux-2-klein"
    assert catalog.get(MediaKind.video, "magi-2", frozenset(["wan-3.0"])).id == "wan-3.0"
    assert catalog.label("magi-2") == "MAGI-2"
    assert not {"flux-2-flash", "magi-2"} & {m.id for m in catalog.models()}


def test_a_retired_video_model_never_costs_more_than_it_showed():
    """A page from before may still ask for MAGI-2, which only made 1080p."""
    node = video_node(VideoParams(model="magi-2", resolution="1080p"))
    params = plan(node, []).job_input.params
    assert (params.model, params.resolution) == ("seedance-2.0", "480p")


def test_nodes_and_defaults_leave_retired_models(client, settings):
    """Migration 27, run again over what was saved before it."""
    project = new_project(client)
    collection = default_collection(client)
    image = new_node(client, project, "image")
    kept = new_node(client, project, "video")
    video = new_node(client, project, "video")
    old = {"model": "magi-2", "resolution": "1080p"}
    store = open_store(settings)
    try:
        with store._tx() as db:
            for node, changes in (
                (image, {"model": "flux-2-flash", "size": "1024x1536"}),
                (kept, {"model": "wan-3.0", "resolution": "1080p"}),
                (video, old),
            ):
                params = json.dumps(node["params"] | changes)
                db.execute("UPDATE nodes SET params = ? WHERE id = ?", (params, node["id"]))
            defaults = {"image": {"model": "flux-2-flash", "size": "1024x1536"}, "video": old}
            db.execute("UPDATE collections SET node_defaults = ?", (json.dumps(defaults),))
            db.raw(MIGRATIONS[26])
    finally:
        store.close()
    nodes = graph_of(client, project)["nodes"]
    params = {n["id"]: n["params"] for n in nodes}
    assert (params[image["id"]]["model"], params[image["id"]]["size"]) == ("", "1024x1536")
    moved, same = params[video["id"]], params[kept["id"]]
    assert (moved["model"], moved["resolution"]) == ("", "480p")
    assert (same["model"], same["resolution"]) == ("wan-3.0", "1080p")
    saved = client.get(f"/api/collections/{collection}").json()["node_defaults"]
    assert (saved["image"]["model"], saved["image"]["size"]) == ("", "1024x1536")
    assert (saved["video"]["model"], saved["video"]["resolution"]) == ("", "480p")
