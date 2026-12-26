"""The text step plans together, then writes the same way as each node's arrow."""

import asyncio
import json

from canvas_api.billing import costs
from canvas_api.providers.base import ProviderError

from .conftest import PNG, wait_for_job
from .helpers import (
    complete,
    cooking_project,
    graph_of,
    jpeg,
    material,
    run_of,
    run_step,
    set_count,
    step_nodes,
    wait_for_outputs,
)
from .test_api import generate, new_collection, new_node, new_project, patch_collection
from .test_billing import balance, give
from .test_white_model import patch


def arrow(client, node):
    response = generate(client, node["id"])
    assert response.status_code == 202, response.text
    job = wait_for_job(client, response.json()["id"])
    assert job["status"] == "succeeded", job
    return job["input"]


def test_first_step_arrow_gets_the_episode_even_with_a_generic_prompt(client, fake_text):
    workflow = {
        "id": "guest",
        "name": "Guest",
        "steps": [
            {
                "key": "request",
                "name": "客人要求",
                "kind": "text",
                "description": "写日语原句、中文意思和画面。",
            }
        ],
    }
    series = "退菜三次，再提出要求。" * 350
    collection = new_collection(client, instruction=series, workflow=workflow)
    project = new_project(
        client, collection=collection, description="吃完不能留异味，饭后却吸烟。"
    )
    url = f"/api/projects/{project}/workflow/steps/request/run"
    assert client.post(url, json={"count": 1, "text_model": "gpt-6.1-terra"}).status_code == 202
    wait_for_outputs(client, project, "request")
    [node] = step_nodes(graph_of(client, project), "request")
    plan, original = fake_text.calls
    assert plan["spec"].schema["properties"]["items"]["items"]["required"] == ["id", "prompt"]
    assert original["spec"] is None and original["model"] == "gpt-6.1-terra"
    assert series in original["system"]
    assert "吃完不能留异味，饭后却吸烟。" in original["system"]
    assert (
        "客人要求" in original["system"]
        and "写日语原句、中文意思和画面。" in original["system"]
    )
    assert "吸烟" not in node["prompt"]
    assert f'id="{node["name"]}" position="1" total="1"' in original["messages"][0]["content"]
    arrow(client, node)
    assert fake_text.calls[-1] == original
    assert len(client.get(f"/api/nodes/{node['id']}/outputs").json()) == 2

    # A later take reads the latest saved brief and manual edits, never a previous take.
    patch_collection(client, collection, instruction="Same guest, different day.")
    client.patch(f"/api/projects/{project}", json={"description": "今天不许有声音。"})
    patch(client, node["id"], prompt="写一句台词。")
    job = arrow(client, node)
    assert "Same guest, different day." in job["system"] and series not in job["system"]
    assert "今天不许有声音。" in job["system"] and "吸烟" not in job["system"]
    assert "写一句台词。" in job["prompt"] and "Result 1:" not in job["prompt"]
    assert len(fake_text.calls) == 4


def test_references_are_deduplicated_and_images_keep_their_ids(client, fake_text):
    project = cooking_project(client)
    a = material(client, project, "a.png", PNG)
    b = material(client, project, "b.jpg", jpeg())
    complete(
        client,
        project,
        "characters",
        {"id": "chef", "material_id": a},
        {"id": "guest", "material_id": b},
    )
    complete(
        client,
        project,
        "dishes",
        {"id": "soup", "text": "Only broth."},
        {"id": "other", "text": "Unrequested idea."},
    )
    complete(client, project, "dish_images", {"id": "dish", "material_id": a})
    record = fake_text.complete

    async def write(*args):
        await record(*args)
        if args[2]:
            return json.dumps({"items": [{"id": "story", "prompt": "Follow guest and soup."}]})
        return "image 1 serves 图片2."

    fake_text.complete = write
    graph = run_step(client, project, "script", "Keep chef and soup.", 1).json()
    [node] = step_nodes(graph, "script")
    plan, result = fake_text.calls
    assert len(plan["images"]) == 1 and len(result["images"]) == 2
    user = result["messages"][0]["content"]
    assert "<request>\nKeep chef and soup.\n</request>" in user
    assert '<kept step="Dish image" id="dish"' in user
    assert user.count("Only broth.") == 1 and "Unrequested idea." not in user
    assert user.count('id="chef"') == user.count('id="guest"') == 1
    job = arrow(client, node)
    assert job["text_image_names"] == ["chef", "guest"]
    assert fake_text.calls[-1] == result
    outputs = client.get(f"/api/nodes/{node['id']}/outputs").json()
    assert [o["text"] for o in outputs] == ["chef serves guest."] * 2


def test_partial_run_keeps_visible_slots_and_named_empty_nodes(client, fake_text):
    project = new_project(client)
    kept, deleted, empty = step_nodes(set_count(client, project, "script", 3).json(), "script")
    patch(client, kept["id"], prompt="handwritten")
    assert client.delete(f"/api/nodes/{deleted['id']}").status_code == 204
    patch(client, empty["id"], name="reserved")
    result = run_step(client, project, "script", "winter", 1, mode="empty").json()
    first, second = step_nodes(result, "script")
    assert first["prompt"] == "handwritten" and second["id"] == empty["id"]
    assert second["name"] == "reserved"
    plan, written = fake_text.calls
    assert "Plan positions 2 of 2" in plan["system"]
    assert 'id="reserved" position="2" total="2"' in written["messages"][0]["content"]
    arrow(client, second)
    assert fake_text.calls[-1] == written


def test_batch_is_parallel_ordered_and_charged_once(paid, billing_settings, fake_text):
    give(billing_settings, 10)
    project = new_project(paid)
    record = fake_text.complete
    both_started = asyncio.Event()
    active = peak = 0

    async def write(*args):
        nonlocal active, peak
        result = await record(*args)
        costs.report_tokens(args[4], {"prompt_tokens": 12, "completion_tokens": 3})
        if args[2] is None:
            active += 1
            peak = max(active, peak)
            if active == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=2)
            active -= 1
        return result

    fake_text.complete = write
    graph = run_step(paid, project, "script", "soups", 4).json()
    nodes = step_nodes(graph, "script")
    assert peak == 2  # worker_concurrency in the test settings
    assert len(fake_text.calls) == 5
    outputs = {o["id"]: o["text"] for o in graph["outputs"]}
    for i, node in enumerate(nodes, 1):
        assert outputs[node["selected_output_id"]].startswith(f"Result {i}: Prompt {i}:")
    assert balance(paid) == 9
    assert paid.get("/api/me").json()["used_today"]["text"] == 1
    charges = paid.app.state.store._all("SELECT input_tokens, output_tokens FROM charges")
    assert [(c["input_tokens"], c["output_tokens"]) for c in charges] == [(60, 15)]
    arrow(paid, nodes[1])
    assert balance(paid) == 8
    assert paid.get("/api/me").json()["used_today"]["text"] == 2


def test_one_failed_writer_preserves_all_old_takes_and_refunds(
    paid, billing_settings, fake_text
):
    give(billing_settings, 10)
    project = new_project(paid)
    before = run_step(paid, project, "script", "old", 2).json()
    record = fake_text.complete

    async def write(*args):
        result = await record(*args)
        if args[2] is None and "Result 2:" in result:
            raise ProviderError("second writer failed")
        return result

    fake_text.complete = write
    failed = run_step(paid, project, "script", "new", 2)
    assert failed.status_code == 502 and "second writer failed" in failed.text
    after = graph_of(paid, project)
    assert step_nodes(before, "script") == step_nodes(after, "script")
    assert after["outputs"] == before["outputs"]
    assert run_of(after, "script")["prompt"] == "old"
    assert balance(paid) == 9 and paid.get("/api/me").json()["used_today"]["text"] == 1


def test_invalid_assignments_never_shift_a_result(client, fake_text):
    project = new_project(client)
    before = step_nodes(graph_of(client, project), "script")
    record = fake_text.complete

    async def invalid(*args):
        await record(*args)
        return json.dumps(
            {"items": [{"id": "one", "prompt": " "}, {"id": "two", "prompt": "ok"}]}
        )

    fake_text.complete = invalid
    assert run_step(client, project, "script", "soups", 2).status_code == 502
    assert len(fake_text.calls) == 2 and all(c["spec"] for c in fake_text.calls)
    assert step_nodes(graph_of(client, project), "script") == before


def test_standalone_text_stays_plain(client, fake_text):
    project = new_project(client, description="Secret episode details.")
    node = new_node(client, project, "text", prompt="Just a haiku.")
    job = arrow(client, node)
    assert job["prompt"] == "Just a haiku."
    assert "Secret episode details." not in job["system"]
    assert len(fake_text.calls) == 1
