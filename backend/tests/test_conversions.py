"""No Google or Stripe requests. Exercise real auth dependencies and signed fake events."""

import json
import threading
from unittest.mock import Mock
from uuid import uuid4

import pytest

from .conftest import ALICE, BOB, auth, wait_for_job
from .test_api import new_collection, new_project
from .test_billing import balance, generate, give, send, user_id, video_node

URL = "/api/track/analytics"
GRANT = {
    "granted": True,
    "client_id": str(uuid4()),
    "first": {"source": "search"},
    "last": {"source": "newsletter", "campaign": "summer"},
}


@pytest.fixture
def conversions(paid):
    conversions = paid.app.state.store.conversions
    conversions.provider = Mock()
    conversions.provider.send.return_value = True
    return conversions


def collect(conversions):
    while conversions.deliver_one():
        pass
    return [call.args[0] for call in conversions.provider.send.call_args_list]


def test_private_default_and_withdrawal(paid, conversions, billing_settings):
    conversions.project(user_id(billing_settings))
    assert collect(conversions) == []
    assert paid.post(URL, json={**GRANT, "email": ALICE}).status_code == 422
    assert paid.post(URL, json={**GRANT, "last": {"source": ALICE}}).status_code == 422
    assert paid.post(URL, json=GRANT).is_success
    new_project(paid)
    assert paid.post(URL, json={"granted": False}).is_success
    assert collect(conversions) == []
    assert not conversions.store._one("SELECT 1 FROM analytics_profiles")
    assert not conversions.store._one("SELECT 1 FROM analytics_events")


def test_signup_and_milestones_once_per_account(paid, conversions, billing_settings):
    ids = [paid.post(URL, json={**GRANT, "signup": True}).json()["user_id"] for _ in range(2)]
    assert ids[0] and ids[0] == ids[1]
    user = user_id(billing_settings)
    assert paid.post(
        URL, json={**GRANT, "first": {"source": "other"}, "last": {"source": "direct"}}
    ).is_success
    new_project(paid)
    conversions.project(user)
    conversions.generated("text", user=user)
    conversions.generated("video", user=user)
    conversions.generated("video", user=user)
    bodies = collect(conversions)
    assert [b["events"][0]["name"] for b in bodies] == [
        "sign_up",
        "first_project_created",
        "first_generation",
        "first_video_completed",
    ]
    assert ALICE not in json.dumps(bodies) and user not in json.dumps(bodies)
    for body in bodies:
        assert body["user_id"] == ids[0]
        params = body["events"][0]["params"]
        assert (params["first_source"], params["last_source"]) == ("search", "newsletter")


def test_confirmed_sales_partial_refunds_retries_and_cancellation(
    paid, conversions, stripe, billing_settings
):
    assert paid.post(URL, json=GRANT).is_success
    user = user_id(billing_settings)
    stripe.subscribe(user, "starter")
    base = {"subscription": "sub_1", "currency": "usd", "amount_paid": 1900, "livemode": True}
    base["lines"] = {"data": [{"price": {"lookup_key": "starter_monthly"}}]}
    for i, reason in enumerate(
        ["subscription_create", "subscription_cycle", "subscription_update"]
    ):
        obj = {**base, "billing_reason": reason, "id": f"in_{i}", "payment_intent": f"pi_{i}"}
        for suffix in ["a", "a", "b"]:
            assert send(paid, f"evt_{i}{suffix}", "invoice.paid", obj).is_success
    for index, amt in enumerate([500, 500, 300, 1900]):
        assert send(
            paid,
            f"refund_{index}",
            "charge.refunded",
            {
                "payment_intent": "pi_0",
                "amount": 1900,
                "amount_refunded": amt,
                "currency": "usd",
                "livemode": True,
            },
        ).is_success
    conversions.store.save_customer(user, "cus_1")
    stripe.subscribe(user, "starter", "canceled")
    assert send(
        paid,
        "evt_end",
        "customer.subscription.deleted",
        {"id": "sub_1", "customer": "cus_1", "livemode": True},
    ).is_success
    events = [b["events"][0] for b in collect(conversions)]
    sales = [e["params"] for e in events if e["name"] == "purchase"]
    assert [s["payment_type"] for s in sales] == ["new_subscription", "renewal", "upgrade"]
    assert all(
        s["value"] == 19 and s["currency"] == "USD" and s["plan"] == "starter" for s in sales
    )
    refunds = [e["params"] for e in events if e["name"] == "refund"]
    assert [r["value"] for r in refunds] == [5, 14]
    assert all(r["transaction_id"] == sales[0]["transaction_id"] for r in refunds)
    assert sum(e["name"] == "first_paid_subscription" for e in events) == 1
    assert events[-1]["name"] == "subscription_cancelled"


def test_topup_delivery_retry_does_not_change_credits(paid, conversions, billing_settings):
    paid.post(URL, json=GRANT)
    user = user_id(billing_settings)
    session = {
        "mode": "payment",
        "payment_status": "paid",
        "client_reference_id": user,
        "currency": "usd",
        "livemode": True,
        "amount_total": 1500,
    }
    for i, override in enumerate([{"livemode": False}, {"amount_total": 0}, {}]):
        obj = {**session, "id": f"cs_{i}", "payment_intent": f"pi_{i}", **override}
        assert send(paid, f"evt_{i}", "checkout.session.completed", obj).is_success
    assert balance(paid) == 2700
    conversions.provider.send.return_value = False
    assert conversions.deliver_one()
    assert not conversions.deliver_one()
    assert conversions.provider.send.call_count == 1
    with conversions.store._tx() as db:
        db.execute("UPDATE analytics_events SET retry_at=now()")
    conversions.provider.send.return_value = True
    first, retry = collect(conversions)
    assert retry == first
    assert first["events"][0]["params"]["payment_type"] == "topup"
    assert balance(paid) == 2700


def test_only_successful_video_job_counts_for_its_actor(
    paid, conversions, billing_settings, monkeypatch
):
    collection = new_collection(paid)
    project = new_project(paid, collection=collection)
    node = video_node(paid, project)
    assert generate(paid, node).status_code == 402
    assert collect(conversions) == []
    invite = paid.post(f"/api/collections/{collection}/invites", json={"email": BOB}).json()
    bob = {**auth(BOB), "X-Edit-Session": "bobs"}
    assert paid.post(f"/api/invitations/{invite['id']}/accept", headers=bob).is_success
    actor = paid.post(URL, json=GRANT, headers=bob).json()["user_id"]
    paid.delete(f"/api/projects/{project}/lock")
    give(billing_settings, 100)
    completed = threading.Event()
    original = conversions.generated

    def recorded(*args, **kwargs):
        original(*args, **kwargs)
        completed.set()

    monkeypatch.setattr(conversions, "generated", recorded)
    response = paid.post(f"/api/nodes/{node['id']}/generate", headers=bob)
    assert response.status_code == 202, response.text
    assert wait_for_job(paid, response.json()["id"])["status"] == "succeeded"
    assert completed.wait(3)
    bodies = collect(conversions)
    assert [b["events"][0]["name"] for b in bodies] == [
        "first_generation",
        "first_video_completed",
    ]
    assert all(b["user_id"] == actor for b in bodies)


def test_checkout_is_not_a_payment(paid, conversions, stripe, monkeypatch):
    paid.post(URL, json=GRANT)

    def checkout():
        response = paid.post("/api/billing/checkout", json={"item": "creator"})
        assert response.json() == {"url": "https://checkout.example/s"}

    stripe.checkout.update(id="cs_test", livemode=False)
    checkout()
    assert collect(conversions) == []
    stripe.checkout.update(id="cs_live", livemode=True)
    checkout()
    checkout()
    [body] = collect(conversions)
    [event] = body["events"]
    assert (event["name"], event["params"]["plan"]) == ("begin_checkout", "creator")
    assert "cs_live" not in json.dumps(body)
    from canvas_api.analytics import _Batch

    before = balance(paid)
    stripe.checkout.update(id="cs_failure")
    failure = Mock(side_effect=RuntimeError("queue unavailable"))
    monkeypatch.setattr(_Batch, "add", failure)
    checkout()
    failure.assert_called_once()
    assert balance(paid) == before


def test_refund_received_before_payment_waits_for_consent_matched_sale(
    paid, conversions, billing_settings
):
    paid.post(URL, json=GRANT)
    user = user_id(billing_settings)
    conversions.store.save_customer(user, "cus_1")
    charge = {
        "customer": "cus_1",
        "payment_intent": "pi_late",
        "amount": 1500,
        "currency": "usd",
        "livemode": True,
    }
    for amount in [400, 200]:
        assert send(
            paid, f"refund_{amount}", "charge.refunded", {**charge, "amount_refunded": amount}
        ).is_success
    assert collect(conversions) == []
    session = {
        **charge,
        "id": "cs_late",
        "mode": "payment",
        "payment_status": "paid",
        "amount_total": 1500,
    }
    assert send(paid, "evt_paid", "checkout.session.completed", session).is_success
    sale, refund = [b["events"][0] for b in collect(conversions)]
    assert [sale["name"], refund["name"]] == ["purchase", "refund"]
    assert sale["params"]["transaction_id"] == refund["params"]["transaction_id"]
    assert refund["params"]["value"] == 4
    assert paid.post(URL, json={"granted": False}).is_success
    assert not conversions.store._one("SELECT 1 FROM analytics_refunds")


def test_passive_refresh_does_not_resurrect_withdrawn_choices(
    paid, conversions, billing_settings
):
    user = user_id(billing_settings)
    for url, grant in [(URL, GRANT), ("/api/track/consent", {"granted": True})]:
        assert paid.post(url, json={**grant, "decision_at": 100}).is_success
        assert paid.post(url, json={"granted": False, "decision_at": 200}).is_success
        for stamp in (0, 100, 200):
            assert paid.post(url, json={**grant, "decision_at": stamp}).status_code == 409
    paid.post("/api/track/signup", json={})
    assert not conversions.store.ad_profile(user)
    assert not conversions.store._one("SELECT 1 FROM analytics_profiles")
    assert paid.post(URL, json={**GRANT, "decision_at": 300}).is_success


def test_stale_browser_cannot_replace_newer_campaign(paid, conversions, billing_settings):
    for stamp, name in [(10, "first"), (20, "second"), (0, "cached"), (10, "older")]:
        paid.post(URL, json={**GRANT, "last": {"source": name}, "touch_at": stamp})
    conversions.project(user_id(billing_settings))
    [body] = collect(conversions)
    assert body["events"][0]["params"]["last_source"] == "second"


def test_webhook_receipt_recovers_after_queue_failure(
    paid, conversions, billing_settings, monkeypatch
):
    paid.post(URL, json=GRANT)
    sale = {
        "id": "cs_1",
        "payment_intent": "pi_1",
        "mode": "payment",
        "payment_status": "paid",
        "livemode": True,
        "client_reference_id": user_id(billing_settings),
        "amount_total": 1500,
        "currency": "usd",
    }
    with monkeypatch.context() as patch:
        patch.setattr(
            conversions, "_expand", Mock(side_effect=RuntimeError("queue unavailable"))
        )
        assert send(paid, "paid1", "checkout.session.completed", sale).is_success
    assert send(paid, "paid1", "checkout.session.completed", sale).is_success
    with conversions.store._tx() as db:
        assert db.execute("UPDATE analytics_receipts SET retry_at=now()").rowcount == 1
    [body] = collect(conversions)
    assert body["events"][0]["name"] == "purchase"
    assert balance(paid) == 900


@pytest.mark.parametrize("expire", [False, True])
def test_refund_only_follows_sent_sale(paid, conversions, billing_settings, expire):
    paid.post(URL, json=GRANT)
    sale = {
        "id": "cs_1",
        "payment_intent": "pi_1",
        "mode": "payment",
        "payment_status": "paid",
        "livemode": True,
        "client_reference_id": user_id(billing_settings),
        "amount_total": 1500,
        "currency": "usd",
    }
    send(paid, "paid1", "checkout.session.completed", sale)
    send(paid, "refund1", "charge.refunded", {**sale, "amount": 1500, "amount_refunded": 500})
    conversions.provider.send.side_effect = [False, True, True]
    assert conversions.deliver_one()
    assert not conversions.deliver_one()
    with conversions.store._tx() as db:
        db.execute(
            "UPDATE analytics_events SET attempts=?, retry_at=now() WHERE name='purchase'",
            (8 if expire else 1,),
        )
    events = [body["events"][0]["name"] for body in collect(conversions)]
    assert events == (["purchase"] if expire else ["purchase", "purchase", "refund"])


def test_late_invoice_uses_billed_plan_and_preserves_credit_rules(
    paid, conversions, stripe, billing_settings
):
    paid.post(URL, json=GRANT)
    user = user_id(billing_settings)
    conversions.store.save_customer(user, "cus_1")
    stripe.subscribe(user, "creator", "canceled")
    charge = {
        "customer": "cus_1",
        "id": "in_old",
        "amount_paid": 1900,
        "subscription": "sub_1",
        "payment_intent": "pi_old",
        "lines": {"data": [{"price": {"lookup_key": "starter_monthly"}}]},
        "livemode": True,
    }
    assert send(paid, "late", "invoice.paid", charge).is_success
    assert balance(paid) == 0
    [sale, first] = collect(conversions)
    assert sale["events"][0]["params"]["plan"] == "starter"
    assert first["events"][0]["name"] == "first_paid_subscription"


def test_replayed_cancellation_after_consent_is_ignored(
    paid, conversions, stripe, billing_settings
):
    user = user_id(billing_settings)
    conversions.store.save_customer(user, "cus_1")
    stripe.subscribe(user, "starter", "canceled")
    event = {"id": "sub_1", "customer": "cus_1", "livemode": True}
    for _ in range(2):
        assert send(paid, "ended", "customer.subscription.deleted", event).is_success
        paid.post(URL, json=GRANT)
    assert collect(conversions) == []
