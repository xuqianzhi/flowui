"""White model references: the setting, the link, which models take one, and
what those are sent."""

from __future__ import annotations

import pytest

from canvas_api.contract import Asset, MediaKind, Node, Provider, VideoParams
from canvas_api.domain.planner import Reference, plan
from canvas_api.domain.white_model import WHITE_MODEL_PROMPTS
from canvas_api.errors import ApiError
from canvas_api.providers.base import GenerationRequest, video_prompt
from canvas_api.providers.openrouter import build_body

from .conftest import wait_for_job
from .helpers import VIDEO, graph_of, material
from .test_api import (
    connect,
    default_collection,
    error_code,
    generate,
    new_node,
    new_project,
    patch_collection,
    restore,
)
from .test_openrouter import ref as file_ref
from .test_planner import NOW, node, ref

SEEDANCE = "seedance-2.5"


# --- what each model is sent ------------------------------------------------------


def test_every_supporting_model_has_its_own_prompt(client):
    able = {m["id"] for m in client.get("/api/models").json() if m["white_model"]}
    assert able == {SEEDANCE} == set(WHITE_MODEL_PROMPTS)


def white_ref() -> Reference:
    white = ref("nod_w", "video")
    asset = Asset(
        id="ast_w",
        kind=MediaKind.video,
        mime="video/mp4",
        url="/w",
        bytes=1,
        width=720,
        height=1280,
        duration_s=6.5,
        created_at=NOW,
    )
    return Reference(white.node, white.output.model_copy(update={"asset": asset}))


def target(model: str, prompt: str = "@{nod_i} walks") -> Node:
    video = node("nod_t", "video", prompt)
    params = VideoParams(model=model, duration_s=7)
    return video.model_copy(update={"params": params, "white_model_id": "nod_w"})


def sent(planned) -> dict:
    """What OpenRouter gets for a plan."""
    given = planned.job_input
    files = [file_ref(r.node_id, r.kind.value) for r in given.refs]
    return build_body(
        GenerationRequest(
            operation=planned.operation, prompt=given.prompt, params=given.params, files=files
        )
    )


def test_seedance_is_told_what_to_take_from_the_first_video():
    refs = [ref("nod_v", "video"), ref("nod_i", "image"), white_ref()]
    planned = plan(target(SEEDANCE, "@{nod_i} walks like @{nod_v}"), refs)
    body = sent(planned)
    assert body["model"] == "bytedance/seedance-2.5"
    kinds = [r["type"] for r in body["input_references"]]
    assert kinds == ["image_url", "video_url", "video_url"]
    assert body["prompt"].startswith("video 1 is a white model")
    assert body["prompt"].endswith("\n\nimage 1 walks like video 2")
    # A prompt in Chinese gets the Chinese wording.
    chinese = sent(plan(target(SEEDANCE, "@{nod_i}走进来"), refs))["prompt"]
    assert chinese.startswith("视频1是白模参考视频")


def test_without_a_white_model_prompts_are_as_written():
    plain = target(SEEDANCE).model_copy(update={"white_model_id": None})
    planned = plan(plain, [ref("nod_i", "image"), white_ref()])
    assert planned.job_input.prompt == "@{nod_i} walks"


@pytest.mark.parametrize(
    ("scene", "notes", "prefix", "line"),
    [
        ("chef serves @{dish}.", "白碗。", "video 1 is a white model", "image 1 serves dish."),
        ("chef端上@{dish}。", "White bowl.", "视频1是白模参考视频", "图片1端上dish。"),
    ],
)
def test_scene_controls_white_model_and_labels_even_with_foreign_notes(
    scene, notes, prefix, line
):
    chef = ref("nod_i", "image")
    chef.node.name = "chef"
    dish = ref("nod_d", "text", notes)
    dish.node.name = "dish"
    planned = plan(target(SEEDANCE, scene), [chef, dish, white_ref()])
    job = planned.job_input
    preview = video_prompt(job.prompt, job.refs, planned.provider)
    assert preview.startswith(prefix)
    assert line in preview and notes in preview
    assert preview == sent(planned)["prompt"]
    ark = video_prompt(job.prompt, job.refs, Provider.seedance)
    assert "图片1" in ark and "视频1" in ark


@pytest.mark.parametrize(
    ("model", "refs", "code"),
    [
        ("wan-3.0", [white_ref()], "unsupported_ref"),
        (SEEDANCE, [ref("nod_i", "image")], "missing_ref_output"),  # deleted since
    ],
)
def test_what_cannot_run(model, refs, code):
    with pytest.raises(ApiError) as caught:
        plan(target(model), refs)
    assert caught.value.detail.code == code


# --- the setting and the link -----------------------------------------------------


def set_up(client, enabled: bool = True) -> tuple[str, dict, str]:
    """A project, a video node in it, and an uploaded video's node ID."""
    project = new_project(client)
    if not enabled:
        turn(client, False)
    placed = client.post(
        f"/api/materials/{material(client, project, 'blockout.mp4', VIDEO)}/place",
        json={"position": {"x": 0, "y": 0}},
    )
    assert placed.status_code == 201, placed.text
    return project, new_node(client, project, "video", "a fox cooks"), placed.json()["id"]


def turn(client, on: bool) -> None:
    changed = patch_collection(client, default_collection(client), white_model_reference=on)
    assert changed.status_code == 200, changed.text
    assert changed.json()["white_model_reference"] is on


def patch(client, node_id: str, **body):
    return client.patch(f"/api/nodes/{node_id}", json=body)


def links(client, project: str) -> set[tuple[str, str]]:
    edges = graph_of(client, project)["edges"]
    return {(e["source_node_id"], e["target_node_id"]) for e in edges}


def test_it_must_be_turned_on(client):
    project, video, white = set_up(client, enabled=False)
    assert graph_of(client, project)["project"]["white_model_reference"] is False
    assert patch(client, video["id"], white_model_id=white).status_code == 422
    turn(client, True)
    assert graph_of(client, project)["project"]["white_model_reference"] is True
    assert patch(client, video["id"], white_model_id=white).status_code == 200
    # Turned off again, a node that has one keeps it, and can drop it.
    turn(client, False)
    assert patch(client, video["id"], prompt="x").json()["white_model_id"] == white
    assert patch(client, video["id"], white_model_id=None).json()["white_model_id"] is None


def test_it_is_linked_without_a_mention_or_an_id(client):
    project, video, white = set_up(client)
    patch(client, white, name=None)
    patch(client, video["id"], white_model_id=white)
    assert links(client, project) == {(white, video["id"])}
    patch(client, video["id"], prompt="something else")
    assert links(client, project) == {(white, video["id"])}
    # Deleting the link removes the white model; so does the field, the link.
    [edge] = graph_of(client, project)["edges"]
    assert client.delete(f"/api/edges/{edge['id']}").status_code == 204
    assert patch(client, video["id"], prompt="y").json()["white_model_id"] is None
    patch(client, video["id"], white_model_id=white)
    patch(client, video["id"], white_model_id=None)
    assert links(client, project) == set()


def test_only_a_video_that_does_not_depend_on_it(client):
    project, video, white = set_up(client)
    image = new_node(client, project, "image")
    assert patch(client, video["id"], white_model_id=image["id"]).status_code == 422
    assert patch(client, image["id"], white_model_id=white).status_code == 422
    assert patch(client, white, white_model_id=video["id"]).status_code == 422
    assert patch(client, video["id"], white_model_id="nod_gone").status_code == 404
    elsewhere = new_node(client, new_project(client), "video")
    assert patch(client, video["id"], white_model_id=elsewhere["id"]).status_code == 422
    itself = patch(client, video["id"], white_model_id=video["id"])
    assert error_code(itself) == "cycle"
    later = new_node(client, project, "video")
    connect(client, project, video["id"], later["id"])
    assert error_code(patch(client, video["id"], white_model_id=later["id"])) == "cycle"


def test_deleting_the_white_model_can_be_undone(client):
    project, video, white = set_up(client)
    params = {**video["params"], "model": SEEDANCE}
    patch(client, video["id"], white_model_id=white, params=params)
    client.delete(f"/api/nodes/{white}")
    assert error_code(generate(client, video["id"])) == "missing_ref_output"
    restore(client, project, [white], [])
    assert links(client, project) == {(white, video["id"])}
    # Another kind of node has no white model.
    assert patch(client, video["id"], kind="image").json()["white_model_id"] is None


def test_generating_sends_it_first(client, fake_video):
    project, video, white = set_up(client)
    patch(client, video["id"], white_model_id=white)
    assert error_code(generate(client, video["id"])) == "unsupported_ref"  # Seedance 2.0
    patch(client, video["id"], params={**video["params"], "model": SEEDANCE})
    wait_for_job(client, generate(client, video["id"]).json()["id"])
    [request] = fake_video.requests
    assert [f.node_id for f in request.files] == [white]
    assert request.prompt.startswith(f"@{{{white}}} is a white model")


def test_a_new_default_model_leaves_those_it_cannot_serve(client):
    project, video, white = set_up(client)
    other = new_node(client, project, "video")
    params = {**video["params"], "model": SEEDANCE}
    patch(client, video["id"], white_model_id=white, params=params)
    collection = default_collection(client)
    defaults = client.get(f"/api/collections/{collection}").json()["node_defaults"]

    def choose(model: str):
        video = {**defaults["video"], "model": model}
        return patch_collection(client, collection, node_defaults={**defaults, "video": video})

    assert choose("wan-3.0").status_code == 200
    models = {n["id"]: n["params"]["model"] for n in graph_of(client, project)["nodes"]}
    assert models[video["id"]] == SEEDANCE and models[other["id"]] == "wan-3.0"
