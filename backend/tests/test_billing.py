"""Credits, plans and their limits, free daily use and Stripe, with a fake Stripe."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta

import httpx
import pytest

from canvas_api import grant_credits
from canvas_api.app import create_app
from canvas_api.billing import identity
from canvas_api.billing.stripe import form, verify_event
from canvas_api.contract import MediaKind, Operation
from canvas_api.errors import ApiError
from canvas_api.providers.fal import FalGenerator
from canvas_api.store import now
from canvas_api.store.billing import Item

from .conftest import (
    ALICE,
    BOB,
    PNG,
    SECRET,
    auth,
    make_settings,
    open_store,
    opened_store,
    signed_in,
    wait_for_job,
)
from .helpers import run_step
from .test_api import new_project


def user_id(settings) -> str:
    with opened_store(settings) as store:
        return store.user_by_email(ALICE)


def give(settings, amount: int, source: str = "admin") -> None:
    with opened_store(settings) as store:
        store.grant_credits(
            store.user_by_email(ALICE), source, amount, now() + timedelta(days=30)
        )


def balance(client) -> int:
    return client.get("/api/billing").json()["balance"]


def send(client, event_id: str, kind: str, obj: dict, secret: str = SECRET):
    payload = json.dumps({"id": event_id, "type": kind, "data": {"object": obj}}).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256)
    return client.post(
        "/api/stripe/webhook",
        content=payload,
        headers={"Stripe-Signature": f"t={stamp},v1={signature.hexdigest()}"},
    )


def node_with(client, project, kind: str, prompt: str, params: dict) -> dict:
    response = client.post(
        f"/api/projects/{project}/nodes",
        json={
            "kind": kind,
            "position": {"x": 0, "y": 0},
            "prompt": prompt,
            "params": {"kind": kind, **params},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def image_node(client, project, model: str = "flux-2-flash") -> dict:
    return node_with(client, project, "image", "a mug", {"model": model})


def video_node(client, project, resolution="480p", model="wan-3.0") -> dict:
    params = {"model": model, "resolution": resolution, "ratio": "16:9", "duration_s": 4}
    return node_with(client, project, "video", "a mug spins", params)


def generate(client, node):
    return client.post(f"/api/nodes/{node['id']}/generate")


# --- charging -------------------------------------------------------------------------


def test_without_credits_nothing_runs(paid, billing_settings, fake_image):
    node = image_node(paid, new_project(paid))
    refused = generate(paid, node)
    assert refused.status_code == 402
    assert refused.json()["error"]["code"] == "insufficient_credits"
    assert fake_image.requests == []


def test_a_generation_costs_credits_and_a_failed_one_neither_costs_nor_counts(
    paid, billing_settings, fake_image
):
    give(billing_settings, 100)
    project = new_project(paid)
    job = generate(paid, image_node(paid, project)).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    assert balance(paid) == 98
    fake_image.fail_with = "no"
    job = generate(paid, image_node(paid, project)).json()
    assert wait_for_job(paid, job["id"])["status"] == "failed"
    assert balance(paid) == 98
    assert paid.get("/api/me").json()["used_today"]["image"] == 1
    reasons = [line["reason"] for line in paid.get("/api/billing/ledger").json()]
    assert reasons == ["refund", "charge", "charge", "admin"]


def test_a_text_run_is_charged_and_refunded_when_it_fails(paid, billing_settings, fake_text):
    give(billing_settings, 10)
    project = new_project(paid)
    assert run_step(paid, project, "dishes", "soups", 1).status_code == 200
    assert balance(paid) == 9

    async def broken(*args, **kwargs):
        return "not json"

    fake_text.complete = broken
    assert run_step(paid, project, "dishes", "soups", 1).status_code == 502
    assert balance(paid) == 9


def test_free_credits_are_spent_first(paid, billing_settings):
    give(billing_settings, 100, "free")
    give(billing_settings, 100, "topup")
    project = new_project(paid)
    assert generate(paid, video_node(paid, project)).status_code == 202  # 4 s x 6
    status = paid.get("/api/billing").json()
    assert (status["balance"], status["free_balance"]) == (176, 76)


def test_a_subscriber_gets_free_use_of_the_cheapest_models(
    paid, billing_settings, stripe, fake_image
):
    stripe.subscribe(user_id(billing_settings), "creator")
    assert send(paid, "evt_1", "customer.subscription.created", {"id": "sub_1"}).is_success
    give(billing_settings, 100)
    project = new_project(paid)
    wait_for_job(paid, generate(paid, image_node(paid, project)).json()["id"])
    other = image_node(paid, project, "gpt-image-2.6-flare")
    wait_for_job(paid, generate(paid, other).json()["id"])
    status = paid.get("/api/billing").json()
    assert status["balance"] == 95  # only the other model cost credits: 5, less 12%
    assert (status["free_images_used"], status["free_images_limit"]) == (1, 15)
    # A failed free generation gives the free use back.
    fake_image.fail_with = "no"
    wait_for_job(paid, generate(paid, image_node(paid, project)).json()["id"])
    assert paid.get("/api/billing").json()["free_images_used"] == 1


# --- Stripe ----------------------------------------------------------------------------


def test_the_server_picks_the_top_up_price(paid, billing_settings, stripe):
    assert paid.post("/api/billing/checkout", json={"item": "topup"}).is_success
    session = stripe.posts[-1][1]
    assert session["line_items[0][price]"] == "price_topup_900"
    assert session["mode"] == "payment"
    stripe.subscribe(user_id(billing_settings), "starter")
    send(paid, "evt_1", "customer.subscription.updated", {"id": "sub_1"})
    paid.post("/api/billing/checkout", json={"item": "topup"})
    assert stripe.posts[-1][1]["line_items[0][price]"] == "price_topup_900_subscriber"
    # A past-due subscription pays the full price, and can't subscribe twice.
    stripe.subscribe(user_id(billing_settings), "starter", "past_due")
    send(paid, "evt_2", "customer.subscription.updated", {"id": "sub_1"})
    paid.post("/api/billing/checkout", json={"item": "topup"})
    assert stripe.posts[-1][1]["line_items[0][price]"] == "price_topup_900"
    assert paid.post("/api/billing/checkout", json={"item": "studio"}).status_code == 409


def test_an_unsigned_or_wrongly_signed_webhook_is_refused(paid):
    assert paid.post("/api/stripe/webhook", json={}).status_code == 422
    assert send(paid, "evt_1", "invoice.paid", {}, secret="wrong").status_code == 422


def test_a_paid_top_up_is_granted_once_and_removed_when_refunded(paid, billing_settings):
    session = {
        "id": "cs_1",
        "mode": "payment",
        "payment_status": "paid",
        "payment_intent": "pi_1",
        "client_reference_id": user_id(billing_settings),
        "customer": "cus_1",
    }
    for event in ("evt_1", "evt_1", "evt_2"):  # a repeat, and a second event
        assert send(paid, event, "checkout.session.completed", session).is_success
    assert balance(paid) == 900
    refund = {"payment_intent": "pi_1", "amount": 1500, "amount_refunded": 1500}
    send(paid, "evt_3", "charge.refunded", refund)
    assert balance(paid) == 0


def test_invoices_grant_the_months_credits_and_an_upgrade_the_difference(
    paid, billing_settings, stripe
):
    user = user_id(billing_settings)
    stripe.subscribe(user, "starter")
    send(paid, "evt_1", "invoice.paid", {"id": "in_1", "subscription": "sub_1"})
    send(paid, "evt_2", "invoice.paid", {"id": "in_1", "subscription": "sub_1"})
    assert balance(paid) == 1500
    end = stripe.subscription["items"]["data"][0]["current_period_end"]
    stripe.subscribe(user, "creator")
    stripe.subscription["items"]["data"][0]["current_period_end"] = end
    parent = {"subscription_details": {"subscription": "sub_1"}}
    send(paid, "evt_3", "invoice.paid", {"id": "in_2", "parent": parent})
    assert balance(paid) == 4000
    stripe.subscribe(user, "creator", "canceled")
    send(paid, "evt_4", "customer.subscription.deleted", {"id": "sub_1"})
    status = paid.get("/api/billing").json()
    assert (status["balance"], status["status"]) == (0, "canceled")
    assert status["free_text_limit"] == 0


def test_a_failed_payment_grants_nothing(paid, billing_settings, stripe):
    stripe.subscribe(user_id(billing_settings), "starter", "past_due")
    send(paid, "evt_1", "invoice.payment_failed", {"id": "in_1", "subscription": "sub_1"})
    send(paid, "evt_2", "invoice.paid", {"id": "in_1", "subscription": "sub_1"})
    status = paid.get("/api/billing").json()
    assert (status["balance"], status["status"]) == (0, "past_due")


def test_the_portal_needs_a_purchase_first(paid, stripe):
    assert paid.post("/api/billing/portal").status_code == 404
    paid.post("/api/billing/checkout", json={"item": "starter"})
    assert paid.post("/api/billing/portal").json()["url"] == "https://portal.example/s"


def test_form_encoding_and_old_signatures():
    assert form({"a": {"b": [{"c": True}]}, "d": None}) == [("a[b][0][c]", "true")]
    stamp = str(int(time.time()) - 3600)
    signature = hmac.new(b"s", f"{stamp}.{{}}".encode(), hashlib.sha256).hexdigest()
    with pytest.raises(ValueError, match="too old"):
        verify_event(b"{}", f"t={stamp},v1={signature}", "s")


# --- the free plan and sign-up ----------------------------------------------------


def test_free_credits_once_per_person_up_to_the_daily_cap(data_dir, database_url):
    settings = make_settings(data_dir, database_url, billing=True, new_free_per_day=2)
    with signed_in(create_app(settings), "ann.lee@gmail.com") as client:
        assert balance(client) == balance(client) == 300
        assert client.get("/api/billing").json()["rules"]["id"] == "free"
        # The same mailbox written another way gets nothing more.
        again = {"Authorization": "Bearer dev:annlee+x@gmail.com"}
        assert client.get("/api/billing", headers=again).json()["balance"] == 0
        second = {"Authorization": "Bearer dev:bo@example.com"}
        assert client.get("/api/billing", headers=second).json()["balance"] == 300
        third = {"Authorization": "Bearer dev:cy@example.com"}
        capped = client.get("/api/billing", headers=third).json()
        assert (capped["balance"], capped["free_monthly"]) == (0, False)
        assert client.get("/api/billing").json()["free_monthly"] is True


def test_free_credits_come_again_the_next_month(data_dir, database_url):
    settings = make_settings(data_dir, database_url, billing=True, new_free_per_day=1)
    with signed_in(create_app(settings)) as client:
        assert balance(client) == 300
        store = client.app.state.store
        me = store.user_by_email(ALICE)
        # Until the 1st of next month.
        [grant] = store._all("SELECT expires_at FROM credit_grants WHERE user_id = ?", me)
        assert grant["expires_at"][8:10] == "01"
        assert now() < datetime.fromisoformat(grant["expires_at"]) <= now() + timedelta(31)
        # As if last month's: recorded then, and expired since.
        with store._tx() as db:
            db.execute("UPDATE free_months SET month = '2000-01'")
            db.execute("UPDATE credit_grants SET ref = 'old', expires_at = '2000-02-01'")
        store.new_free_per_day = 0  # known people don't count against the cap
        assert balance(client) == 300
        assert store.balance(me) == (300, 300)


@pytest.mark.parametrize(
    ("email", "phone", "expected"),
    [
        ("A.B+news@GoogleMail.com", "", "email:ab@gmail.com"),
        ("a.b+x@example.com", "", "email:a.b@example.com"),
        ("x@mailinator.com", "", None),
        ("", "+15551234567", "phone:+15551234567"),
        ("", "", None),
    ],
)
def test_identity(email, phone, expected):
    assert identity.identities(email, phone) == ([expected] if expected else [])


def test_live_keys_stay_off_laptops(data_dir, database_url, monkeypatch):
    live = make_settings(data_dir, database_url, stripe_secret_key="rk_live_x")
    with pytest.raises(RuntimeError, match="test key locally"):
        live.check()
    monkeypatch.setenv("K_SERVICE", "api")
    with pytest.raises(RuntimeError):
        make_settings(data_dir, database_url, stripe_secret_key="sk_test_x").check()


def test_a_batch_it_cannot_all_pay_for_takes_nothing(paid, billing_settings):
    give(billing_settings, 7)
    store = open_store(billing_settings)
    try:
        user = store.user_by_email(ALICE)
        item = Item(kind=MediaKind.image, model="seedream-4.5", credits=5)
        with pytest.raises(ApiError):
            store.take(user, user, [item, item])
        assert store.balance(user)[0] == 7
    finally:
        store.close()
    assert [line["reason"] for line in paid.get("/api/billing/ledger").json()] == ["admin"]


def test_an_admin_has_the_creator_plan_free_and_can_refill(
    billing_settings, fake_image, fake_video, fake_text
):
    settings = replace(billing_settings, allowed_emails=frozenset([ALICE]))
    app = create_app(settings, {Operation.image_generate: fake_image}, fake_text)
    with signed_in(app) as client:
        first = client.get("/api/billing").json()
        assert (first["admin_refill"], first["free_images_limit"]) == (4000, 15)
        # This month's credits, given once however often it's asked.
        assert first["balance"] == balance(client) == 4000
        assert client.post("/api/billing/refill").json()["balance"] == 8000

        other = auth(BOB)
        assert client.get("/api/billing", headers=other).json()["admin_refill"] == 0
        assert client.post("/api/billing/refill", headers=other).status_code == 403
        assert client.get("/api/billing", headers=other).json()["balance"] == 0


def refund_unfinished(settings) -> int:
    """What the next start of the server would give back."""
    with opened_store(settings) as store:
        return store.refund_unfinished()


def test_what_was_delivered_is_not_given_back_at_the_next_start(
    paid, billing_settings, fake_text
):
    give(billing_settings, 100)
    project = new_project(paid)
    assert run_step(paid, project, "dishes", "soups", 1).status_code == 200
    job = generate(paid, image_node(paid, project)).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    assert refund_unfinished(billing_settings) == 0
    assert balance(paid) == 97


def test_a_charge_cut_off_by_a_restart_is_given_back_at_the_next_start(paid, billing_settings):
    give(billing_settings, 100)
    store = open_store(billing_settings)
    me = store.user_by_email(ALICE)
    store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)])  # never settled
    store.close()
    assert balance(paid) == 96
    assert refund_unfinished(billing_settings) == 1
    assert refund_unfinished(billing_settings) == 0  # once
    assert balance(paid) == 100


def test_a_result_that_cant_be_saved_is_refunded(paid, billing_settings, monkeypatch):
    give(billing_settings, 100)
    project = new_project(paid)
    node = image_node(paid, project)

    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(paid.app.state.store.files, "write", full)
    job = generate(paid, node).json()
    assert wait_for_job(paid, job["id"])["status"] == "failed"
    assert balance(paid) == 100


def test_failing_to_record_our_cost_fails_nothing(paid, billing_settings, monkeypatch):
    give(billing_settings, 100)
    project = new_project(paid)

    def broken(*args, **kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(paid.app.state.store, "record_cost", broken)
    assert run_step(paid, project, "dishes", "soups", 1).status_code == 200
    job = generate(paid, image_node(paid, project)).json()
    assert wait_for_job(paid, job["id"])["status"] == "succeeded"
    assert balance(paid) == 97


def test_a_batch_that_stops_halfway_gives_back_what_didnt_start(
    paid, billing_settings, monkeypatch
):
    give(billing_settings, 100)
    project = new_project(paid)
    assert run_step(paid, project, "characters", "a fox", 3, generate=False).status_code == 200
    before = balance(paid)
    store = paid.app.state.store
    make, made = store.create_job, []

    def second_fails(*args):
        made.append(args)
        if len(made) == 2:
            raise RuntimeError("database went away")
        return make(*args)

    monkeypatch.setattr(store, "create_job", second_fails)
    with pytest.raises(RuntimeError):
        paid.post(f"/api/projects/{project}/workflow/steps/characters/generate")
    first = made[0][0].id  # the node whose job was made
    if active := store.active_job(first):
        wait_for_job(paid, active.id)
    assert balance(paid) == before - 2  # only the one that ran


def test_a_refund_after_the_credits_expired_can_still_be_spent(paid, billing_settings):
    store = open_store(billing_settings)
    me = store.user_by_email(ALICE)
    store.grant_credits(me, "admin", 10, now() + timedelta(days=1))
    [charge] = store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)])
    with store._tx() as db:
        db.execute(
            "UPDATE credit_grants SET expires_at = ? WHERE user_id = ?",
            ((now() - timedelta(minutes=1)).isoformat(), me),
        )
    assert store.refund_charge(charge)
    assert store.balance(me)[0] == 4
    store.close()


def test_a_node_is_edited_by_one_request_at_a_time(paid, billing_settings, fake_text):
    give(billing_settings, 100)
    project = new_project(paid)
    node = image_node(paid, project)
    asked, answer = threading.Event(), threading.Event()

    async def slow(*args, **kwargs):
        asked.set()
        while not answer.is_set():
            await asyncio.sleep(0.01)
        return json.dumps({"content": "a red mug"})

    fake_text.complete = slow

    def edit():
        return paid.post(f"/api/nodes/{node['id']}/ai-edit", json={"instruction": "red"})

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(edit)
        assert asked.wait(5)
        second = edit()
        answer.set()
        assert first.result().is_success, first.result().text
    assert second.status_code == 409, second.text
    assert balance(paid) == 99  # one call paid for


def test_charges_at_the_same_moment_cannot_overspend(paid, billing_settings):
    give(billing_settings, 10)
    store = paid.app.state.store
    me = store.user_by_email(ALICE)

    def charge(_) -> bool:
        try:
            store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)])
        except ApiError as exc:
            assert exc.detail.code == "insufficient_credits"
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        taken = list(pool.map(charge, range(8)))
    assert sum(taken) == 2  # 4 credits each, out of 10
    assert balance(paid) == 2


def test_expired_credits_cannot_be_spent(paid, billing_settings):
    store = paid.app.state.store
    me = store.user_by_email(ALICE)
    store.grant_credits(me, "admin", 100, now() - timedelta(minutes=1))
    assert balance(paid) == 0
    with pytest.raises(ApiError):
        store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)])


def test_a_dispute_removes_the_credits_and_flags_the_account(paid, billing_settings):
    store = paid.app.state.store
    me = store.user_by_email(ALICE)
    store.save_customer(me, "cus_1")
    store.grant_credits(
        me, "topup", 900, now() + timedelta(days=30), ref="cs_1", payment_ref="pi_1"
    )
    sent = send(paid, "evt_1", "charge.dispute.created", {"payment_intent": "pi_1"})
    assert sent.status_code == 200, sent.text
    assert balance(paid) == 0
    with store._conn() as db:
        row = db.execute(
            "SELECT flagged FROM billing_customers WHERE user_id = ?", (me,)
        ).fetchone()
    assert row["flagged"]


def test_the_grant_command_adds_credits(paid, billing_settings, monkeypatch, capsys):
    monkeypatch.setattr(
        grant_credits.Settings, "from_env", classmethod(lambda cls: billing_settings)
    )
    monkeypatch.setattr("sys.argv", ["grant_credits", ALICE.upper(), "250"])
    grant_credits.main()
    assert "balance 250" in capsys.readouterr().out
    assert balance(paid) == 250
    monkeypatch.setattr("sys.argv", ["grant_credits", "nobody@example.com", "5"])
    with pytest.raises(SystemExit, match="no account"):
        grant_credits.main()


def test_a_fal_image_goes_from_submit_to_a_saved_file(billing_settings, fake_video, fake_text):
    url = "https://queue.fal.run/fal-ai/flux-2/requests/r1"

    def fal(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"response_url": url})
        if str(request.url) == f"{url}/status":
            return httpx.Response(200, json={"status": "COMPLETED"})
        if str(request.url) == url:
            return httpx.Response(200, json={"images": [{"url": "https://files.example/a"}]})
        return httpx.Response(200, content=PNG)

    generator = FalGenerator("key", poll_interval_s=0, transport=httpx.MockTransport(fal))
    app = create_app(billing_settings, {Operation.image_generate: generator}, fake_text)
    with signed_in(app) as client:
        client.get("/api/me")
        give(billing_settings, 100)
        project = new_project(client)
        node = image_node(client, project)
        job = generate(client, node).json()
        done = wait_for_job(client, job["id"])
        assert done["status"] == "succeeded", done["error"]
        [output] = client.get(f"/api/nodes/{node['id']}/outputs").json()
        assert client.get(output["asset"]["url"]).content == PNG
        assert balance(client) == 98


def test_an_image_waits_before_it_is_sent_and_can_be_canceled_meanwhile(
    billing_settings, fake_image, fake_text
):
    settings = replace(billing_settings, send_delay_s=2)  # room for a slow machine
    app = create_app(settings, {Operation.image_generate: fake_image}, fake_text)
    with signed_in(app) as client:
        client.get("/api/me")
        give(billing_settings, 100)
        project = new_project(client)
        canceled = generate(client, image_node(client, project)).json()
        kept = generate(client, image_node(client, project)).json()
        time.sleep(0.2)  # workers are free: only the delay holds them
        assert client.get(f"/api/jobs/{canceled['id']}").json()["status"] == "queued"
        assert fake_image.requests == []
        assert client.post(f"/api/jobs/{canceled['id']}/cancel").status_code == 200
        assert wait_for_job(client, kept["id"])["status"] == "succeeded"
        assert len(fake_image.requests) == 1
        assert balance(client) == 98


def test_a_second_checkout_cant_make_a_second_subscription(paid, stripe):
    stripe.open_checkouts = [
        {"id": "cs_plan", "mode": "subscription"},
        {"id": "cs_topup", "mode": "payment"},
    ]
    assert paid.post("/api/billing/checkout", json={"item": "starter"}).is_success
    expired = [path for path, _ in stripe.posts if path.endswith("/expire")]
    assert expired == ["/checkout/sessions/cs_plan/expire"]
    # Paid, though no webhook has told us yet.
    stripe.listed = [{"id": "sub_1", "status": "active"}]
    refused = paid.post("/api/billing/checkout", json={"item": "studio"})
    assert refused.status_code == 409


def test_a_payment_refunded_in_parts_loses_each_part_once(paid, billing_settings):
    store = paid.app.state.store
    me = store.user_by_email(ALICE)
    store.grant_credits(
        me, "topup", 900, now() + timedelta(days=30), ref="cs_1", payment_ref="pi_1"
    )
    for event, refunded in (("evt_1", 25), ("evt_2", 50), ("evt_3", 50)):
        charge = {"payment_intent": "pi_1", "amount": 100, "amount_refunded": refunded}
        assert send(paid, event, "charge.refunded", charge).status_code == 200
    assert balance(paid) == 450


def test_a_dispute_flags_even_an_account_that_spent_everything(paid, billing_settings):
    store = paid.app.state.store
    me = store.user_by_email(ALICE)
    store.save_customer(me, "cus_1")
    store.grant_credits(
        me, "topup", 4, now() + timedelta(days=30), ref="cs_1", payment_ref="pi_1"
    )
    store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)])
    send(paid, "evt_1", "charge.dispute.created", {"payment_intent": "pi_1"})
    with store._conn() as db:
        row = db.execute(
            "SELECT flagged FROM billing_customers WHERE user_id = ?", (me,)
        ).fetchone()
    assert row["flagged"]


def test_deleting_a_project_refunds_what_was_never_sent(
    billing_settings, fake_image, fake_text
):
    settings = replace(billing_settings, send_delay_s=60)
    app = create_app(settings, {Operation.image_generate: fake_image}, fake_text)
    with signed_in(app) as client:
        client.get("/api/me")
        give(billing_settings, 100)
        project = new_project(client)
        assert generate(client, image_node(client, project)).status_code == 202
        assert balance(client) == 98
        assert client.delete(f"/api/projects/{project}").status_code == 204
        assert balance(client) == 100


def test_neither_an_email_nor_a_phone_gets_a_second_allowance(paid):
    store = paid.app.state.store
    store.new_free_per_day = 50
    store.ensure_user("u_a", "a@x.test", "")
    store.grant_free_month("u_a")
    store.ensure_user("u_a", "a@x.test", "+15550000001")  # added later
    store.grant_free_month("u_a")
    store.ensure_user("u_b", "b@x.test", "+15550000001")
    store.grant_free_month("u_b")
    assert store.balance("u_a")[0] == 300 and store.balance("u_b")[0] == 0


def test_a_refused_batch_says_what_there_really_is(paid):
    store = paid.app.state.store
    me = store.user_by_email(ALICE)
    store.grant_credits(me, "admin", 10, now() + timedelta(days=1))
    with pytest.raises(ApiError, match="needs 12 and you have 10"):
        store.take(me, me, [Item(MediaKind.text, "gpt-6.1-terra", 4)] * 3)
