"""Stopping all charges before an account is deleted."""

from __future__ import annotations

from ..contract import ErrorCode
from ..errors import ApiError
from ..store import Store
from . import plans
from .stripe import Stripe


def close_billing(store: Store, stripe: Stripe | None, user_id: str) -> None:
    """Cancel the account's subscriptions at once and close any checkout still
    open, so nothing can charge it again. StripeError (or 503 without Stripe
    while subscribed) means nothing was closed for certain: don't delete."""
    customer = store.customer_id(user_id)
    sub = store.subscription(user_id)
    live = sub is not None and sub.status not in plans.ENDED_STATUSES
    if stripe is None:
        if live:
            raise ApiError(
                503,
                ErrorCode.generation_off,
                "payments can't be reached, so your subscription can't be canceled; "
                "email us to delete your account",
            )
        return
    if customer is None:
        if live:
            stripe.delete(f"/subscriptions/{sub.subscription_id}")
        return
    # Asked of Stripe, not our copy: a payment may not have reached us yet.
    open_checkouts = {"customer": customer, "status": "open", "limit": 100}
    for session in stripe.get("/checkout/sessions", open_checkouts)["data"]:
        stripe.post(f"/checkout/sessions/{session['id']}/expire", {})
    subscriptions = {"customer": customer, "status": "all", "limit": 100}
    for found in stripe.get("/subscriptions", subscriptions)["data"]:
        if found["status"] not in plans.ENDED_STATUSES:
            stripe.delete(f"/subscriptions/{found['id']}")
