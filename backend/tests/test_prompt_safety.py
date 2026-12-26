"""Regression cases for changing workflows, reviewed legacy links and reference selection."""

import asyncio
import json

import pytest

from canvas_api.billing import costs
from canvas_api.providers.base import ProviderError
from canvas_api.providers.openai_text import OpenAITextModel
from canvas_api.video_links import apply_review, candidates

from .conftest import wait_for_job
from .helpers import (
    complete,
    graph_of,
    jpeg,
    material,
    run_step,
    set_count,
    step_nodes,
    wait_for_outputs,
)
from .test_api import error_code, generate, new_collection, new_node, new_project
from .test_billing import give
from .test_mentions import links, prompt_of
from .test_workflow import workflows
from .test_workflow_text import arrow


@pytest.mark.parametrize("new_kind", ["video", "text"])
def test_step_type_change_does_not_damage_saved_slots(client, fake_text, new_kind):
    collection = new_collection(client)
    project = new_project(client, collection=collection)
    [slot] = step_nodes(set_count(client, project, "visuals", 1).json(), "visuals")
    [workflow] = workflows(client, collection)
    visuals = next(s for s in workflow["definition"]["steps"] if s["key"] == "visuals")
    visuals["kind"] = new_kind
    response = client.put(
        f"/api/workflows/{workflow['id']}", json={"definition": workflow["definition"]}
    )
    assert response.status_code == 200
    result = run_step(client, project, "visuals", "", 1, mode="empty")
    assert result.status_code == 409 and error_code(result) == "workflow_blocked"
    assert not fake_text.calls
    assert step_nodes(graph_of(client, project), "visuals") == [slot]


def test_too_many_images_rejected_before_planning_or_charging(client, fake_text):
    project = new_project(client)
    image = material(client, project, "chef.jpg", jpeg())
    names = [f"chef_{i}" for i in range(11)]
    entries = [{"material_id": image, "id": name} for name in names]
    response = complete(client, project, "visuals", *entries)
    assert response.status_code == 200
    result = run_step(client, project, "storyboard", " ".join(names), 1)
    assert result.status_code == 409 and error_code(result) == "too_many_refs"
    assert not fake_text.calls
    assert client.get("/api/me").json()["used_today"]["text"] == 0


def test_rename_updates_saved_step_context_and_explicit_links(client):
    project = new_project(client)
    source = new_node(client, project, "text", name="soup")
    client.post(f"/api/nodes/{source['id']}/takes", json={"text": "A clear broth."})
    graph = run_step(client, project, "script", "Tell a story about soup.", 1).json()
    [node] = step_nodes(graph, "script")
    run_step(client, project, "videos", "soup and @{soup}", 1, generate=False)
    client.patch(f"/api/nodes/{source['id']}", json={"name": "broth"})
    runs = {r["step"]: r["prompt"] for r in graph_of(client, project)["runs"]}
    assert runs["videos"] == "soup and @{broth}"
    assert runs["script"] == "Tell a story about broth."
    assert "A clear broth." in arrow(client, node)["prompt"]


def test_exclusions_stay_literal_at_render_and_carried_images_set_veo_length(client, fake_text):
    project = new_project(client)
    run_step(client, project, "visuals", "two", 2)
    wait_for_outputs(client, project, "visuals")
    maid, rabbit = step_nodes(graph_of(client, project), "visuals")
    for node, name in [(maid, "女仆"), (rabbit, "兔子老板")]:
        client.patch(f"/api/nodes/{node['id']}", json={"name": name})
    new_node(client, project, "text", name="女仆上菜")
    [clip] = step_nodes(set_count(client, project, "videos", 1).json(), "videos")
    client.patch(
        f"/api/nodes/{clip['id']}",
        json={"params": {**clip["params"], "model": "veo-3.1", "resolution": "720p"}},
    )

    async def write(*args):
        return json.dumps(
            {
                "items": [
                    {
                        "id": "上菜",
                        "content": "女仆上菜，不出现兔子老板。",
                        "seconds": 4,
                        "uses": ["女仆"],
                    }
                ]
            }
        )

    fake_text.complete = write
    graph = run_step(client, project, "videos", "", 1, mode="empty", generate=False).json()
    [node] = step_nodes(graph, "videos")
    assert node["params"]["duration_s"] == 8
    assert links(client, project) == [(maid["id"], node["id"])]
    preview = client.get(f"/api/nodes/{node['id']}/video-prompt")
    assert preview.json() == "图片1上菜，不出现兔子老板。"


def test_old_client_and_reviewed_conversion(client):
    project = new_project(client)
    text = new_node(client, project, "text", name="dish")
    clip = new_node(client, project, "video", prompt="dish, dish")
    store = client.app.state.store
    with store._tx() as db:
        rows = candidates(db, project)
        with pytest.raises(ValueError, match="decision"):
            apply_review(db, project, rows)
        first, second = rows[0]["mentions"]
        first["link"], second["link"] = True, False
        first["source"] = "replaced"
        with pytest.raises(ValueError, match="Project changed"):
            apply_review(db, project, rows)
        first["source"] = text["id"]
        apply_review(db, project, rows)
    assert prompt_of(client, project, clip["id"]) == "@{dish}, dish"
    assert links(client, project) == [(text["id"], clip["id"])]
    del client.headers["X-FlowUI-References"]
    old = new_node(client, project, "video", prompt="use dish and @{dish}")
    assert old["prompt"] == "use @{dish} and @{dish}"


def test_workflow_text_gets_video_description_but_plain_text_rejects_it(client):
    project = new_project(client)
    video = new_node(client, project, "video", name="clip", prompt="A spinning top")
    wait_for_job(client, generate(client, video["id"]).json()["id"])
    plain = new_node(client, project, "text", prompt="describe clip")
    assert error_code(generate(client, plain["id"])) == "unsupported_ref"
    [slot] = step_nodes(set_count(client, project, "script", 1).json(), "script")
    client.patch(f"/api/nodes/{slot['id']}", json={"prompt": "describe clip"})
    job = arrow(client, slot)
    assert "A spinning top" in job["prompt"] and job["refs"] == []


def test_failed_batch_drains_inflight_costs_and_skips_waiting_items(
    paid, billing_settings, fake_text
):
    give(billing_settings, 10)
    project = new_project(paid)
    record = fake_text.complete
    second = asyncio.Event()
    failed = asyncio.Event()

    async def write(*args):
        result = await record(*args)
        if args[2]:
            return result
        if "Result 1:" in result:
            await asyncio.wait_for(second.wait(), timeout=2)
            failed.set()
            raise ProviderError("first failed")
        second.set()
        await asyncio.wait_for(failed.wait(), timeout=2)
        costs.report_tokens(args[4], {"prompt_tokens": 91, "completion_tokens": 4})
        return result

    fake_text.complete = write
    assert run_step(paid, project, "script", "soups", 4).status_code == 502
    assert len(fake_text.calls) == 3
    [charge] = paid.app.state.store._all("SELECT input_tokens FROM charges")
    assert charge["input_tokens"] == 91


def test_provider_window_queues_calls_independently_of_credits(monkeypatch):
    async def check():
        clock = [0.0]
        model = OpenAITextModel("test", "", "", 2, per_minute=2)
        loop = asyncio.get_running_loop()

        async def advance(seconds):
            clock[0] += seconds

        with monkeypatch.context() as patch:
            patch.setattr(loop, "time", lambda: clock[0])
            patch.setattr(asyncio, "sleep", advance)
            for _ in range(2):
                await model._wait_for_slot()
            assert clock[0] == 0
            await model._wait_for_slot()
            assert clock[0] == 60

    asyncio.run(check())
