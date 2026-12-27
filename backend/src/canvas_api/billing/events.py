"""What each Stripe event does to credits and subscriptions.

Paid credits are granted only here, from signed events. A subscription is always
re-read from Stripe, so late or repeated events can't set an old state; a
grant's reference (the invoice or session) stops it being made twice."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from ..ads import Purchase
from ..store import Store, now
from ..store.billing import Subscription
from . import plans
from .stripe import Stripe

log = logging.getLogger(__name__)


def _user_of(store: Store, obj: dict) -> str | None:
    user = (obj.get("metadata") or {}).get("user_id") or obj.get("client_reference_id")
    if not user and obj.get("customer"):
        user = store.customer_user(obj["customer"])
    if user and store.user_exists(user):
        return user
    log.warning("a Stripe %s names no known user", obj.get("object"))
    return None


def _subscription(store: Store, stripe: Stripe, subscription_id: str) -> Subscription | None:
    """Read the subscription from Stripe and save it."""
    data = stripe.get(f"/subscriptions/{subscription_id}")
    user = _user_of(store, data)
    if user is None:
        return None
    item = data["items"]["data"][0]
    # Newer API versions put the period on the item.
    end = item.get("current_period_end") or data.get("current_period_end")
    # Set to end with this period: older subscriptions say so with a flag,
    # newer ones (the portal's, too) with the time they end.
    ending = data.get("cancel_at_period_end") or (
        data.get("cancel_at") and end and data["cancel_at"] <= end
    )
    sub = Subscription(
        user,
        data["id"],
        plans.plan_of_price(item["price"].get("lookup_key") or ""),
        data["status"],
        datetime.fromtimestamp(end, UTC) if end else None,
        bool(ending),
    )
    store.save_subscription(sub)
    return sub


def _invoice_subscription(invoice: dict) -> str | None:
    parent = invoice.get("parent") or {}
    details = parent.get("subscription_details") or {}
    return invoice.get("subscription") or details.get("subscription")


def _invoice_payment(stripe: Stripe, invoice: dict) -> str | None:
    if invoice.get("payment_intent"):
        return invoice["payment_intent"]
    found = stripe.get("/invoice_payments", {"invoice": invoice["id"], "limit": 1})["data"]
    return found[0]["payment"].get("payment_intent") if found else None


def _purchase(user: str, event_id: str | None, obj: dict, cents: int | None) -> Purchase | None:
    """A paid payment, to report to Meta. Not test-mode ones, nor free ones."""
    if obj.get("livemode") is False or not cents or not event_id:
        return None
    return Purchase(user, event_id, cents / 100, obj.get("currency") or "usd")


def _checkout_done(store: Store, stripe: Stripe, session: dict) -> Purchase | None:
    user = _user_of(store, session)
    if user is None:
        return None
    if session.get("customer"):
        store.save_customer(user, session["customer"])
    if session.get("mode") == "payment" and session.get("payment_status") == "paid":
        store.grant_credits(
            user,
            "topup",
            plans.TOPUP_CREDITS,
            now() + timedelta(days=plans.TOPUP_DAYS),
            ref=session["id"],
            payment_ref=session.get("payment_intent"),
        )
        return _purchase(
            user,
            session.get("payment_intent") or session["id"],
            session,
            session.get("amount_total"),
        )
    return None


def _invoice_paid(store: Store, stripe: Stripe, invoice: dict) -> Purchase | None:
    subscription_id = _invoice_subscription(invoice)
    if not subscription_id:
        return None
    sub = _subscription(store, stripe, subscription_id)
    if sub is None or not sub.active or sub.period_end is None:
        return None
    plan = plans.PLANS.get(sub.plan)
    if plan is None:
        log.error("subscription %s is for no known plan: %r", subscription_id, sub.plan)
        return None
    # A renewal grants the plan's credits; an upgrade part-way, the difference.
    due = plan.credits - store.plan_credits_granted(sub.user_id, sub.period_end)
    payment = _invoice_payment(stripe, invoice)
    if due > 0:
        store.grant_credits(
            sub.user_id, "plan", due, sub.period_end, ref=invoice["id"], payment_ref=payment
        )
    return _purchase(sub.user_id, payment or invoice["id"], invoice, invoice.get("amount_paid"))


def _invoice_failed(store: Store, stripe: Stripe, invoice: dict) -> None:
    if subscription_id := _invoice_subscription(invoice):
        _subscription(store, stripe, subscription_id)


def _subscription_changed(store: Store, stripe: Stripe, data: dict) -> None:
    sub = _subscription(store, stripe, data["id"])
    if sub is not None and sub.status == "canceled":
        current = store.subscription(sub.user_id)
        if current and current.subscription_id == sub.subscription_id:
            store.remove_credits(reason="ended", user_id=sub.user_id, source="plan")


def _refunded(store: Store, stripe: Stripe, charge: dict) -> None:
    if charge.get("payment_intent") and charge.get("amount"):
        store.remove_credits(
            reason="refunded",
            payment_ref=charge["payment_intent"],
            share=charge.get("amount_refunded", 0) / charge["amount"],
        )


def _disputed(store: Store, stripe: Stripe, dispute: dict) -> None:
    if dispute.get("payment_intent"):
        for user in store.remove_credits(
            reason="disputed", payment_ref=dispute["payment_intent"]
        ):
            store.flag_customer(user)
            log.error("payment dispute: user %s is flagged", user)


HANDLERS = {
    "checkout.session.completed": _checkout_done,
    "checkout.session.async_payment_succeeded": _checkout_done,
    "invoice.paid": _invoice_paid,
    "invoice.payment_failed": _invoice_failed,
    "customer.subscription.created": _subscription_changed,
    "customer.subscription.updated": _subscription_changed,
    "customer.subscription.deleted": _subscription_changed,
    "charge.refunded": _refunded,
    "charge.dispute.created": _disputed,
}


def handle(store: Store, stripe: Stripe, event: dict) -> Purchase | None:
    """Do what the event means. Returns a payment to report as a purchase
    (see ads.py), once: a repeated event returns nothing."""
    if store.event_seen(event["id"]):
        return None
    handler = HANDLERS.get(event["type"])
    log.info("stripe event %s (%s)", event["type"], event["id"])
    purchase = handler(store, stripe, event["data"]["object"]) if handler is not None else None
    # Recorded after: a failure is retried by Stripe, and grants don't repeat.
    receipt = store.conversions.receipt(event, purchase, stripe)
    if not store.record_event(event["id"], receipt):
        return None
    if receipt:
        store.conversions.process_receipt()
    return purchase
