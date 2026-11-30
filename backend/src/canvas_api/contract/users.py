"""The signed-in user."""

from __future__ import annotations

from typing import Literal

from .common import CompleteModel, ContractModel


class UsageCounts(CompleteModel):
    text: int
    image: int
    video: int


class UsageLine(CompleteModel):
    """Part of today's bill: what one person generated in one collection."""

    # Null once the collection is deleted (the usage still counts).
    collection_id: str | None = None
    collection_name: str | None = None
    # Who generated it (null if their account is gone).
    email: str | None = None
    used: UsageCounts


class Me(CompleteModel):
    """Who you're signed in as, and what you pay for today (UTC): everything
    generated in your collections, by you or your editors, against your
    daily limits (0 means no limit)."""

    # "" for a phone sign-up with no email added.
    email: str
    phone: str = ""
    # A listed admin (see billing/plans.py and the admin-only models).
    admin: bool = False
    used_today: UsageCounts
    daily_limits: UsageCounts
    # ``used_today`` by collection and person, biggest first.
    breakdown: list[UsageLine] = []


class AccountDelete(ContractModel):
    """Confirms deleting the account: ``confirm`` must be "DELETE"."""

    confirm: Literal["DELETE"]
