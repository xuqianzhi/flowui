"""Plans, credits and payments."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import CompleteModel, ContractModel, Timestamp


class PlanRules(CompleteModel):
    """What the plan of whoever pays allows, and takes off prices."""

    # "free", "starter", "creator" or "studio" ("": billing is off). "starter"
    # also covers someone without a subscription who still has bought credits.
    id: str
    # Off every model's price, rounded up.
    discount_pct: int
    # Model IDs and video resolutions that can be used; null: all.
    models: list[str] | None = None
    resolutions: list[str] | None = None


class PlanInfo(CompleteModel):
    id: str
    label: str
    usd: int
    credits: int
    free_text_per_day: int
    free_images_per_day: int
    discount_pct: int
    # The names of the models it allows, by kind, and the video resolutions;
    # null: all.
    model_names: dict[str, list[str]] | None = None
    resolutions: list[str] | None = None
    # How many it allows; null: any number.
    collections: int | None = None
    projects: int | None = None
    # About how many example ads a month its credits make: one 8-second 480p
    # video on Seedance 2.0 and five images (free where the plan has free
    # images). 0: the plan can't make that ad.
    ads: int


class PriceList(CompleteModel):
    """What is sold, in US dollars. Model prices in credits: listModels."""

    # The free plan first, then the paid ones.
    plans: list[PlanInfo]
    topup_credits: int
    topup_usd: int
    topup_subscriber_usd: int


class BillingStatus(CompleteModel):
    """The signed-in person's own account: they pay for everything generated
    in their collections."""

    # Whether plans and top-ups can be bought.
    payments: bool
    balance: int
    # How much of the balance is free credits (a month's, or an earlier free
    # trial's).
    free_balance: int
    # Whether this month's free credits are this account's.
    free_monthly: bool
    # What your plan allows (see ``getCollectionPlan`` for a shared one).
    rules: PlanRules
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
    # free, plan, topup, admin, charge, refund, refunded, disputed, ended
    # (and "trial", from before the free plan).
    reason: str
    created_at: Timestamp
    model: str | None = None


class CheckoutRequest(ContractModel):
    item: Literal["starter", "creator", "studio", "topup"] = Field(
        description="A plan to subscribe to, or a credit top-up."
    )


class Link(CompleteModel):
    url: str
