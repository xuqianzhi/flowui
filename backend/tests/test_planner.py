"""Routing and prompt rules for generate, without HTTP."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from canvas_api.contract import MAX_IMAGE_REFS, MediaKind, Node, Operation, Output
from canvas_api.domain.graph import would_create_cycle
from canvas_api.domain.planner import Reference, _route, plan
from canvas_api.errors import ApiError

NOW = datetime(2026, 11, 18, tzinfo=UTC)


def node(node_id: str, kind: str = "image", prompt: str = "x") -> Node:
    return Node(
        id=node_id,
        project_id="prj_1",
        kind=kind,
        position={"x": 0, "y": 0},
        prompt=prompt,
        params={"kind": kind},
        created_at=NOW,
        updated_at=NOW,
    )


def ref(node_id: str, kind: str, text: str | None = None) -> Reference:
    output = Output(
        id=f"out_{node_id[4:]}",
        node_id=node_id,
        job_id="job_1",
        kind=kind,
        text=text,
        created_at=NOW,
    )
    return Reference(node=node(node_id, kind), output=output)


@pytest.mark.parametrize(
    ("kind", "images", "videos", "operation"),
    [
        ("text", 0, 0, Operation.text_generate),
        ("text", 2, 0, Operation.text_generate),
        ("image", 0, 0, Operation.image_generate),
        ("image", 1, 0, Operation.image_edit),
        ("video", 0, 0, Operation.video_generate),
        ("video", 9, 3, Operation.video_generate),
    ],
)
def test_routing(kind, images, videos, operation):
    assert _route(MediaKind(kind), images, videos) == operation


@pytest.mark.parametrize(
    ("kind", "images", "videos", "code"),
    [
        ("image", 0, 1, "unsupported_ref"),
        ("text", 0, 1, "unsupported_ref"),
        ("video", 0, 4, "too_many_refs"),
        ("video", 10, 0, "too_many_refs"),
        ("image", MAX_IMAGE_REFS[MediaKind.image] + 1, 0, "too_many_refs"),
    ],
)
def test_routing_errors(kind, images, videos, code):
    with pytest.raises(ApiError) as caught:
        _route(MediaKind(kind), images, videos)
    assert caught.value.detail.code == code


def test_text_references_are_inlined_at_their_mentions():
    target = node("nod_t", "image", "a cat, @{nod_s}, at night")
    planned = plan(target, [ref("nod_s", "text", text="wearing a hat")])
    assert planned.operation == Operation.image_generate
    assert planned.job_input.prompt == "a cat, wearing a hat, at night"
    assert planned.job_input.refs[0].output_id == "out_s"


@pytest.mark.parametrize("kind", ["text", "image"])
def test_non_video_prompts_still_inline_repeated_references(kind):
    target = node("nod_t", kind, "soup then soup")
    source = ref("nod_s", "text", text="clear broth")
    source.node.name = "soup"
    result = plan(target, [source]).job_input
    assert result.prompt == "clear broth then clear broth"


def test_video_keeps_scene_wording_and_orders_text_context_by_first_link():
    dish = ref("nod_d", "text", "A clear broth.\nLater the waiter returns.")
    dish.node.name = "soup"
    cook = ref("nod_c", "text", "A chef in a blue apron.")
    cook.node.name = "chef"
    stale = ref("nod_s", "text", "A different dish.")
    stale.node.name = "bread"
    target = node("nod_t", "video", "@{Chef} serves @{soup} with bread. Cut to @{SOUP}.")
    job = plan(target, [dish, stale, cook]).job_input
    scene, context = job.prompt.split("[Reference Context]")
    assert scene.strip() == "[Scene Instructions]\nChef serves soup with bread. Cut to SOUP."
    assert "Only show actions and dialogue specified in the scene" in context
    assert context.index(cook.output.text) < context.index(dish.output.text)
    assert context.count(dish.output.text) == 1
    assert stale.output.text not in job.prompt
    assert [r.node_id for r in job.refs] == ["nod_c", "nod_d"]


def test_video_removes_media_escapes_from_both_scene_and_linked_take():
    notes = ref("nod_n", "text", r"Exclude \{rabbit}.")
    notes.node.name = "notes"
    target = node("nod_t", "video", r"Use @{notes} without \{rabbit}.")
    job = plan(target, [notes]).job_input
    assert "Use notes without rabbit." in job.prompt
    assert "Exclude rabbit." in job.prompt
    assert [r.node_id for r in job.refs] == ["nod_n"]


def test_cycle_detection():
    from canvas_api.contract import Edge

    def edge(s, t):
        return Edge(
            id=f"edg_{s}{t}",
            project_id="prj_1",
            source_node_id=f"nod_{s}",
            target_node_id=f"nod_{t}",
            created_at=NOW,
        )

    edges = [edge("a", "b"), edge("b", "c")]
    assert would_create_cycle(edges, "nod_c", "nod_a")
    assert not would_create_cycle(edges, "nod_a", "nod_c")
