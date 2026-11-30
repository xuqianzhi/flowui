"""What is sold: the plans, the top-ups and the free trial. Money is charged
by Stripe at the prices behind these lookup keys (see setup_stripe.py); the
dollar figures here are what the app shows and what setup creates."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    id: str
    label: str
    usd: int
    credits: int
    free_text_per_day: int
    free_images_per_day: int

    @property
    def lookup_key(self) -> str:
        return f"{self.id}_monthly"


PLANS = {
    p.id: p
    for p in (
        Plan("starter", "Starter", 19, 1500, 30, 0),
        Plan("creator", "Creator", 49, 4000, 100, 15),
        Plan("studio", "Studio", 129, 11000, 200, 40),
    )
}

# Admins (CANVAS_ALLOWED_EMAILS) have this plan free: its credits each
# calendar month, and as many again whenever they ask.
ADMIN_PLAN = PLANS["creator"]

TOPUP_CREDITS = 900
# Anyone may top up; an active subscription gets the lower price.
TOPUP_USD, TOPUP_SUBSCRIBER_USD = 15, 12
TOPUP_KEY, TOPUP_SUBSCRIBER_KEY = "topup_900", "topup_900_subscriber"
TOPUP_DAYS = 365

TRIAL_CREDITS = 500
TRIAL_DAYS = 30
# Trial credits make video at this resolution only, with no premium models.
TRIAL_RESOLUTION = "480p"

# Subscription statuses that count as subscribed.
ACTIVE_STATUSES = ("active", "trialing")
# Subscriptions that are over: anything else can still be charged.
ENDED_STATUSES = ("canceled", "incomplete_expired")
