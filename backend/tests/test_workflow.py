"""Workflows: several per collection, one active (steps are a name and a
kind), and running a step with a prompt and a count."""

from __future__ import annotations

import io
import json
import zipfile
from urllib.parse import unquote

from fastapi.testclient import TestClient

from canvas_api.contract import MAX_ITEMS
from canvas_api.domain.workflow import (
    Piece,
    RunItem,
    builtin_workflow,
    column_layout,
    keep_used,
    name_images,
    parse_run,
)
from canvas_api.providers.fake import FakeTextModel

from .conftest import signed_in, wait_for_job
from .helpers import (
    cooking_project,
    graph_of,
    pipeline_template,
    run_of,
    run_step,
    set_count,
    step_nodes,
    wait_for_outputs,
)
from .test_api import connect, error_code, new_collection, new_node, new_project


def mini() -> dict:
    return {
        "id": "ignored",
        "name": "Mini",
        "steps": [
            {"key": "brief", "name": "Brief", "kind": "text"},
            {"key": "posters", "name": "Posters", "kind": "image"},
        ],
    }


def workflows(client: TestClient, collection: str) -> list[dict]:
    return client.get(f"/api/collections/{collection}/workflows").json()


def add_workflow(client: TestClient, collection: str, definition: dict):
    return client.post(
        f"/api/collections/{collection}/workflows", json={"definition": definition}
    )


def test_a_collection_starts_with_the_builtin_workflow_active(client):
    collection = new_collection(client)
    [builtin] = workflows(client, collection)
    assert builtin["id"].startswith("wfl_") and builtin["active"]
    assert (
        client.get(f"/api/collections/{collection}").json()["active_workflow_id"]
        == (builtin["id"])
    )
    assert builtin["definition"]["name"] == "General Video"
    steps = builtin["definition"]["steps"]
    assert [(s["key"], s["name"], s["kind"]) for s in steps] == [
        ("script", "Script", "text"),
        ("visuals", "Visual references", "image"),
        ("storyboard", "Storyboard", "text"),
        ("videos", "Video generation", "video"),
    ]
    assert all("output" not in s for s in steps)
    assert all(s["description"] for s in steps)
    storyboard = next(s for s in steps if s["key"] == "storyboard")
    assert f"at most {MAX_ITEMS} numbered scenes" in storyboard["description"]
    graph = graph_of(client, new_project(client, collection=collection))
    assert [len(step_nodes(graph, s["key"])) for s in steps] == [1, 0, 1, 0]
    project = graph["project"]
    expected = builtin_workflow().model_copy(update={"id": builtin["id"]})
    assert project["workflow"] == expected.model_dump(mode="json")
    # Or start it with a copy of another workflow.
    copied = new_collection(client, "Copy", workflow=mini())
    [only] = workflows(client, copied)
    assert only["definition"]["name"] == "Mini" and only["id"] != "ignored"


def test_projects_run_on_the_active_workflow(client):
    collection = new_collection(client)
    [builtin] = workflows(client, collection)
    project = new_project(client, collection=collection)
    made = add_workflow(client, collection, mini())
    assert made.status_code == 201, made.text
    other = made.json()
    assert not other["active"]
    assert graph_of(client, project)["project"]["workflow"]["name"] != "Mini"

    activated = client.post(f"/api/workflows/{other['id']}/activate")
    assert activated.status_code == 200 and activated.json()["active"]
    assert graph_of(client, project)["project"]["workflow"]["name"] == "Mini"
    # Editing the active one changes it for every project too.
    edited = client.put(
        f"/api/workflows/{other['id']}",
        json={"definition": {**mini(), "name": "Mini 2"}, "base_version": 1},
    )
    assert edited.json()["definition"]["version"] == 2
    assert graph_of(client, project)["project"]["workflow"]["name"] == "Mini 2"
    # Someone else's newer save isn't overwritten.
    stale = client.put(
        f"/api/workflows/{other['id']}", json={"definition": mini(), "base_version": 1}
    )
    assert (stale.status_code, error_code(stale)) == (409, "edit_conflict")

    twice = {**mini(), "steps": [mini()["steps"][0], mini()["steps"][0]]}
    assert add_workflow(client, collection, twice).status_code == 422
    active = client.delete(f"/api/workflows/{other['id']}")
    assert (active.status_code, error_code(active)) == (409, "validation_error")
    client.post(f"/api/workflows/{builtin['id']}/activate")
    assert client.delete(f"/api/workflows/{other['id']}").status_code == 204
    assert [w["id"] for w in workflows(client, collection)] == [builtin["id"]]


def test_a_step_can_have_a_default_count(client):
    collection = new_collection(client)
    steps = [
        {"key": "a", "name": "A", "kind": "text", "count": 4},
        {"key": "b", "name": "B", "kind": "image"},
    ]
    made = add_workflow(client, collection, {**mini(), "steps": steps}).json()
    assert [s["count"] for s in made["definition"]["steps"]] == [4, None]
    for bad in (0, 21):
        wrong = [{**steps[0], "count": bad}, steps[1]]
        assert add_workflow(client, collection, {**mini(), "steps": wrong}).status_code == 422
    [builtin] = [w for w in workflows(client, collection) if w["active"]]
    assert [s["count"] for s in builtin["definition"]["steps"]] == [1, None, 1, None]


def test_a_steps_description_goes_to_the_ai(client, fake_text):
    described = "Two-line dish ideas a five-year-old could draw."
    steps = [
        {"key": "dishes", "name": "Dishes", "kind": "text", "description": f"  {described} "},
        {"key": "posters", "name": "Posters", "kind": "image"},
    ]
    collection = new_collection(
        client, "Kids", instruction="Cozy.", workflow={**mini(), "steps": steps}
    )
    [workflow] = workflows(client, collection)
    assert workflow["definition"]["steps"][0]["description"] == f"  {described} "
    assert workflow["definition"]["steps"][1]["description"] == ""
    project = new_project(client, collection=collection)

    graph = run_step(client, project, "dishes", "soups", 1).json()
    system = fake_text.calls[-1]["system"]
    step = "This step is called “Dishes” and makes texts."
    assert f"{step}\n<step_description>\n{described}\n</step_description>\n" in system
    assert system.index("Cozy.") < system.index(described)
    node = step_nodes(graph, "dishes")[0]["id"]
    client.post(f"/api/nodes/{node}/ai-edit", json={"instruction": "shorter please"})
    assert f"<step_description>\n{described}" in fake_text.calls[-1]["system"]

    too_long = [{**steps[0], "description": "x" * 4001}, steps[1]]
    assert add_workflow(client, collection, {**mini(), "steps": too_long}).status_code == 422


def test_switching_workflows_hides_steps_without_deleting_them(client):
    collection = new_collection(client)
    [builtin] = workflows(client, collection)
    project = new_project(client, collection=collection)
    graph = run_step(client, project, "script", "soups", 2).json()
    scripts = [n["id"] for n in step_nodes(graph, "script")]
    other = add_workflow(client, collection, mini()).json()

    client.post(f"/api/workflows/{other['id']}/activate")
    graph = graph_of(client, project)
    assert step_nodes(graph, "script") == [] and graph["runs"] == []
    client.post(f"/api/workflows/{builtin['id']}/activate")
    graph = graph_of(client, project)
    assert [n["id"] for n in step_nodes(graph, "script")] == scripts
    assert [r["step"] for r in graph["runs"]] == ["script", "storyboard"]


def test_the_active_workflow_cant_change_while_a_step_runs(settings, fake_image):
    from canvas_api.app import create_app
    from canvas_api.contract import Operation

    from .conftest import signed_in

    slow = FakeTextModel(delay_s=0.5)
    with signed_in(
        create_app(settings, {Operation.image_generate: fake_image}, slow)
    ) as client:
        collection = new_collection(client)
        [builtin] = workflows(client, collection)
        other = add_workflow(client, collection, mini()).json()
        project = new_project(client, collection=collection)
        started = client.post(
            f"/api/projects/{project}/workflow/steps/script/run",
            json={"prompt": "soups", "count": 1},
        )
        assert started.status_code == 202
        busy = client.post(f"/api/workflows/{other['id']}/activate")
        assert (busy.status_code, error_code(busy)) == (409, "workflow_locked")
        edit = client.put(
            f"/api/workflows/{builtin['id']}", json={"definition": builtin["definition"]}
        )
        assert edit.status_code == 409
        # An inactive one can be edited meanwhile.
        assert (
            client.put(f"/api/workflows/{other['id']}", json={"definition": mini()}).status_code
            == 200
        )


def test_a_text_step_makes_one_node_per_result(client, fake_text):
    collection = new_collection(client, "Kids", instruction="Cozy, for kids.")
    project = new_project(client, collection=collection)
    response = run_step(client, project, "script", "winter soups", 3)
    assert response.status_code == 200, response.text
    graph = response.json()
    nodes = step_nodes(graph, "script")
    assert [(n["name"], n["kind"], n["workflow_item"]) for n in nodes] == [
        ("script_1", "text", 1),
        ("script_2", "text", 2),
        ("script_3", "text", 3),
    ]
    outputs = {o["id"]: o for o in graph["outputs"]}
    assert outputs[nodes[0]["selected_output_id"]]["text"].startswith("Result 1:")
    assert run_of(graph, "script") | {"updated_at": None} == {
        "step": "script",
        "prompt": "winter soups",
        "count": 3,
        "status": "done",
        "error": None,
        "updated_at": None,
        "manual": False,
    }
    call, *writers = fake_text.calls
    assert len(writers) == 3
    assert all(w["spec"] is None for w in writers)
    assert (
        "Cozy, for kids." in call["system"]
        and "<collection_instruction>\nCozy, for kids.\n</collection_instruction>"
        in call["system"]
        and "This step is called “Script”" in call["system"]
    )
    assert "exactly 3" in call["system"]
    assert call["messages"][0]["content"] == "<request>\nwinter soups\n</request>"
    schema = call["spec"].schema["properties"]["items"]
    assert (schema["minItems"], schema["maxItems"]) == (3, 3)

    # Running again replaces the step's nodes.
    again = run_step(client, project, "script", "summer salads", 2).json()
    assert [n["name"] for n in step_nodes(again, "script")] == ["script_1", "script_2"]
    assert all(n["id"] not in {m["id"] for m in nodes} for n in step_nodes(again, "script"))


def test_independent_results_are_used_by_mentioning_their_ids(client, fake_text, fake_image):
    project = cooking_project(client)
    run_step(client, project, "dishes", "winter soups", 2)
    # Nothing flows to the next step by itself.
    run_step(client, project, "characters", "a mascot", 1)
    assert fake_text.calls[-1]["messages"][0]["content"] == "<request>\na mascot\n</request>"

    fake_image.gate.clear()  # keep the new image jobs running while we look
    graph = run_step(client, project, "characters", "a mascot for dishes_2", 2).json()
    call = fake_text.calls[-1]
    sent = call["messages"][0]["content"]
    assert sent.startswith('<reference id="dishes_2">\nResult 2:')
    assert sent.endswith("<request>\na mascot for dishes_2\n</request>")
    assert "write that id exactly as it is" in call["system"]
    nodes = step_nodes(graph, "characters")
    assert [n["name"] for n in nodes] == ["characters_1", "characters_2"]
    # Each prompt keeps the mention, so the dish is linked as an input.
    assert all("dishes_2" in n["prompt"] for n in nodes)
    dish = step_nodes(graph, "dishes")[1]
    into = [e for e in graph["edges"] if e["target_node_id"] == nodes[0]["id"]]
    assert [(e["source_node_id"], e["workflow"]) for e in into] == [(dish["id"], False)]
    # Each image is generated right away.
    assert len(graph["active_jobs"]) == 2
    fake_image.gate.set()
    for job in graph["active_jobs"]:
        assert wait_for_job(client, job["id"])["status"] == "succeeded"


def test_mentioned_images_are_shown_to_the_model(client, fake_text, fake_image):
    project = new_project(client)
    run_step(client, project, "visuals", "a fox", 1)
    wait_for_outputs(client, project, "visuals")
    run_step(client, project, "storyboard", "a soup for visuals_1", 2)
    call = fake_text.calls[-1]
    assert call["messages"][0]["content"].startswith(
        '<reference id="visuals_1">\n(an image, attached as image 1. In what you '
        "write, call it visuals_1, never image 1.)\n</reference>"
    )
    assert len(call["images"]) == 1


def test_image_labels_in_written_prompts_become_ids(client, fake_text, fake_image):
    project = new_project(client)
    run_step(client, project, "visuals", "a fox", 1)
    wait_for_outputs(client, project, "visuals")
    # The fake model echoes the request: as if it wrote "image 1" itself.
    graph = run_step(
        client, project, "storyboard", "a soup for visuals_1, in the style of image 1", 1
    ).json()
    text = next(
        o for o in graph["outputs"] if o["node_id"] == step_nodes(graph, "storyboard")[0]["id"]
    )
    assert "for visuals_1, in the style of visuals_1" in text["text"]
    assert "image 1" not in text["text"]


def test_name_images_replaces_only_mentioned_labels():
    refs = [
        Piece(kind="image", label="image 1", name="小獭女仆"),
        Piece(kind="text", text="a story", name="script"),
        Piece(kind="image", label="image 2", name="fox"),
    ]
    items = [
        "参照图片 image 1 画风，和图片2一起",
        "Image 2 and image 3 and image 12; myimage 1 stays",
        "参照图片1的配色",
    ]
    assert name_images(items, refs) == [
        "参照图片 小獭女仆 画风，和fox一起",
        "fox and image 3 and image 12; myimage 1 stays",
        "参照小獭女仆的配色",
    ]
    assert name_images(["image 1"], []) == ["image 1"]


def download(client: TestClient, project: str, step: str):
    return client.get(f"/api/projects/{project}/workflow/steps/{step}/download")


def test_download_a_step_as_a_zip_in_order(client, fake_text, fake_image):
    project = new_project(client, "Winter / menu")
    # Nothing yet.
    assert download(client, project, "script").status_code == 404
    assert download(client, project, "nope").status_code == 404

    run_step(client, project, "script", "winter soups", 3)
    response = download(client, project, "script")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    disposition = unquote(response.headers["content-disposition"])
    assert disposition.endswith("Winter-menu_step1_Script.zip")
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.namelist() == ["script_01.txt", "script_02.txt", "script_03.txt"]
    graph = graph_of(client, project)
    outputs = {o["id"]: o for o in graph["outputs"]}
    for node in step_nodes(graph, "script"):
        text = outputs[node["selected_output_id"]]["text"]
        assert archive.read(f"script_0{node['workflow_item']}.txt").decode() == text

    run_step(client, project, "visuals", "a fox", 2)
    wait_for_outputs(client, project, "visuals")
    archive = zipfile.ZipFile(io.BytesIO(download(client, project, "visuals").content))
    names = archive.namelist()
    assert [n.rsplit(".", 1)[0] for n in names] == ["visuals_01", "visuals_02"]
    assert all(archive.read(n) for n in names)


def test_editors_can_download_but_outsiders_cannot(client, fake_text, fake_image):
    project = new_project(client)
    run_step(client, project, "script", "soups", 1)
    stranger = signed_in(client.app, "stranger@example.com")
    assert download(stranger, project, "script").status_code == 404


def test_old_one_to_one_steps_read_as_plain_steps(client):
    # Definitions saved with the removed `output` setting still load.
    definition = {
        "id": "x",
        "name": "Old",
        "steps": [
            {"key": "a", "name": "A", "kind": "text", "output": "one_to_one", "carry": "none"},
            {"key": "b", "name": "B", "kind": "text", "output": "independent", "carry": "none"},
            {"key": "c", "name": "C", "kind": "text", "output": "one_to_one"},
        ],
    }
    collection = new_collection(client, "Old", workflow=definition)
    saved = client.get(f"/api/collections/{collection}/workflows").json()[0]["definition"]
    assert [s["carry"] for s in saved["steps"]] == ["none", "none", "all"]
    assert all("output" not in s for s in saved["steps"])


def test_runs_are_checked(client):
    project = new_project(client)
    assert run_step(client, project, "script", "x", None).status_code == 422  # how many?
    assert run_step(client, project, "script", "x", 0).status_code == 422
    assert run_step(client, project, "script", "x", 21).status_code == 422
    assert run_step(client, project, "nope", "x", 1).status_code == 404
    assert parse_run('{"items": [" a ", "", "b", "c"]}', 2) == [RunItem("a"), RunItem("b")]
    named = '{"items": [{"id": " 怪人 ", "content": " x "}, {"id": "", "content": "y"}, "z"]}'
    assert parse_run(named, 3) == [RunItem("x", "怪人"), RunItem("y"), RunItem("z")]


# --- node IDs given by the model -----------------------------------------------------


def answer_with(fake_text, *named: tuple[str | None, str]) -> None:
    """Make the fake model answer the next runs with these (id, content) items."""
    complete = fake_text.complete

    async def scripted(system, messages, spec=None, images=None, model=""):
        if spec is None or spec.name != "run":
            return await complete(system, messages, spec, images, model)
        await complete(system, messages, spec, images, model)  # recorded
        fields = spec.schema["properties"]["items"]["items"]["properties"]
        field = "prompt" if "prompt" in fields else "content"
        items = [{"id": i or "", field: c} for i, c in named]
        return json.dumps({"items": items})

    fake_text.complete = scripted


def test_the_model_names_a_steps_nodes(client, fake_text, fake_image):
    project = new_project(client)
    new_node(client, project, name="小獭女仆")
    answer_with(fake_text, ("怪人", "角色名：怪人，狂野"), ("帅气科学家", "角色名：帅气科学家"))
    graph = run_step(client, project, "visuals", "怪人和帅气科学家", 2).json()
    assert [n["name"] for n in step_nodes(graph, "visuals")] == ["怪人", "帅气科学家"]
    call = fake_text.calls[-1]
    assert call["spec"].schema["properties"]["items"]["items"]["required"] == ["id", "content"]
    assert "IDs already in the project (小獭女仆)" in call["system"]

    wait_for_outputs(client, project, "visuals")

    # A node generated on its own keeps its ID.
    first = step_nodes(graph_of(client, project), "visuals")[0]
    job = client.post(f"/api/nodes/{first['id']}/generate").json()
    assert wait_for_job(client, job["id"])["status"] == "succeeded"
    assert step_nodes(graph_of(client, project), "visuals")[0]["name"] == "怪人"

    # Run again: named afresh. The step's own IDs aren't "taken" (they're
    # being replaced), and the model isn't asked to keep them.
    answer_with(fake_text, ("狂野怪人", "a"), ("老科学家", "b"))
    graph = run_step(client, project, "visuals", "怪人和帅气科学家", 2).json()
    assert [n["name"] for n in step_nodes(graph, "visuals")] == ["狂野怪人", "老科学家"]
    call = fake_text.calls[-1]
    assert "IDs already in the project (小獭女仆)" in call["system"]
    assert "帅气科学家" not in call["system"]
    wait_for_outputs(client, project, "visuals")


def test_given_names_are_cleaned_and_made_unique(client, fake_text):
    project = new_project(client)
    new_node(client, project, kind="text", name="怪人")
    answer_with(
        fake_text,
        ("怪人", "a"),  # taken by another node
        ("狂野 怪人!", "b"),  # not a valid ID
        (None, "c"),  # none given
        ("!!!", "d"),  # nothing usable
        ("A-very-long-name-that-goes-on-and-on", "e"),
        ("dish", "f"),
        ("DISH", "g"),  # the same ignoring case
    )
    graph = run_step(client, project, "script", "soups", 7).json()
    assert [n["name"] for n in step_nodes(graph, "script")] == [
        "怪人_2",
        "狂野_怪人",
        "script_3",
        "script_4",
        "A-very-long-name-that-go",
        "dish",
        "DISH_2",
    ]


def test_a_name_in_a_siblings_prompt_gets_its_number(client, fake_text, fake_image):
    # 怪人 is in the scientist's prompt: as is, it would be the scientist's
    # input before it has an image, and that generation would fail.
    project = new_project(client)
    answer_with(fake_text, ("怪人", "a wild man"), ("科学家", "怪人 turned scientist"))
    graph = run_step(client, project, "visuals", "two looks", 2).json()
    nodes = step_nodes(graph, "visuals")
    assert [n["name"] for n in nodes] == ["怪人_1", "科学家"]
    assert not [e for e in graph["edges"] if e["target_node_id"] == nodes[1]["id"]]
    wait_for_outputs(client, project, "visuals")
    assert all(
        n["selected_output_id"] for n in step_nodes(graph_of(client, project), "visuals")
    )


def test_the_prompt_is_optional_when_the_model_writes(client, fake_text):
    project = new_project(client)
    graph = run_step(client, project, "script", "  ", 2).json()
    assert len(step_nodes(graph, "script")) == 2
    call = fake_text.calls[-1]
    assert "There's no <request> this time" in call["system"]
    assert "<request>" not in call["messages"][0]["content"]


def test_media_steps_are_filled_in_then_generated(client, fake_text, fake_image):
    project = new_project(client)
    url = f"/api/projects/{project}/workflow/steps/visuals"
    early = client.post(f"{url}/generate")
    assert (early.status_code, error_code(early)) == (409, "workflow_blocked")
    graph = run_step(client, project, "visuals", "a fox", 2, generate=False).json()
    nodes = step_nodes(graph, "visuals")
    assert [bool(n["prompt"]) for n in nodes] == [True, True]
    assert graph["active_jobs"] == [] and not any(n["selected_output_id"] for n in nodes)
    # A blank prompt holds the step back.
    client.patch(f"/api/nodes/{nodes[1]['id']}", json={"prompt": " "})
    blank = client.post(f"{url}/generate")
    assert (blank.status_code, error_code(blank)) == (409, "workflow_blocked")
    client.patch(f"/api/nodes/{nodes[1]['id']}", json={"prompt": "a grey fox"})
    fake_image.gate.clear()  # else a job may finish before the graph is read
    graph = client.post(f"{url}/generate").json()
    assert len(graph["active_jobs"]) == 2
    fake_image.gate.set()
    text = client.post(f"/api/projects/{project}/workflow/steps/script/generate")
    assert (text.status_code, error_code(text)) == (409, "not_generatable")
    wait_for_outputs(client, project, "visuals")


def test_video_lengths_come_from_the_model(client, fake_text, fake_video):
    project = pipeline_template(client, "text", "video")
    run_step(client, project, "prompts", "two scenes, 8 s and 12 s", 2)
    graph = run_step(client, project, "scenes", "", 2, generate=False).json()
    call = fake_text.calls[-1]
    assert "length in whole `seconds`, from 4 to 15" in call["system"]
    item = call["spec"].schema["properties"]["items"]["items"]
    assert item["required"] == ["id", "content", "seconds", "uses"]
    assert [n["params"]["duration_s"] for n in step_nodes(graph, "scenes")] == [5, 6]
    # Out of range or not a number: kept to what Seedance takes, or left out.
    raw = '{"items": [{"content": "a", "seconds": 40}, {"content": "b", "seconds": 2.6},'
    raw += ' {"content": "c", "seconds": "x"}]}'
    assert [i.seconds for i in parse_run(raw, 3)] == [15, 4, None]


def test_a_workflow_node_is_editable_but_keeps_its_kind(client):
    project = new_project(client)
    node = step_nodes(run_step(client, project, "visuals", "a fox", 1).json(), "visuals")[0]
    retyped = client.patch(f"/api/nodes/{node['id']}", json={"kind": "text"})
    assert (retyped.status_code, error_code(retyped)) == (409, "workflow_locked")
    assert (
        client.patch(f"/api/nodes/{node['id']}", json={"prompt": "a red fox"}).status_code
        == 200
    )


def test_a_steps_count_is_its_nodes(client):
    project = new_project(client)
    # The default count (the script's: 1) is placed as empty nodes.
    [script] = step_nodes(graph_of(client, project), "script")
    assert (script["name"], script["prompt"], script["selected_output_id"]) == (None, "", None)
    # Deleted, it stays deleted.
    assert client.delete(f"/api/nodes/{script['id']}").status_code == 204
    assert step_nodes(graph_of(client, project), "script") == []

    made = step_nodes(set_count(client, project, "visuals", 3).json(), "visuals")
    assert [n["position"]["y"] for n in made] == sorted({n["position"]["y"] for n in made})
    first, second, third = (n["id"] for n in made)
    client.patch(f"/api/nodes/{second}", json={"prompt": "a fox"})
    # Fewer removes empty ones, from the end; never one with something in it.
    left = step_nodes(set_count(client, project, "visuals", 2).json(), "visuals")
    assert [n["id"] for n in left] == [first, second]
    left = step_nodes(set_count(client, project, "visuals", 1).json(), "visuals")
    assert [n["id"] for n in left] == [second]
    refused = set_count(client, project, "visuals", 0)
    assert (refused.status_code, error_code(refused)) == (409, "workflow_blocked")
    assert client.delete(f"/api/nodes/{second}").status_code == 204
    assert step_nodes(set_count(client, project, "visuals", 0).json(), "visuals") == []


def test_a_run_can_fill_only_the_empty_nodes(client, fake_text):
    project = new_project(client)
    [kept] = step_nodes(run_step(client, project, "script", "soups", 1).json(), "script")
    set_count(client, project, "script", 3)

    graph = run_step(client, project, "script", "soups", 1, mode="empty").json()
    nodes = step_nodes(graph, "script")
    assert nodes[0] == kept
    assert all(n["selected_output_id"] and n["name"] for n in nodes)
    assert len({n["name"] for n in nodes}) == 3
    call, *writers = fake_text.calls[-3:]
    assert "Plan exactly 2 separate results" in call["system"]
    assert all("<existing" not in w["messages"][0]["content"] for w in writers)
    assert f'<existing id="{kept["name"]}">' in call["messages"][0]["content"]
    full = run_step(client, project, "script", "soups", 1, mode="empty")
    assert (full.status_code, error_code(full)) == (409, "workflow_blocked")


def test_filling_empty_videos_gives_prompts_and_lengths(client):
    project = pipeline_template(client, "text", "video")
    mine, _, _ = step_nodes(set_count(client, project, "scenes", 3).json(), "scenes")
    client.patch(f"/api/nodes/{mine['id']}", json={"prompt": "my own scene"})
    graph = run_step(client, project, "scenes", "", 1, generate=False, mode="empty").json()
    kept, *filled = step_nodes(graph, "scenes")
    assert (kept["prompt"], kept["params"]["duration_s"]) == ("my own scene", 4)
    assert [n["prompt"].split(":")[0] for n in filled] == ["Result 1", "Result 2"]
    assert [n["params"]["duration_s"] for n in filled] == [5, 6]


def test_generating_only_the_nodes_without_a_result(client, fake_image):
    project = new_project(client)
    url = f"/api/projects/{project}/workflow/steps/visuals/generate"
    made = step_nodes(run_step(client, project, "visuals", "a fox", 1).json(), "visuals")
    wait_for_outputs(client, project, "visuals")
    set_count(client, project, "visuals", 3)
    _, second, third = step_nodes(graph_of(client, project), "visuals")
    client.patch(f"/api/nodes/{second['id']}", json={"prompt": "a grey fox"})
    blank = client.post(url, json={"mode": "empty"})  # the third has no prompt
    assert (blank.status_code, error_code(blank)) == (409, "workflow_blocked")
    client.patch(f"/api/nodes/{third['id']}", json={"prompt": "a white fox"})
    fake_image.gate.clear()
    jobs = client.post(url, json={"mode": "empty"}).json()["active_jobs"]
    assert {j["node_id"] for j in jobs} == {second["id"], third["id"]}
    jobs = client.post(url, json={"mode": "all"}).json()["active_jobs"]
    assert made[0]["id"] in {j["node_id"] for j in jobs} and len(jobs) == 3
    fake_image.gate.set()


def test_takes_on_text_nodes(client):
    project = new_project(client)
    node = step_nodes(run_step(client, project, "script", "soups", 1).json(), "script")[0]
    take = client.post(f"/api/nodes/{node['id']}/takes", json={"text": "my own"}).json()
    outputs = client.get(f"/api/nodes/{node['id']}/outputs").json()
    assert outputs[0]["id"] == take["id"] and len(outputs) == 2


def test_text_results_get_the_prompt_that_makes_them(client, fake_text):
    project = pipeline_template(client)
    graph = run_step(client, project, "prompts", "two ideas", 2).json()
    nodes = step_nodes(graph, "prompts")
    # Each result's own prompt goes in its node (the fake writes "Prompt n: ...").
    assert [n["prompt"].split(":")[0] for n in nodes] == ["Prompt 1", "Prompt 2"]
    plan, first, second = fake_text.calls
    assert plan["spec"].schema["properties"]["items"]["items"]["required"] == ["id", "prompt"]
    for n, call in zip(nodes, [first, second], strict=True):
        assert n["prompt"] in call["messages"][0]["content"]
    # Media steps still get their prompts as the item itself.
    graph = run_step(client, project, "scenes", "a scene", 1, generate=False).json()
    assert step_nodes(graph, "scenes")[0]["prompt"].startswith("Result 1:")


def test_each_prompt_keeps_only_the_mentions_it_uses():
    ids = ["fox", "fox_2", "兔子"]

    def kept(text: str, *uses: str) -> str:
        return keep_used(RunItem(text, uses=uses), ids).text

    # Listed but not written: added. Not listed: left out.
    assert kept("a meadow", "fox") == "a meadow fox"
    assert kept("the fox runs", "FOX") == "the fox runs"
    assert kept("an empty room") == "an empty room"
    # An ID the request didn't mention can't be added.
    assert kept("a hill", "wolf") == "a hill"
    assert kept("兔子 at dusk", "兔子", "fox") == "兔子 at dusk fox"
    # One ID inside a longer one doesn't count as written.
    assert kept("fox_2 and redfox", "fox") == "fox_2 and redfox fox"

    answer = json.dumps(
        {
            "items": [
                {"id": "a", "content": "x", "uses": ["fox", " "]},
                {"id": "b", "content": "y", "uses": []},
            ]
        }
    )
    assert [i.uses for i in parse_run(answer, 2)] == [("fox",), ()]


def test_media_runs_ask_which_mentions_each_prompt_uses(client, fake_image):
    class Forgetful(FakeTextModel):
        """Writes prompts that name nothing; only the first says it uses one."""

        async def complete(self, system, messages, spec=None, images=None, model=""):
            self.calls.append({"system": system, "spec": spec})
            items = [
                {"id": f"s{n}", "content": f"scene {n}", "uses": ["characters_1"][: 2 - n]}
                for n in (1, 2)
            ]
            return json.dumps({"items": items})

    project = cooking_project(client)
    run_step(client, project, "characters", "a fox", 1)
    wait_for_outputs(client, project, "characters")
    model = client.app.state.text_model = Forgetful()
    graph = run_step(
        client, project, "dish_images", "dishes for characters_1", 2, generate=False
    )
    [call] = model.calls
    assert "only those: a prompt that doesn't show it must not name it" in call["system"]
    assert "uses" in call["spec"].schema["properties"]["items"]["items"]["required"]
    prompts = [n["prompt"] for n in step_nodes(graph.json(), "dish_images")]
    assert prompts == ["scene 1 characters_1", "scene 2"]


def test_new_video_nodes_take_the_collections_ratio(client, fake_text, fake_video):
    project = pipeline_template(client, "text", "video")
    collection = graph_of(client, project)["project"]["collection_id"]
    url = f"/api/collections/{collection}"
    assert client.get(url).json()["default_video_ratio"] == "9:16"
    before = new_node(client, project, kind="video")

    version = client.get(url).json()["version"]
    saved = client.patch(url, json={"version": version, "default_video_ratio": "16:9"})
    assert saved.json()["default_video_ratio"] == "16:9"

    def ratio(node: dict) -> str:
        return node["params"]["ratio"]

    assert ratio(new_node(client, project, kind="video")) == "16:9"
    switched = new_node(client, project, kind="image")["id"]
    patched = client.patch(f"/api/nodes/{switched}", json={"kind": "video"}).json()
    assert ratio(patched) == "16:9"
    # A ratio given with the node is kept; nodes already made don't change.
    params = {"kind": "video", "ratio": "1:1"}
    body = {"kind": "video", "position": {"x": 0, "y": 0}, "params": params}
    chosen = client.post(f"/api/projects/{project}/nodes", json=body).json()
    assert ratio(chosen) == "1:1"
    [old] = [n for n in graph_of(client, project)["nodes"] if n["id"] == before["id"]]
    assert ratio(old) == "9:16"


def test_a_runs_videos_take_the_collections_ratio(client, fake_text, fake_video):
    # Filled in by a run: the model gives the length, the collection the ratio.
    project = pipeline_template(client, "text", "video")
    url = f"/api/collections/{graph_of(client, project)['project']['collection_id']}"
    version = client.get(url).json()["version"]
    client.patch(url, json={"version": version, "default_video_ratio": "16:9"})
    run_step(client, project, "prompts", "two scenes, 8 s and 12 s", 2)
    graph = run_step(client, project, "scenes", "", 2, generate=False).json()
    nodes = step_nodes(graph, "scenes")
    assert [(n["params"]["ratio"], n["params"]["duration_s"]) for n in nodes] == [
        ("16:9", 5),
        ("16:9", 6),
    ]


def test_new_nodes_take_the_collections_defaults(client, fake_text, fake_video):
    project = pipeline_template(client, "text", "video")
    url = f"/api/collections/{graph_of(client, project)['project']['collection_id']}"
    defaults = client.get(url).json()["node_defaults"]
    defaults["text"] = {"model": "gpt-6.1-terra"}
    defaults["image"] |= {"model": "seedream-4.5", "size": "1024x1536"}
    defaults["video"] = {
        "model": "wan-3.0",
        "resolution": "720p",
        "duration_s": 10,
        "generate_audio": False,
    }

    def save(**changes):
        version = client.get(url).json()["version"]
        return client.patch(url, json={"version": version, **changes})

    assert save(node_defaults=defaults).json()["node_defaults"] == defaults
    # A model of another kind, or unknown, is refused; other changes keep them.
    wrong = defaults | {"text": {"model": "wan-3.0"}}
    assert save(node_defaults=wrong).status_code == 422
    assert save(name="renamed").json()["node_defaults"] == defaults

    for kind in ("text", "image", "video"):
        params = new_node(client, project, kind=kind)["params"]
        assert params | defaults[kind] == params
    # A run's own length wins; the rest is the collection's.
    run_step(client, project, "prompts", "two scenes, 8 s and 12 s", 2)
    graph = run_step(client, project, "scenes", "", 2, generate=False).json()
    made = [n["params"] for n in step_nodes(graph, "scenes")]
    assert [(p["model"], p["resolution"], p["duration_s"]) for p in made] == [
        ("wan-3.0", "720p", 5),
        ("wan-3.0", "720p", 6),
    ]


def test_defaults_and_runs_keep_to_the_video_models_limits(client, fake_text):
    project = pipeline_template(client, "text", "video")
    url = f"/api/collections/{graph_of(client, project)['project']['collection_id']}"
    current = client.get(url).json()
    veo = current["node_defaults"] | {
        "video": current["node_defaults"]["video"] | {"model": "veo-3.1"}
    }

    def save(**changes):
        version = client.get(url).json()["version"]
        return client.patch(url, json={"version": version, **changes})

    # Veo makes no 480p, and only 16:9 or 9:16.
    assert save(node_defaults=veo).status_code == 422
    veo["video"] |= {"resolution": "720p", "duration_s": 8}
    assert save(node_defaults=veo).status_code == 200
    assert save(default_video_ratio="1:1").status_code == 422

    run_step(client, project, "prompts", "two scenes, 8 s and 12 s", 2)
    graph = run_step(client, project, "scenes", "", 2, generate=False).json()
    lengths = [n["params"]["duration_s"] for n in step_nodes(graph, "scenes")]
    assert lengths == [4, 6]  # the text model asked for 5 and 6


def test_a_steps_column_pushes_the_later_ones_right(client, fake_text):
    project = pipeline_template(client, "text", "text")
    run_step(client, project, "prompts", "two", 2)
    run_step(client, project, "scenes", "two", 2)

    def columns(graph: dict, step: str) -> set[float]:
        return {n["position"]["x"] for n in step_nodes(graph, step)}

    graph = graph_of(client, project)
    assert (columns(graph, "prompts"), columns(graph, "scenes")) == ({680}, {1240})

    # A step added between them: its column is next, and the later one moves on.
    collection = graph["project"]["collection_id"]
    [workflow] = workflows(client, collection)
    definition = workflow["definition"]
    definition["steps"].insert(1, {"key": "cast", "name": "Cast", "kind": "text"})
    saved = client.put(f"/api/workflows/{workflow['id']}", json={"definition": definition})
    assert saved.status_code == 200, saved.text
    run_step(client, project, "cast", "one", 1)
    graph = graph_of(client, project)
    assert columns(graph, "cast") == {1240}
    assert columns(graph, "scenes") == {1800}
    assert [n["position"]["y"] for n in step_nodes(graph, "scenes")] == [60, 660]


def test_column_layout_keeps_steps_left_to_right():
    workflow = builtin_workflow()
    keys = [s.key for s in workflow.steps]
    # Nothing else yet: a step sits at its own place.
    assert column_layout(workflow, keys[2], {}) == (1800, {})
    # An earlier step moved far right: this one goes after it.
    assert column_layout(workflow, keys[1], {keys[0]: [3000]}) == (3560, {})
    # Later steps are pushed only as far as needed, keeping their spread.
    placed = {keys[2]: [1240, 1300], keys[3]: [5000]}
    assert column_layout(workflow, keys[1], placed) == (1240, {keys[2]: 560})


def test_a_prompt_links_a_node_of_its_own_step_only_once_generated(
    client, fake_text, fake_image
):
    project = new_project(client)
    graph = run_step(client, project, "visuals", "mascots", 2, generate=False).json()
    first, second = step_nodes(graph, "visuals")
    client.patch(f"/api/nodes/{second['id']}", json={"prompt": f"{first['name']} from behind"})

    def into_second():
        edges = graph_of(client, project)["edges"]
        return [e["source_node_id"] for e in edges if e["target_node_id"] == second["id"]]

    # No output yet: the name is only text, and doesn't hold up generating.
    assert into_second() == []
    job = client.post(f"/api/nodes/{first['id']}/generate", json={})
    assert job.status_code == 202, job.text
    assert wait_for_job(client, job.json()["id"])["status"] == "succeeded"
    assert into_second() == [first["id"]]


def test_an_ungenerated_node_of_the_step_cant_be_linked_by_hand(client, fake_text, fake_image):
    project = new_project(client)
    graph = run_step(client, project, "visuals", "mascots", 2, generate=False).json()
    first, second = step_nodes(graph, "visuals")
    client.patch(f"/api/nodes/{second['id']}", json={"prompt": "a mascot"})

    refused = connect(client, project, first["id"], second["id"])
    assert (refused.status_code, error_code(refused)) == (409, "missing_ref_output")
    after = graph_of(client, project)
    assert after["edges"] == []
    assert step_nodes(after, "visuals")[1]["prompt"] == "a mascot"
