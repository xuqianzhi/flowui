"""Build a minimal payment record from a verified Stripe event, outside the DB lock."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from ..billing import plans
from ..billing.stripe import StripeError


def key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


@dataclass(frozen=True)
class Receipt:
    user: str
    kind: str
    reference: str
    currency: str = ""
    cents: int = 0
    plan: str = ""
    category: str = ""


def _plan(invoice, stripe) -> str:
    # Ignore negative proration credits. Never infer a past invoice from today's plan.
    found = set()
    for line in (invoice.get("lines") or {}).get("data", []):
        if line.get("amount", 1) <= 0:
            continue
        details = (line.get("pricing") or {}).get("price_details") or {}
        price = line.get("price") or details.get("price")
        if isinstance(price, str) and price.startswith("price_"):
            try:
                price = stripe.get(f"/prices/{price}")
            except StripeError:
                return "unknown"
        if isinstance(price, dict):
            found.add(plans.plan_of_price(price.get("lookup_key", "")) or "unknown")
    return found.pop() if len(found) == 1 else "unknown"


def payment_record(store, event, purchase, stripe) -> Receipt | None:
    obj = event["data"]["object"]
    if not obj.get("livemode", event.get("livemode", False)):
        return None
    kind = event["type"]
    currency = (obj.get("currency") or "usd").upper()
    if kind.startswith("checkout.session.") and purchase:
        return Receipt(
            purchase.user_id,
            "sale",
            key(purchase.event_id),
            currency,
            obj["amount_total"],
            "topup",
            "topup",
        )
    if kind not in ("invoice.paid", "charge.refunded", "customer.subscription.deleted"):
        return None
    user = purchase.user_id if purchase else None
    if not user and obj.get("customer"):
        user = store.customer_user(obj["customer"])
    if (
        kind == "charge.refunded"
        and obj.get("payment_intent")
        and obj.get("amount_refunded", 0) > 0
    ):
        reference = key(obj["payment_intent"])
        if not user:
            sale = store._one(
                "SELECT user_id FROM analytics_events WHERE event_key=?", "sale:" + reference
            )
            user = sale["user_id"] if sale else None
        if user:
            return Receipt(user, "refund", reference, currency, obj["amount_refunded"])
    if not user:
        return None
    if kind == "customer.subscription.deleted":
        return Receipt(user, "cancel", key(obj["id"]))
    if kind != "invoice.paid" or (obj.get("amount_paid") or 0) <= 0:
        return None
    from ..billing.events import _invoice_payment, _invoice_subscription

    if not _invoice_subscription(obj):
        return None
    # Credit eligibility can have ended by the time a paid invoice is delivered.
    if purchase:
        payment = purchase.event_id
    else:
        try:
            payment = _invoice_payment(stripe, obj)
        except StripeError:
            payment = None
    category = {
        "subscription_create": "new_subscription",
        "subscription_cycle": "renewal",
        "subscription_update": "upgrade",
    }.get(obj.get("billing_reason"), "subscription")
    return Receipt(
        user,
        "sale",
        key(payment or obj["id"]),
        currency,
        obj["amount_paid"],
        _plan(obj, stripe),
        category,
    )
