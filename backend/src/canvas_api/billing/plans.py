"""What is sold: the plans (the free one included) and the top-ups, and what
each plan allows. Money is charged by Stripe at the prices behind the lookup
keys (see setup_stripe.py); the dollar figures here are what the app shows and
what setup creates."""

from __future__ import annotations

from dataclasses import dataclass

# What FREE and STARTER can pick (None on a plan: every model). Admin-only
# models go by the public model they stand for.
_FREE_MODELS = frozenset(["gpt-6-luna", "flux-2-klein", "wan-3.0"])
_STARTER_MODELS = frozenset(
    [
        "gpt-6-luna",
        "gpt-6.1-terra",
        "flux-2-klein",
        "seedream-4.5",
        "seedream-5.0-lite",
        "seedream-5.5",
        "gpt-image-2.6-sunburst",
        "gpt-image-2.6-flare",
        "wan-3.0",
        "seedance-2.0",
    ]
)


@dataclass(frozen=True)
class Plan:
    id: str
    label: str
    usd: int
    # A month.
    credits: int
    free_text_per_day: int = 0
    free_images_per_day: int = 0
    # Off every price in the catalog.
    discount_pct: int = 0
    # The model IDs and video resolutions allowed (None: all).
    models: frozenset[str] | None = None
    resolutions: tuple[str, ...] | None = None
    # How many an owner may have (None: any number).
    collections: int | None = None
    projects: int | None = None
    # The Stripe price's lookup key ("": nothing is charged), and keys of its
    # earlier prices, which subscribers may still be on.
    lookup_key: str = ""
    old_lookup_keys: tuple[str, ...] = ()

    @property
    def free_per_day(self) -> dict[str, int]:
        """Free uses a day by kind."""
        return {"text": self.free_text_per_day, "image": self.free_images_per_day}

    def price(self, credits: int) -> int:
        """What something listed at `credits` costs on this plan, rounded up."""
        return (credits * (100 - self.discount_pct) + 99) // 100


FREE = Plan(
    "free",
    "Free",
    0,
    300,
    models=_FREE_MODELS,
    resolutions=("480p",),
    collections=1,
    projects=1,
)

# The paid plans.
PLANS = {
    p.id: p
    for p in (
        Plan(
            "starter",
            "Starter",
            19,
            1500,
            free_text_per_day=30,
            models=_STARTER_MODELS,
            collections=1,
            projects=10,
            lookup_key="starter_monthly",
        ),
        Plan(
            "creator",
            "Creator",
            49,
            4000,
            free_text_per_day=100,
            free_images_per_day=15,
            discount_pct=12,
            collections=3,
            projects=50,
            lookup_key="creator_monthly",
        ),
        Plan(
            "studio",
            "Studio",
            139,
            11000,
            free_text_per_day=200,
            free_images_per_day=40,
            discount_pct=18,
            lookup_key="studio_monthly_139",
            old_lookup_keys=("studio_monthly",),
        ),
    )
}


def plan_of_price(lookup_key: str) -> str:
    """The ID of the plan a Stripe price is for ("": none we know)."""
    for plan in PLANS.values():
        if lookup_key == plan.lookup_key or lookup_key in plan.old_lookup_keys:
            return plan.id
    return ""


# Admins (CANVAS_ALLOWED_EMAILS) have this plan free, without its limits on
# collections and projects: its credits each calendar month, and as many again
# whenever they ask.
ADMIN_PLAN = PLANS["creator"]

# Someone without an active subscription keeps this plan's models and limits
# while they hold credits from one of these sources (bought, or granted).
CREDITS_ONLY_PLAN = PLANS["starter"]
CREDITS_ONLY_SOURCES = ("topup", "admin")

TOPUP_CREDITS = 900
# Anyone may top up; an active subscription gets the lower price.
TOPUP_USD, TOPUP_SUBSCRIBER_USD = 15, 12
TOPUP_KEY, TOPUP_SUBSCRIBER_KEY = "topup_900", "topup_900_subscriber"
TOPUP_DAYS = 365

# Subscription statuses that count as subscribed.
ACTIVE_STATUSES = ("active", "trialing")
# Subscriptions that are over: anything else can still be charged.
ENDED_STATUSES = ("canceled", "incomplete_expired")
