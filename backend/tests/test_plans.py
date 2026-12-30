"""What each plan allows and takes off prices, with billing on."""

from __future__ import annotations

import httpx
import pytest

from canvas_api import setup_stripe
from canvas_api.billing import plans
from canvas_api.billing.stripe import Stripe
from canvas_api.contract import ModelInfo

from .conftest import BOB, auth, wait_for_job
from .helpers import run_step, step_nodes
from .test_api import new_collection, new_node, new_project, patch_collection
from .test_billing import (
    balance,
    generate,
    give,
    image_node,
    node_with,
    send,
    user_id,
    video_node,
)


def refused(response) -> str:
    """The message of a 403 ``plan_limit``."""
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "plan_limit"
    return response.json()["error"]["message"]


def subscribe(client, settings, stripe, plan: str, status: str = "active") -> None:
    stripe.subscribe(user_id(settings), plan, status)
    send(client, f"evt_{plan}_{status}", "customer.subscription.updated", {"id": "sub_1"})


def add_free(client) -> None:
    """The free plan's credits, without its daily cap on new people."""
    store = client.app.state.store
    store.new_free_per_day = 50
    assert client.get("/api/billing").status_code == 200


def test_the_free_plan_has_one_model_of_each_kind_at_480p(paid, fake_video):
    add_free(paid)
    project = new_project(paid)
    for node in (
        image_node(paid, project, "seedream-4.5"),
        image_node(paid, project, "seedream-5.0-lite"),
        image_node(paid, project, "seedream-5.5"),
        video_node(paid, project, "480p", "seedance-2.0"),
        video_node(paid, project, "720p"),
    ):
        assert "your plan doesn't include" in refused(generate(paid, node))
    run = {"prompt": "soups", "count": 1, "text_model": "gpt-6.1-terra"}
    refused(paid.post(f"/api/projects/{project}/workflow/steps/script/run", json=run))
    too_big = generate(paid, video_node(paid, project, "720p"))
    assert too_big.json()["error"]["context"] == {"resolution": "720p"}
    assert (fake_video.requests, balance(paid)) == ([], 300)
    # A node that names no model runs the plan's own (Seedance 2.0 elsewhere).
    node = video_node(paid, project, "480p", "")
    assert generate(paid, node).status_code == 202
    assert balance(paid) == 276  # 4 s of Wan at 6
    assert run_step(paid, project, "script", "soups", 1).status_code == 200
    rules = paid.get("/api/billing").json()["rules"]
    assert (rules["id"], rules["resolutions"], rules["discount_pct"]) == ("free", ["480p"], 0)
    assert rules["models"] == ["flux-2-klein", "gpt-6-luna", "wan-3.0"]


def test_model_catalog_keeps_the_original_contract(client):
    legacy = [ModelInfo.model_validate(m) for m in client.get("/api/models").json()]
    current = client.get("/api/models/v2").json()
    assert {m.id for m in legacy} == {m["id"] for m in current if not m["requires_quote"]}
    assert {m["id"] for m in current if m["requires_quote"]} == {
        "seedream-5.0-lite",
        "seedream-5.5",
    }
    assert "seedream-4.5" in {m.id for m in legacy}


def test_seedream_pricing_and_selected_frame_source(paid, billing_settings, fake_video):
    give(billing_settings, 100, "topup")
    project = new_project(paid)
    models = {m["id"]: m for m in paid.get("/api/models/v2").json()}
    assert models["seedream-5.0-lite"]["credits"] == 5
    full = models["seedream-5.5"]
    assert full["credits_per_input_image"] == 1
    assert full["resolution_by_quality"]["medium"] == "1.5K"
    frame = new_node(paid, project, name="Frame")
    path = f"/api/nodes/{frame['id']}"
    params = {**frame["params"], "model": "seedream-5.0-lite"}
    assert paid.patch(path, json={"params": params}).status_code == 200
    legacy = generate(paid, frame)
    assert legacy.status_code == 409
    assert legacy.json()["error"]["context"]["reason"] == "refresh_catalog"
    assert balance(paid) == 100
    quote = {"model": "seedream-5.0-lite", "credits": 5}
    job = paid.post(f"{path}/generate", json={"quote": quote}).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    assert balance(paid) == 95

    # One linked image, even though it is named twice.
    edit = node_with(paid, project, "image", "Frame next to Frame", {"model": "seedream-5.5"})
    url = f"/api/nodes/{edit['id']}/generate"
    quote = {"model": "seedream-5.5", "credits": 5}
    stale = paid.post(url, json={"quote": quote})
    assert stale.status_code == 409
    assert stale.json()["error"]["context"]["credits"] == "6"
    assert balance(paid) == 95
    quote["credits"] = 6
    job = paid.post(url, json={"quote": quote}).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    assert balance(paid) == 89

    # Changing the dropdown after a take must not change its provenance.
    params["model"] = "seedream-4.5"
    assert paid.patch(path, json={"params": params}).status_code == 200
    clip = node_with(paid, project, "video", "Animate Frame", {"model": "seedance-2.0"})
    job = generate(paid, clip).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    [source] = fake_video.requests[-1].files

    assert source.source_model == "seedream-5.0-lite"


def test_step_rejects_stale_or_missing_quotes_before_charging_anyone(
    paid, billing_settings, fake_image
):
    give(billing_settings, 100)
    project = new_project(paid)
    graph = run_step(paid, project, "visuals", "a fox", 2, generate=False).json()
    nodes = step_nodes(graph, "visuals")
    quotes = {}
    for node in nodes:
        params = {**node["params"], "model": "seedream-5.5", "quality": "high"}
        assert (
            paid.patch(f"/api/nodes/{node['id']}", json={"params": params}).status_code == 200
        )
        quotes[node["id"]] = {"model": params["model"], "credits": 10}
    url = f"/api/projects/{project}/workflow/steps/visuals/generate"
    before = balance(paid)
    assert paid.post(url).status_code == 409
    last = quotes[nodes[-1]["id"]]
    last["credits"] = 5
    stale = paid.post(url, json={"quotes": quotes})
    assert stale.status_code == 409
    assert stale.json()["error"]["context"]["reason"] == "quote_changed"
    assert balance(paid) == before
    assert fake_image.requests == []
    last["credits"] = 10
    assert paid.post(url, json={"quotes": quotes}).status_code == 200
    assert balance(paid) == before - 20


def test_each_paid_plan_discounts_and_limits_its_own_way(
    paid, billing_settings, stripe, fake_video
):
    give(billing_settings, 1000, "plan")
    project = new_project(paid)
    subscribe(paid, billing_settings, stripe, "starter")
    refused(generate(paid, video_node(paid, project, "480p", "seedance-2.5")))
    assert generate(paid, video_node(paid, project, "720p")).status_code == 202
    assert balance(paid) == 1000 - 48  # 4 s at 12, no discount
    subscribe(paid, billing_settings, stripe, "creator")
    assert generate(paid, video_node(paid, project, "480p", "seedance-2.5")).status_code == 202
    assert balance(paid) == 952 - 64  # 4 s at 18, less 12%, rounded up
    subscribe(paid, billing_settings, stripe, "studio")
    assert generate(paid, video_node(paid, project, "480p", "seedance-2.5")).status_code == 202
    assert balance(paid) == 888 - 60  # less 18%


def test_bought_credits_keep_starters_models_without_a_subscription(
    paid, billing_settings, stripe
):
    add_free(paid)
    project = new_project(paid)
    seedream = image_node(paid, project, "seedream-4.5")
    refused(generate(paid, seedream))
    give(billing_settings, 100, "topup")
    assert generate(paid, seedream).status_code == 202
    status = paid.get("/api/billing").json()
    assert (status["rules"]["id"], status["free_text_limit"]) == ("starter", 0)
    refused(generate(paid, video_node(paid, project, "480p", "seedance-2.5")))
    # A payment that failed counts as no subscription.
    subscribe(paid, billing_settings, stripe, "creator", "past_due")
    assert paid.get("/api/billing").json()["rules"]["id"] == "starter"
    paid.app.state.store.remove_credits(
        reason="refunded", user_id=user_id(billing_settings), source="topup"
    )
    assert paid.get("/api/billing").json()["rules"]["id"] == "free"


def test_subscribers_and_admins_get_no_free_credits(paid, billing_settings, stripe):
    subscribe(paid, billing_settings, stripe, "starter")
    add_free(paid)
    assert balance(paid) == 0
    # Cancelled: the month's free credits start.
    subscribe(paid, billing_settings, stripe, "starter", "canceled")
    assert balance(paid) == 300


def test_downgrade_only_changes_what_new_nodes_inherit(paid, billing_settings, stripe):
    subscribe(paid, billing_settings, stripe, "creator")
    collection = new_collection(paid)
    project = new_project(paid, collection=collection)
    defaults = paid.get(f"/api/collections/{collection}").json()["node_defaults"]
    defaults["video"]["resolution"] = "1080p"
    saved = patch_collection(
        paid, collection, node_defaults=defaults, default_video_ratio="21:9"
    )
    assert saved.status_code == 200, saved.text
    existing = new_node(paid, project, "image")

    subscribe(paid, billing_settings, stripe, "creator", "canceled")
    add_free(paid)
    image = new_node(paid, project, "image")
    video = new_node(paid, project, "video")
    assert image["params"]["model"] == video["params"]["model"] == ""
    assert video["params"]["resolution"] == "480p"
    assert video["params"]["ratio"] == "9:16"
    assert generate(paid, image).status_code == 202
    assert generate(paid, video).status_code == 202
    refused(generate(paid, existing))
    refused(generate(paid, image_node(paid, project, "gpt-image-2.6-sunburst")))
    assert paid.get(f"/api/collections/{collection}").json()["node_defaults"] == defaults


def test_collections_and_projects_are_limited_by_the_owners_plan(
    paid, billing_settings, stripe
):
    add_free(paid)
    first = new_collection(paid)
    new_project(paid, collection=first)
    assert "1 collection" in refused(paid.post("/api/collections", json={"name": "Two"}))
    again = paid.post(f"/api/collections/{first}/projects", json={"name": "Two"})
    assert "1 project" in refused(again)
    subscribe(paid, billing_settings, stripe, "creator")
    second = new_collection(paid, "Two")
    new_project(paid, collection=second)
    # Downgraded and over the limit: nothing is removed, nothing new is made.
    subscribe(paid, billing_settings, stripe, "creator", "canceled")
    assert len(paid.get("/api/collections").json()) == 2
    for collection in (first, second):
        refused(paid.post(f"/api/collections/{collection}/projects", json={"name": "No"}))


def test_a_shared_collection_goes_by_its_owners_plan(paid, billing_settings, stripe):
    give(billing_settings, 1000, "plan")
    subscribe(paid, billing_settings, stripe, "studio")
    collection = new_collection(paid)
    project = new_project(paid, collection=collection)
    invite = paid.post(f"/api/collections/{collection}/invites", json={"email": BOB}).json()
    bob = {**auth(BOB), "X-Edit-Session": "bobs"}
    accepted = paid.post(f"/api/invitations/{invite['id']}/accept", headers=bob)
    assert accepted.status_code == 200, accepted.text
    node = node_with(
        paid,
        project,
        "video",
        "a mug",
        {"model": "seedance-2.5", "resolution": "480p", "duration_s": 4},
    )
    paid.delete(f"/api/projects/{project}/lock")
    # Bob has no plan of his own, but this is paid for on Alice's.
    sent = paid.post(f"/api/nodes/{node['id']}/generate", headers=bob)
    assert sent.status_code == 202, sent.text
    rules = paid.get(f"/api/collections/{collection}/plan", headers=bob).json()
    assert (rules["id"], rules["discount_pct"], rules["models"]) == ("studio", 18, None)
    assert balance(paid) == 1000 - 60


def test_with_billing_off_nothing_is_limited(client):
    collection = new_collection(client)
    new_collection(client, "Two")
    for name in ("a", "b"):
        new_project(client, name, collection=collection)
    rules = client.get(f"/api/collections/{collection}/plan").json()
    assert rules == {"id": "", "discount_pct": 0, "models": None, "resolutions": None}


def test_the_price_list_starts_with_the_free_plan(paid):
    listed = paid.get("/api/prices").json()["plans"]
    assert [p["id"] for p in listed] == ["free", "starter", "creator", "studio"]
    free, starter, creator, studio = listed
    assert (free["credits"], free["ads"], free["projects"]) == (300, 0, 1)
    assert free["model_names"]["video"] == ["Wan 3.0"]
    assert (studio["usd"], studio["model_names"], studio["projects"]) == (139, None, None)
    assert [p["ads"] for p in (starter, creator, studio)] == [14, 47, 139]


def test_an_old_studio_price_still_names_its_plan():
    assert plans.plan_of_price("studio_monthly") == "studio"
    assert plans.plan_of_price(plans.PLANS["studio"].lookup_key) == "studio"
    assert plans.plan_of_price("starter_monthly") == "starter"
    assert plans.plan_of_price("topup_900") == ""


def test_setup_adds_a_new_price_to_the_plans_product():
    posts = []

    def stripe(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts.append((request.url.path, request.content.decode()))
            return httpx.Response(200, json={"id": "prod_new"})
        keys = [v for k, v in request.url.params.multi_items() if k.startswith("lookup_keys")]
        missing = plans.PLANS["studio"].lookup_key in keys
        data = [] if missing else [{"id": "price_1", "product": "prod_studio"}]
        return httpx.Response(200, json={"data": data})

    setup_stripe.setup(Stripe("sk_test_x", transport=httpx.MockTransport(stripe)))
    [(path, sent)] = posts
    assert path == "/v1/prices"
    assert "product=prod_studio" in sent and "unit_amount=13900" in sent


def test_free_default_settings_are_checked_against_its_own_video_model(paid):
    add_free(paid)
    collection = new_collection(paid)
    settings = paid.get(f"/api/collections/{collection}").json()
    assert settings["white_model_reference"] is True
    # Blank lets the owner's plan choose its own image and video models.
    assert settings["node_defaults"]["image"]["model"] == ""
    assert settings["node_defaults"]["video"]["model"] == ""
    # Seedance 2.0 makes 21:9; Wan 3.0, what Free runs, doesn't.
    refused_ratio = paid.patch(
        f"/api/collections/{collection}",
        json={"version": settings["version"], "default_video_ratio": "21:9"},
    )
    assert refused_ratio.status_code == 422, refused_ratio.text


@pytest.mark.parametrize("field", ["cancel_at_period_end", "cancel_at"])
def test_a_subscription_set_to_end_says_so(paid, billing_settings, stripe, field):
    stripe.subscribe(user_id(billing_settings), "starter")
    end = stripe.subscription["items"]["data"][0]["current_period_end"]
    stripe.subscription[field] = True if field == "cancel_at_period_end" else end
    send(paid, "evt_1", "customer.subscription.updated", {"id": "sub_1"})
    assert paid.get("/api/billing").json()["cancel_at_period_end"] is True
