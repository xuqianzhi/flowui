"""Deleting an account: charges stop first, then everything of theirs goes."""

from __future__ import annotations

import time

import httpx
import pytest

from canvas_api.app import create_app
from canvas_api.auth import Authenticator, User
from canvas_api.billing.stripe import Stripe

from .conftest import ALICE, BOB, auth, open_store, signed_in
from .helpers import jpeg, upload
from .test_api import default_collection, new_project
from .test_billing import send, user_id

DELETE = {"confirm": "DELETE"}


def delete(client, body=DELETE, headers=None):
    return client.request("DELETE", "/api/me", json=body, headers=headers)


def one(settings, sql: str, *args):
    store = open_store(settings)
    try:
        return store._one(sql, *args)["n"]
    finally:
        store.close()


def test_everything_of_theirs_goes_and_others_keep_theirs(client, settings):
    project = new_project(client)
    assert upload(client, project, "a.jpg", jpeg()).is_success
    files = [p for p in settings.data_dir.rglob("*") if p.is_file()]
    assert files
    bobs = client.post("/api/collections", json={"name": "Bob's"}, headers=auth(BOB)).json()
    client.post(
        f"/api/collections/{bobs['id']}/invites", json={"email": ALICE}, headers=auth(BOB)
    )
    assert delete(client, {"confirm": "yes"}).status_code == 422
    assert delete(client).status_code == 204
    assert not [p for p in files if p.exists()]
    for table in ("users WHERE email", "collection_invites WHERE email"):
        assert one(settings, f"SELECT COUNT(*) AS n FROM {table} = ?", ALICE) == 0
    assert one(settings, "SELECT COUNT(*) AS n FROM collections WHERE name = ?", "Bob's") == 1
    # Signing in again starts an empty account.
    with signed_in(create_app(settings)) as again:
        assert again.get("/api/collections").json() == []
        assert default_collection(again)


def test_no_second_free_allowance_after_deleting(data_dir, database_url):
    from .conftest import make_settings

    settings = make_settings(data_dir, database_url, billing=True, new_free_per_day=5)
    with signed_in(create_app(settings)) as client:
        assert client.get("/api/billing").json()["balance"] == 300
        assert delete(client).status_code == 204
        assert client.get("/api/billing").json()["balance"] == 0


class Subscribed:
    """Fake Stripe with one live subscription and one open checkout."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1")
        self.calls.append(f"{request.method} {path}")
        if self.fail and request.method == "DELETE":
            return httpx.Response(500, json={"error": {"message": "down"}})
        if request.method == "GET" and path == "/checkout/sessions":
            return httpx.Response(200, json={"data": [{"id": "cs_open"}]})
        if request.method == "GET" and path == "/subscriptions":
            data = [
                {"id": "sub_1", "status": "past_due"},
                {"id": "sub_0", "status": "canceled"},
            ]
            return httpx.Response(200, json={"data": data})
        return httpx.Response(200, json={})


def customer(settings) -> None:
    store = open_store(settings)
    try:
        store.save_customer(store.user_by_email(ALICE), "cus_1")
    finally:
        store.close()


def test_charges_are_stopped_first(paid, billing_settings):
    customer(billing_settings)
    fake = Subscribed()
    paid.app.state.stripe = Stripe("sk_test_x", transport=httpx.MockTransport(fake))
    assert delete(paid).status_code == 204
    assert fake.calls == [
        "GET /checkout/sessions",
        "POST /checkout/sessions/cs_open/expire",
        "GET /subscriptions",
        "DELETE /subscriptions/sub_1",
    ]


def test_if_stripe_fails_nothing_is_deleted(paid, billing_settings):
    customer(billing_settings)
    default_collection(paid)
    paid.app.state.stripe = Stripe(
        "sk_test_x", transport=httpx.MockTransport(Subscribed(fail=True))
    )
    assert delete(paid).status_code == 502
    assert paid.get("/api/collections").json()
    assert user_id(billing_settings)


def test_a_subscriber_cannot_be_deleted_without_stripe(
    paid,
    billing_settings,
    stripe,
):
    stripe.subscribe(user_id(billing_settings), "starter")
    send(paid, "evt_1", "customer.subscription.created", {"id": "sub_1"})
    paid.app.state.stripe = None
    assert delete(paid).status_code == 503
    assert user_id(billing_settings)


@pytest.mark.parametrize(("age", "status"), [(30, 204), (3600, 403)])
def test_it_needs_a_recent_sign_in(client, monkeypatch, age, status):
    signed = User(id="u1", email=ALICE, auth_time=time.time() - age)
    monkeypatch.setattr(Authenticator, "user", lambda self, authorization: signed)
    assert delete(client).status_code == status
