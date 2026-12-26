"""Video prompt writing through the real workflow and edit routes, offline."""

from __future__ import annotations

import json

import pytest

from canvas_api.catalog import Catalog
from canvas_api.contract import MediaKind
from canvas_api.domain.video_prompt import VideoTarget, video_directions
from canvas_api.providers.fake import FakeTextModel
from canvas_api.providers.openrouter import build_body

from .conftest import wait_for_job
from .helpers import (
    cooking_project,
    graph_of,
    pipeline_template,
    run_step,
    set_count,
    step_nodes,
    wait_for_outputs,
)
from .test_ai_edit import ai_edit
from .test_api import (
    default_collection,
    generate,
    new_collection,
    new_node,
    new_project,
    patch_collection,
)
from .test_plans import add_free, subscribe
from .test_white_model import patch, set_up, turn

ACTION = "Show the action from onset through completion"
SOUND = "Keep requested audio"
NO_MUSIC = "No background music"
SILENT = "This clip is silent"
BLOCKOUT = "The attached white model"


@pytest.mark.parametrize("audio", [True, False])
@pytest.mark.parametrize(
    "model", ["seedance-2.0", "seedance-2.0-beijing", "seedance-2.5", "wan-3.0", "veo-3.1"]
)
def test_shared_video_rules_across_models(model, audio):
    target = VideoTarget(Catalog(ark=True).get(MediaKind.video, model), audio)
    directions = video_directions([target])
    assert directions.count(ACTION) == 1
    assert (NO_MUSIC in directions) == audio
    assert (SILENT in directions) != audio


@pytest.mark.parametrize("audio", [True, False])
def test_shared_video_principles_in_drafts_and_rewrites(client, fake_text, audio):
    model = "seedance-2.0"
    collection = default_collection(client)
    defaults = client.get(f"/api/collections/{collection}").json()["node_defaults"]
    defaults["video"].update(model=model, generate_audio=audio)
    response = patch_collection(client, collection, node_defaults=defaults)
    assert response.status_code == 200, response.text
    project = new_project(client)
    brief = "一镜到底，角色说“Ready.” 保留脚步声。只在第二段结尾加入钢琴配乐。"
    graph = run_step(client, project, "videos", brief, 2, generate=False).json()
    first, second = step_nodes(graph, "videos")
    assert first["params"]["model"] == model
    assert first["params"]["generate_audio"] is audio
    assert ai_edit(client, second["id"], "").status_code == 200
    draft, rewrite = fake_text.calls
    assert draft["spec"].schema["properties"]["items"]["minItems"] == 2
    assert rewrite["spec"].schema["required"] == ["content", "seconds", "uses"]
    for call in (draft, rewrite):
        system = call["system"]
        assert f"<request>\n{brief}\n</request>" in call["messages"][0]["content"]
        assert system.count(ACTION) == 1
        assert "Follow the user's explicit directions over these defaults" in system
        assert "without replaying or anticipating" in system
        assert "timing, actions and dialogue from the current storyboard scene" in system
        assert "Without a storyboard, follow the matching script scene" in system
        assert "Use other text references only for appearance and continuity" in system
        assert "contact and resulting motion" in system
        assert "Preserve requested timing and verbatim dialogue" in system
        assert "one camera movement" not in system
        assert "same cast, props" not in system
        assert BLOCKOUT not in system
        if audio:
            assert system.count(NO_MUSIC) == 1
            assert "dialogue and sound effects" in system
            assert "explicitly requests music for this clip" in system
            assert SILENT not in system
        else:
            assert NO_MUSIC not in system
            assert SILENT in system
    assert "Make them different" not in draft["system"]
    assert "Match each clip to its scene" in draft["system"]
    assert "clip 2 in the step" in rewrite["system"]


def test_mixed_fill_follows_visible_positions_and_each_models_lengths(client, fake_text):
    project, _, white = set_up(client)
    nodes = step_nodes(set_count(client, project, "videos", 6).json(), "videos")
    deleted, first, kept, third, fourth, fifth = nodes
    assert client.delete(f"/api/nodes/{deleted['id']}").status_code == 204
    patch(client, kept["id"], prompt="Keep this clip")
    patch(
        client,
        first["id"],
        params={**first["params"], "model": "veo-3.1", "resolution": "720p"},
    )
    patch(
        client,
        third["id"],
        params={**third["params"], "model": "seedance-2.5", "generate_audio": False},
        white_model_id=white,
    )
    patch(client, fourth["id"], params={**fourth["params"], "model": "wan-3.0"})
    patch(client, fifth["id"], params={**fifth["params"], "model": "seedance-2.5"})

    graph = run_step(
        client, project, "videos", "Follow the script", 1, generate=False, mode="empty"
    ).json()
    [call] = fake_text.calls
    system = call["system"]
    assert "clip positions 1, 3, 4, 5" in system
    assert system.count(ACTION) == 1
    assert f"Apply only to output item 2. {SILENT}" in system
    assert f"Apply only to output items 1, 3, 4. {SOUND}" in system
    assert system.count(NO_MUSIC) == 1
    assert f"Apply only to output item 2. {BLOCKOUT}" in system
    filled = step_nodes(graph, "videos")
    # The fake requests 5/6/7/8 s. Veo fits the first to 4, Wan keeps 7.
    assert [n["params"]["duration_s"] for n in filled] == [4, 4, 6, 7, 8]
    assert filled[1]["prompt"] == "Keep this clip"
    assert filled[2]["white_model_id"] == white
    assert not filled[2]["params"]["generate_audio"]
    assert ai_edit(client, third["id"], "").status_code == 200
    assert "clip 3 in the step" in fake_text.calls[-1]["system"]


def test_blockout_only_on_full_rewrite_and_render_prefix_only_once(
    client, fake_text, fake_video
):
    project, node, white = set_up(client)
    text = "厨师打开盖子，说“Ready.”"
    patch(
        client,
        node["id"],
        prompt=text,
        params={**node["params"], "model": "seedance-2.5"},
        white_model_id=white,
    )
    turn(client, False)  # hiding the picker keeps the node's actual attachment
    assert ai_edit(client, node["id"], "").status_code == 200
    assert ai_edit(client, node["id"], "Only change the color").status_code == 200
    rewrite, targeted = fake_text.calls
    assert BLOCKOUT in rewrite["system"] and ACTION in rewrite["system"]
    assert NO_MUSIC in rewrite["system"] and NO_MUSIC not in targeted["system"]
    assert SILENT not in rewrite["system"]
    assert "smallest edit" in targeted["system"]
    assert BLOCKOUT not in targeted["system"] and ACTION not in targeted["system"]
    assert text in targeted["messages"][0]["content"]
    preview = client.get(f"/api/nodes/{node['id']}/video-prompt")
    assert preview.status_code == 200
    assert preview.json().startswith("视频1是白模参考视频")
    assert preview.json().endswith("\n\n" + text)
    assert not fake_video.requests
    assert graph_of(client, project)["active_jobs"] == []
    wait_for_job(client, generate(client, node["id"]).json()["id"])
    [sent] = fake_video.requests
    assert sent.prompt.count("白模参考视频") == 1
    assert sent.prompt.endswith("\n\n" + text)
    assert len(fake_text.calls) == 2


def test_owner_plan_keeps_shared_writer_rules_after_downgrade(
    paid, billing_settings, stripe, fake_text
):
    subscribe(paid, billing_settings, stripe, "creator")
    project = new_project(paid)
    subscribe(paid, billing_settings, stripe, "creator", "canceled")
    add_free(paid)
    graph = run_step(paid, project, "videos", "A handoff", 1, generate=False).json()
    [video] = step_nodes(graph, "videos")
    assert video["params"]["model"] == ""  # Free resolves this to Wan
    assert ai_edit(paid, video["id"], "").status_code == 200
    assert len(fake_text.calls) == 2
    assert all(ACTION in c["system"] for c in fake_text.calls)


def test_an_unavailable_video_model_does_not_prevent_editing(client, fake_text):
    node = new_node(client, new_project(client), "video")
    patch(client, node["id"], params={**node["params"], "model": "old-video-model"})
    assert ai_edit(client, node["id"], "").status_code == 200
    assert ACTION in fake_text.calls[-1]["system"]
    assert generate(client, node["id"]).status_code == 422


def test_a_blank_scene_cannot_shift_the_next_prompt_to_another_clip(client):
    class MissingScene(FakeTextModel):
        async def complete(self, *args, **kwargs):
            answer = json.loads(await super().complete(*args, **kwargs))
            answer["items"][0]["content"] = " "
            return json.dumps(answer)

    project = new_project(client)
    nodes = step_nodes(set_count(client, project, "videos", 2).json(), "videos")
    patch(client, nodes[1]["id"], params={**nodes[1]["params"], "model": "wan-3.0"})
    writer = client.app.state.text_model = MissingScene()
    result = run_step(client, project, "videos", "Two scenes", 2, generate=False, mode="empty")
    assert result.status_code == 502
    assert len(writer.calls) == 2  # the same retry as other malformed answers
    assert all(not n["prompt"] for n in step_nodes(graph_of(client, project), "videos"))


def test_reference_roles_keep_only_the_used_image_and_the_original_dialogue(client):
    class Scene(FakeTextModel):
        async def complete(self, *args, **kwargs):
            await super().complete(*args, **kwargs)
            item = {
                "id": "揭盖",
                "content": "厨师的外貌参考图片1。第4秒，厨师掀起盖子说“Ready.”",
                "seconds": 8,
                "uses": ["visuals_1"],
            }
            return json.dumps({"items": [item]})

    project = new_project(client)
    run_step(client, project, "visuals", "two cooks", 2)
    wait_for_outputs(client, project, "visuals")
    writer = client.app.state.text_model = Scene()
    request = "只用 visuals_1，不用 visuals_2。第4秒说“Ready.”，全长8秒。"
    graph = run_step(client, project, "videos", request, 1, generate=False).json()
    [call] = writer.calls
    assert "only the exact image and video IDs" in call["system"]
    assert "including those from <kept>" in call["system"]
    assert len(call["images"]) == 2
    [clip] = step_nodes(graph, "videos")
    assert clip["name"] == "揭盖"
    assert clip["prompt"] == "厨师的外貌参考visuals_1。第4秒，厨师掀起盖子说“Ready.”"
    assert clip["params"]["duration_s"] == 8
    inputs = [e["source_node_id"] for e in graph["edges"] if e["target_node_id"] == clip["id"]]
    assert inputs == [step_nodes(graph, "visuals")[0]["id"]]


def test_video_writer_uses_only_explicit_text_and_does_not_pass_the_link_on(client):
    class Writer(FakeTextModel):
        async def complete(self, *args, **kwargs):
            await super().complete(*args, **kwargs)
            item = {
                "id": "上菜",
                "content": "端上茶碗蒸，@{动作}轻柔。",
                "seconds": 6,
                "uses": ["茶碗蒸", "动作"],
            }
            return json.dumps({"items": [item]})

    project = new_project(client)
    for name, text in [("茶碗蒸", "另一场的剧情"), ("动作", "轻轻放下碗")]:
        node = new_node(client, project, "text", name=name)
        client.post(f"/api/nodes/{node['id']}/takes", json={"text": text})
    writer = client.app.state.text_model = Writer()
    graph = run_step(
        client, project, "videos", "端上茶碗蒸，参考@{动作}，重复@{动作}", 1, generate=False
    ).json()
    [call] = writer.calls
    sent = call["messages"][0]["content"]
    assert "另一场的剧情" not in sent
    assert sent.count("轻轻放下碗") == 1
    [clip] = step_nodes(graph, "videos")
    assert clip["prompt"] == "端上茶碗蒸，动作轻柔。"
    assert not any(edge["target_node_id"] == clip["id"] for edge in graph["edges"])


def test_video_preview_and_render_keep_five_mentions_but_one_background_copy(
    client, fake_video, fake_text
):
    project = new_project(client)
    dish = new_node(client, project, "text", name="茶碗蒸")
    description = "白瓷碗里的蒸蛋。\n结尾客人点烟，烟灰落进碗里。"
    client.post(f"/api/nodes/{dish['id']}/takes", json={"text": description})
    guest = new_node(client, project, "image", name="客人")
    wait_for_job(client, generate(client, guest["id"]).json()["id"])
    script = "客人端起@{茶碗蒸}，闻@{茶碗蒸}，看@{茶碗蒸}，尝@{茶碗蒸}，放下@{茶碗蒸}。"
    clip = new_node(client, project, "video", script)
    preview = client.get(f"/api/nodes/{clip['id']}/video-prompt").json()
    scene, context = preview.split("【参考资料】")
    assert scene.strip() == "【本镜指令】\n" + script.replace("客人", "图片1").replace(
        "@{茶碗蒸}", "茶碗蒸"
    )
    assert "动作和台词" in context
    assert "茶碗蒸" in context and context.count(description) == 1
    assert not fake_video.requests
    job = wait_for_job(client, generate(client, clip["id"]).json()["id"])
    assert [r["node_id"] for r in job["input"]["refs"]] == [guest["id"], dish["id"]]
    [sent] = fake_video.requests
    assert build_body(sent)["prompt"] == preview
    assert not fake_text.calls


def test_saved_cooking_directions_stay_with_their_collection(client, fake_text):
    old = cooking_project(client)
    saved = graph_of(client, old)["project"]["workflow"]
    project = new_project(client, collection=new_collection(client, "Single shots"))
    custom = pipeline_template(client, "text", "video")
    assert graph_of(client, old)["project"]["workflow"] == saved
    run_step(client, old, "script", "Slice one tomato", 1)
    run_step(client, project, "script", "Unfold a paper plane", 1)
    run_step(client, custom, "prompts", "A dance", 1)
    run_step(client, custom, "scenes", "One take", 1, generate=False)
    old_plan, old_script, plan, script, text_plan, text, video = fake_text.calls
    cooking = "what the cook does"
    assert all(cooking in call["system"] for call in (old_plan, old_script))
    assert all(cooking not in call["system"] for call in (plan, script, text_plan, text, video))
    assert all(NO_MUSIC not in call["system"] for call in fake_text.calls[:-1])
    assert NO_MUSIC in video["system"]
    assert ACTION in video["system"]


def test_veo_fits_a_carried_image_but_not_a_text_reference(client):
    class Scenes(FakeTextModel):
        async def complete(self, system, messages, spec=None, images=None, model=""):
            if spec.name == "edit":
                return json.dumps(
                    {"content": "Show visuals_1.", "seconds": 5, "uses": ["visuals_1"]}
                )
            return json.dumps(
                {
                    "items": [
                        {
                            "id": "one",
                            "content": "The cook in visuals_1.",
                            "seconds": 4,
                            "uses": ["visuals_1"],
                        },
                        {
                            "id": "two",
                            "content": "Follow script_1.",
                            "seconds": 4,
                            "uses": ["script_1"],
                        },
                    ]
                }
            )

    project = new_project(client)
    run_step(client, project, "visuals", "a cook", 1)
    wait_for_outputs(client, project, "visuals")
    run_step(client, project, "script", "the cook smiles", 1)
    nodes = step_nodes(set_count(client, project, "videos", 2).json(), "videos")
    for n in nodes:
        patch(client, n["id"], params={**n["params"], "model": "veo-3.1", "resolution": "720p"})
    client.app.state.text_model = Scenes()
    graph = run_step(
        client, project, "videos", "Use script_1", 2, generate=False, mode="empty"
    ).json()
    assert [n["params"]["duration_s"] for n in step_nodes(graph, "videos")] == [8, 4]
    assert not any(e["target_node_id"] == nodes[1]["id"] for e in graph["edges"])
    assert ai_edit(client, nodes[1]["id"], "").json()["seconds"] == 8
