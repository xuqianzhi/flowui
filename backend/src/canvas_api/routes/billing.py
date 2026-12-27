"""Plans, the balance, and Stripe's hosted pages and webhooks."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.concurrency import run_in_threadpool

from ..ads import send_purchase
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
    PlanRules,
    PriceList,
    VideoParams,
)
from ..deps import CatalogDep, SettingsDep, SpendingDep, StoreDep, UserDep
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


def plan_info(plan: plans.Plan, catalog: Catalog) -> PlanInfo:
    video = catalog.get(MediaKind.video, "seedance-2.0")
    image = catalog.get(MediaKind.image, "flux-2-klein")
    ad = plan.price(video.price(VideoParams(resolution="480p", duration_s=8)))
    if not plan.free_images_per_day:
        ad += 5 * plan.price(image.price(ImageParams()))
    makes = plan.models is None or video.id in plan.models
    return PlanInfo(
        id=plan.id,
        label=plan.label,
        usd=plan.usd,
        credits=plan.credits,
        free_text_per_day=plan.free_text_per_day,
        free_images_per_day=plan.free_images_per_day,
        discount_pct=plan.discount_pct,
        model_names=catalog.names(plan.models),
        resolutions=list(plan.resolutions) if plan.resolutions else None,
        collections=plan.collections,
        projects=plan.projects,
        ads=plan.credits // ad if makes else 0,
    )


@public.get("/prices", operation_id="getPrices")
def get_prices() -> PriceList:
    catalog = Catalog()
    return PriceList(
        plans=[plan_info(p, catalog) for p in (plans.FREE, *plans.PLANS.values())],
        topup_credits=plans.TOPUP_CREDITS,
        topup_usd=plans.TOPUP_USD,
        topup_subscriber_usd=plans.TOPUP_SUBSCRIBER_USD,
    )


def plan_rules(plan: plans.Plan | None, catalog: Catalog) -> PlanRules:
    """A plan as the app needs it (None: billing is off, nothing is limited)."""
    if plan is None:
        return PlanRules(id="", discount_pct=0)
    models = catalog.allowed(plan.models)
    return PlanRules(
        id=plan.id,
        discount_pct=plan.discount_pct,
        models=None if models is None else sorted(models),
        resolutions=list(plan.resolutions) if plan.resolutions else None,
    )


@router.get("", operation_id="getBilling", responses=responses(401, 403))
def get_billing(
    request: Request,
    store: StoreDep,
    user: UserDep,
    spending: SpendingDep,
    catalog: CatalogDep,
) -> BillingStatus:
    store.grant_admin_month(user.id)
    if spending.billing:
        store.grant_free_month(user.id)
    balance, free = store.balance(user.id)
    sub = store.subscription(user.id)
    plan = store.account_plan(user.id)
    used, limit = store.free_used_today(user.id), plan.free_per_day
    return BillingStatus(
        payments=request.app.state.stripe is not None,
        balance=balance,
        free_balance=free,
        rules=plan_rules(plan if spending.billing else None, catalog),
        free_monthly=spending.billing and store.has_free_month(user.id),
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
def refill_credits(
    request: Request,
    store: StoreDep,
    user: UserDep,
    spending: SpendingDep,
    catalog: CatalogDep,
) -> BillingStatus:
    """Admins only (403 ``forbidden``): add the admin plan's credits again,
    free of charge."""
    if not store.is_admin_account(user.id):
        raise ApiError(403, ErrorCode.forbidden, "only an admin can refill credits")
    store.refill_admin(user.id)
    return get_billing(request, store, user, spending, catalog)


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
            session |= {
                "mode": "subscription",
                "subscription_data": {"metadata": metadata},
                "allow_promotion_codes": True,
                "payment_method_types": ["card"],
            }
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
            checkout = stripe.post("/checkout/sessions", session)
        store.conversions.checkout(user.id, checkout, body.item)
        return Link(url=checkout["url"])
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
async def stripe_webhook(request: Request, background: BackgroundTasks) -> dict[str, bool]:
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
    store = request.app.state.store
    purchase = await run_in_threadpool(events.handle, store, stripe, event)
    if purchase is not None:
        # After Stripe has its answer: Meta being slow or down changes nothing.
        background.add_task(
            send_purchase,
            store,
            request.app.state.meta,
            request.app.state.settings.app_url,
            purchase,
        )
    return {"received": True}
