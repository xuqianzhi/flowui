"""Telling Meta about signups and purchases (ads.py), with a fake Meta."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from canvas_api.ads import MetaEvents, sha256
from canvas_api.app import create_app
from canvas_api.billing.stripe import Stripe
from canvas_api.contract import Operation
from canvas_api.store import now

from .conftest import ALICE, opened_store, signed_in
from .test_billing import send, user_id

PIXEL = "1109153375489235"
TOKEN = "capi-token-not-real"
SESSION = {
    "id": "cs_1",
    "mode": "payment",
    "payment_status": "paid",
    "payment_intent": "pi_1",
    "customer": "cus_1",
    "amount_total": 1500,
    "currency": "usd",
}


@dataclass
class Meta:
    client: TestClient
    settings: object
    requests: list[httpx.Request] = field(default_factory=list)
    # Records each request, then answers with `answer`.
    transport: httpx.MockTransport | None = None
    # What Meta answers; raise to make it unreachable.
    answer: Callable[[httpx.Request], httpx.Response] = lambda r: httpx.Response(
        200, json={"events_received": 1}
    )

    def events(self) -> list[dict]:
        return [json.loads(r.content)["data"][0] for r in self.requests]

    def signup(self, **body) -> httpx.Response:
        return self.client.post("/api/track/signup", json=body)

    def consent(self, granted: bool, **body) -> httpx.Response:
        return self.client.post("/api/track/consent", json={"granted": granted, **body})

    def pay(self, event: str = "evt_1", **session) -> httpx.Response:
        obj = {**SESSION, "client_reference_id": user_id(self.settings), **session}
        return send(self.client, event, "checkout.session.completed", obj)


@pytest.fixture
def meta(billing_settings, stripe, fake_image, fake_video, fake_text) -> Iterator[Meta]:
    settings = replace(billing_settings, meta_pixel_id=PIXEL, meta_capi_token=TOKEN)
    generators = {
        Operation.image_generate: fake_image,
        Operation.image_edit: fake_image,
        Operation.video_generate: fake_video,
    }
    app = create_app(settings, generators, fake_text)
    with signed_in(app) as client:
        seen = Meta(client, settings)

        def answer(request: httpx.Request) -> httpx.Response:
            seen.requests.append(request)
            return seen.answer(request)

        app.state.stripe = Stripe("sk_test_x", transport=httpx.MockTransport(stripe))
        seen.transport = httpx.MockTransport(answer)
        app.state.meta = MetaEvents(PIXEL, TOKEN, transport=seen.transport)
        client.get("/api/me")
        yield seen


def test_a_signup_is_reported_once_with_hashed_details(meta):
    campaign = {"utm_source": "facebook", "utm_campaign": "launch", "fbclid": "abc"}
    page = "http://localhost:5180/#/"
    response = meta.signup(fbp="fb.1.1.2", fbc="fb.1.1.abc", source=campaign, url=page)
    assert response.status_code == 204
    assert meta.signup(fbp="fb.1.1.2").status_code == 204  # a retry
    [request] = meta.requests
    assert request.url.path == f"/v21.0/{PIXEL}/events"
    body = json.loads(request.content)
    assert body["access_token"] == TOKEN
    assert "test_event_code" not in body
    [event] = body["data"]
    uid = user_id(meta.settings)
    assert (event["event_name"], event["event_id"]) == ("CompleteRegistration", f"signup-{uid}")
    assert (event["action_source"], event["event_source_url"]) == ("website", page)
    user = event["user_data"]
    assert user["em"] == [sha256(ALICE)] and user["external_id"] == [sha256(uid)]
    assert (user["fbp"], user["fbc"]) == ("fb.1.1.2", "fb.1.1.abc")
    assert user["client_user_agent"] and ALICE not in request.content.decode()
    with opened_store(meta.settings) as store:
        row = store._one("SELECT ad_consent, ad_source FROM users WHERE id = ?", uid)
    assert row["ad_consent"] and json.loads(row["ad_source"]) == campaign


def test_a_page_address_that_is_not_ours_is_replaced(meta):
    meta.signup(url="https://evil.example/")
    assert meta.events()[0]["event_source_url"] == meta.settings.app_url


def test_only_new_accounts_are_reported(meta):
    with opened_store(meta.settings) as store, store._tx() as db:
        old = (now() - timedelta(days=3)).isoformat()
        db.execute("UPDATE users SET created_at = ?", (old,))
    assert meta.signup().status_code == 204
    assert meta.requests == []


def test_meta_failing_never_breaks_a_signup(meta):
    meta.answer = lambda request: httpx.Response(500, json={"error": {"message": "down"}})
    assert meta.signup().status_code == 204

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    meta.answer = unreachable
    with opened_store(meta.settings) as store, store._tx() as db:
        db.execute("UPDATE users SET ad_signup_sent = FALSE")
    assert meta.signup().status_code == 204


def test_nothing_is_sent_without_a_pixel_and_token(meta):
    meta.client.app.state.meta = MetaEvents("", "", transport=meta.transport)
    assert meta.signup().status_code == 204
    meta.consent(True)
    assert meta.pay().is_success
    assert meta.requests == []


def test_the_test_event_code_is_passed_on(meta):
    code = MetaEvents(PIXEL, TOKEN, "TEST123", meta.transport)
    meta.client.app.state.meta = code
    meta.signup()
    assert json.loads(meta.requests[0].content)["test_event_code"] == "TEST123"


def test_a_top_up_is_reported_as_a_purchase_by_someone_who_accepted(meta):
    meta.consent(True, fbp="fb.1.1.2", source={"utm_source": "facebook"})
    assert meta.pay("evt_1").is_success
    assert meta.pay("evt_1").is_success  # Stripe sends it again
    assert meta.pay("evt_other").is_success  # separate event for the same purchase
    [event] = meta.events()
    assert (event["event_name"], event["event_id"]) == ("Purchase", "pi_1")
    assert event["custom_data"] == {"value": 15.0, "currency": "USD"}
    assert event["user_data"]["em"] == [sha256(ALICE)]
    assert event["user_data"]["fbp"] == "fb.1.1.2"
    assert "client_ip_address" not in event["user_data"]


def test_a_purchase_is_not_reported_for_someone_who_did_not_accept(meta):
    assert meta.pay("evt_1").is_success
    meta.consent(True)
    meta.consent(False, fbp="fb.1.1.2")
    assert meta.pay("evt_2", id="cs_2", payment_intent="pi_2").is_success
    assert meta.requests == []
    with opened_store(meta.settings) as store:
        assert store.ad_profile(user_id(meta.settings)) is None
        row = store._one("SELECT ad_fbp FROM users")
    assert row["ad_fbp"] == ""  # declining forgets what was kept


def test_test_mode_and_free_payments_are_not_reported(meta):
    meta.consent(True)
    assert meta.pay("evt_1", livemode=False).is_success
    assert meta.pay("evt_2", id="cs_2", payment_intent="pi_2", amount_total=0).is_success
    assert meta.requests == []


def test_a_subscription_payment_is_reported_with_what_was_paid(meta, stripe):
    meta.consent(True)
    stripe.subscribe(user_id(meta.settings), "starter")
    invoice = {"id": "in_1", "subscription": "sub_1", "payment_intent": "pi_9"}
    invoice |= {"amount_paid": 2900, "currency": "usd"}
    assert send(meta.client, "evt_1", "invoice.paid", invoice).is_success
    [event] = meta.events()
    assert (event["event_name"], event["event_id"]) == ("Purchase", "pi_9")
    assert event["custom_data"] == {"value": 29.0, "currency": "USD"}


def test_meta_failing_never_fails_stripes_webhook(meta):
    meta.consent(True)
    meta.answer = lambda request: httpx.Response(500, json={})
    assert meta.pay().is_success
    assert len(meta.requests) == 1


def test_the_tracking_routes_need_a_sign_in(meta):
    anonymous = TestClient(meta.client.app)
    assert anonymous.post("/api/track/signup", json={}).status_code == 401
    assert anonymous.post("/api/track/consent", json={"granted": True}).status_code == 401


def test_meta_rejection_can_recover_on_distinct_payment_notification(meta):
    meta.consent(True)
    meta.answer = lambda request: httpx.Response(500, json={})
    assert meta.pay("first").is_success
    meta.answer = lambda request: httpx.Response(200, json={})
    assert meta.pay("second").is_success
    assert meta.pay("third").is_success
    assert len(meta.requests) == 2
    assert {event["event_id"] for event in meta.events()} == {"pi_1"}


def test_meta_payment_attempts_are_bounded(meta):
    meta.consent(True)
    meta.answer = lambda request: httpx.Response(503, json={})
    for i in range(5):
        assert meta.pay(f"evt_{i}").is_success
    assert len(meta.requests) == 3
