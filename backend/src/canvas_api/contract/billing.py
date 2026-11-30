"""Plans, credits and payments."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import CompleteModel, ContractModel, Timestamp


class PlanInfo(CompleteModel):
    id: str
    label: str
    usd: int
    credits: int
    free_text_per_day: int
    free_images_per_day: int


class PriceList(CompleteModel):
    """What is sold, in US dollars. Model prices in credits: listModels."""

    plans: list[PlanInfo]
    topup_credits: int
    topup_usd: int
    topup_subscriber_usd: int
    trial_credits: int
    # What an example ad costs, for "about N ads a month": one 8-second 480p
    # video, and its five images on the cheapest model (free on plans with
    # free images).
    ad_video_credits: int
    ad_image_credits: int


class BillingStatus(CompleteModel):
    """The signed-in person's own account: they pay for everything generated
    in their collections."""

    # Whether plans and top-ups can be bought.
    payments: bool
    balance: int
    # How much of the balance is trial credits (480p, standard models).
    trial_balance: int
    plan: str | None = None
    # The subscription's state at Stripe, e.g. "active" or "past_due".
    status: str | None = None
    period_end: Timestamp | None = None
    cancel_at_period_end: bool = False
    free_text_used: int
    free_text_limit: int
    free_images_used: int
    free_images_limit: int
    # Has paid before, so there is a billing portal to open.
    has_customer: bool = False
    # An admin: the credits ``refillCredits`` adds (0 for everyone else).
    admin_refill: int = 0


class CreditLine(CompleteModel):
    """One change to the balance, newest first."""

    delta: int
    # trial, plan, topup, admin, charge, refund, refunded, disputed, ended.
    reason: str
    created_at: Timestamp
    model: str | None = None


class CheckoutRequest(ContractModel):
    item: Literal["starter", "creator", "studio", "topup"] = Field(
        description="A plan to subscribe to, or a credit top-up."
    )


class Link(CompleteModel):
    url: str
