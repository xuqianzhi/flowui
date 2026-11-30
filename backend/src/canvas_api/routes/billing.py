"""Plans, the balance, and Stripe's hosted pages and webhooks."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from ..billing import events, plans
from ..billing.stripe import Stripe, StripeError, verify_event
from ..catalog import Catalog
from ..contract import (
    BillingStatus,
    CheckoutRequest,
    CreditLine,
    ErrorCode,
    ImageParams,
    Link,
    MediaKind,
    PlanInfo,
    PriceList,
    VideoParams,
)
from ..deps import SettingsDep, StoreDep, UserDep
from ..errors import ApiError, responses

log = logging.getLogger(__name__)

# Signed in.
router = APIRouter(prefix="/billing", tags=["billing"])
# Open to anyone: the price list, and Stripe (which signs what it sends).
public = APIRouter(tags=["billing"])


def _stripe(request: Request) -> Stripe:
    stripe = request.app.state.stripe
    if stripe is None:
        raise ApiError(503, ErrorCode.generation_off, "payments aren't set up yet")
    return stripe


def _failed(exc: StripeError) -> ApiError:
    log.error("%s", exc)
    return ApiError(502, ErrorCode.provider_error, "the payment service failed; try again")


@public.get("/prices", operation_id="getPrices")
def get_prices() -> PriceList:
    video = Catalog().get(MediaKind.video, "seedance-2.0")
    image = Catalog().get(MediaKind.image, "flux-2-flash")
    return PriceList(
        ad_video_credits=video.price(VideoParams(resolution="480p", duration_s=8)),
        ad_image_credits=5 * image.price(ImageParams()),
        plans=[
            PlanInfo(
                id=p.id,
                label=p.label,
                usd=p.usd,
                credits=p.credits,
                free_text_per_day=p.free_text_per_day,
                free_images_per_day=p.free_images_per_day,
            )
            for p in plans.PLANS.values()
        ],
        topup_credits=plans.TOPUP_CREDITS,
        topup_usd=plans.TOPUP_USD,
        topup_subscriber_usd=plans.TOPUP_SUBSCRIBER_USD,
        trial_credits=plans.TRIAL_CREDITS,
    )


@router.get("", operation_id="getBilling", responses=responses(401, 403))
def get_billing(request: Request, store: StoreDep, user: UserDep) -> BillingStatus:
    store.grant_admin_month(user.id)
    balance, trial = store.balance(user.id)
    sub = store.subscription(user.id)
    used, limit = store.free_used_today(user.id), store.free_allowance(user.id)
    return BillingStatus(
        payments=request.app.state.stripe is not None,
        balance=balance,
        trial_balance=trial,
        plan=sub.plan if sub else None,
        status=sub.status if sub else None,
        period_end=sub.period_end if sub else None,
        cancel_at_period_end=sub.cancel_at_period_end if sub else False,
        free_text_used=used.get("text", 0),
        free_text_limit=limit["text"],
        free_images_used=used.get("image", 0),
        free_images_limit=limit["image"],
        has_customer=store.customer_id(user.id) is not None,
        admin_refill=plans.ADMIN_PLAN.credits if store.is_admin_account(user.id) else 0,
    )


@router.post("/refill", operation_id="refillCredits", responses=responses(401, 403))
def refill_credits(request: Request, store: StoreDep, user: UserDep) -> BillingStatus:
    """Admins only (403 ``forbidden``): add the admin plan's credits again,
    free of charge."""
    if not store.is_admin_account(user.id):
        raise ApiError(403, ErrorCode.forbidden, "only an admin can refill credits")
    store.refill_admin(user.id)
    return get_billing(request, store, user)


@router.get("/ledger", operation_id="listCreditLines", responses=responses(401, 403))
def list_credit_lines(store: StoreDep, user: UserDep) -> list[CreditLine]:
    return [
        CreditLine(
            delta=r["delta"],
            reason=r["reason"],
            created_at=datetime.fromisoformat(r["created_at"]),
            model=r["model"],
        )
        for r in store.credit_lines(user.id)
    ]


# One checkout is opened at a time (one API instance), so two clicks can't make
# two customers or two subscriptions.
_checkout_lock = threading.Lock()


def _already_subscribed() -> ApiError:
    return ApiError(
        409,
        ErrorCode.validation_error,
        "you already have a subscription; change it from Manage billing",
    )


def _only_checkout(stripe: Stripe, customer: str) -> None:
    """Before offering a subscription: 409 if Stripe already has one (we may
    not have heard yet), and close any other checkout for one."""
    found = stripe.get("/subscriptions", {"customer": customer, "status": "all", "limit": 100})
    if any(s["status"] not in plans.ENDED_STATUSES for s in found["data"]):
        raise _already_subscribed()
    open_checkouts = {"customer": customer, "status": "open", "limit": 100}
    for other in stripe.get("/checkout/sessions", open_checkouts)["data"]:
        if other.get("mode") == "subscription":
            stripe.post(f"/checkout/sessions/{other['id']}/expire", {})


def _customer(store, stripe: Stripe, user) -> str:
    if existing := store.customer_id(user.id):
        return existing
    data: dict = {"metadata": {"user_id": user.id}}
    if user.email:
        data["email"] = user.email
    customer = stripe.post("/customers", data)["id"]
    store.save_customer(user.id, customer)
    return customer


@router.post(
    "/checkout", operation_id="createCheckout", responses=responses(401, 403, 409, 502, 503)
)
def create_checkout(
    body: CheckoutRequest,
    request: Request,
    store: StoreDep,
    user: UserDep,
    settings: SettingsDep,
) -> Link:
    """A Stripe Checkout page to subscribe or top up. The top-up price
    follows the subscription: the caller can't choose it. 409 when already
    subscribed (change plans in the billing portal)."""
    stripe = _stripe(request)
    sub = store.subscription(user.id)
    subscribed = sub is not None and sub.active
    plan = plans.PLANS.get(body.item)
    if plan and sub and sub.status not in plans.ENDED_STATUSES:
        raise _already_subscribed()
    metadata = {"user_id": user.id}
    session: dict = {
        "success_url": f"{settings.app_url}/#/billing/paid",
        "cancel_url": f"{settings.app_url}/#/billing",
        "client_reference_id": user.id,
        "metadata": metadata,
        "automatic_tax": {"enabled": settings.stripe_tax},
    }
    try:
        if plan:
            key = plan.lookup_key
            session |= {"mode": "subscription", "subscription_data": {"metadata": metadata}}
        else:
            key = plans.TOPUP_SUBSCRIBER_KEY if subscribed else plans.TOPUP_KEY
            session |= {"mode": "payment", "payment_intent_data": {"metadata": metadata}}
        session["line_items"] = [{"price": stripe.price_id(key), "quantity": 1}]
        if settings.stripe_tax:
            session["customer_update"] = {"address": "auto"}
        with _checkout_lock:
            session["customer"] = _customer(store, stripe, user)
            if plan:
                _only_checkout(stripe, session["customer"])
            return Link(url=stripe.post("/checkout/sessions", session)["url"])
    except StripeError as exc:
        raise _failed(exc) from exc


@router.post(
    "/portal", operation_id="createPortal", responses=responses(401, 403, 404, 502, 503)
)
def create_portal(
    request: Request, store: StoreDep, user: UserDep, settings: SettingsDep
) -> Link:
    """Stripe's page to change the card or plan, see invoices, or cancel."""
    stripe = _stripe(request)
    customer = store.customer_id(user.id)
    if customer is None:
        raise ApiError(404, ErrorCode.not_found, "you haven't bought anything yet")
    try:
        data = {"customer": customer, "return_url": f"{settings.app_url}/#/billing"}
        return Link(url=stripe.post("/billing_portal/sessions", data)["url"])
    except StripeError as exc:
        raise _failed(exc) from exc


@public.post("/stripe/webhook", include_in_schema=False)
async def stripe_webhook(request: Request) -> dict[str, bool]:
    stripe = _stripe(request)
    try:
        event = verify_event(
            await request.body(),
            request.headers.get("stripe-signature", ""),
            request.app.state.settings.stripe_webhook_secret,
        )
    except ValueError as exc:
        raise ApiError(422, ErrorCode.validation_error, f"webhook refused: {exc}") from exc
    # A failure here is a 500, and Stripe sends the event again.
    await run_in_threadpool(events.handle, request.app.state.store, stripe, event)
    return {"received": True}
