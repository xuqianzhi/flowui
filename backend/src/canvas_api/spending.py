"""What may be spent on the model APIs: each owner's daily limits (for
everything generated in their collections), editors' own limits there, a
per-minute rate for text calls (per person), a cap on jobs waiting at once
(per owner), and a switch that turns every model call off.

Calls are counted against those limits when they are made; one that fails
(and so is refunded) stops counting.

With billing on, each call is also paid for by the collection's owner, with
credits or the plan's free daily use. Anything that fails is refunded: a
charge stays "pending" until its job is recorded or its text is delivered,
and what a restart cut off is given back when the server next starts.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from .billing import plans
from .catalog import Model
from .config import Limits
from .contract import ErrorCode, NodeParams, VideoParams
from .errors import ApiError
from .store import Store
from .store.base import day_start
from .store.billing import Item

_WORDS = {"text": "text calls", "image": "images", "video": "videos"}


def item(model: Model, params: NodeParams | None = None, video_input_s: float = 0) -> Item:
    """What one use of `model` costs (`params`: an image or video's)."""
    paid_only = model.premium or (
        isinstance(params, VideoParams) and params.resolution != plans.TRIAL_RESOLUTION
    )
    return Item(
        kind=model.kind,
        model=model.id,
        credits=model.credits if params is None else model.price(params, video_input_s),
        free=model.free,
        paid_only=paid_only,
    )


class Spending:
    def __init__(
        self, store: Store, limits: Limits, off: bool = False, billing: bool = False
    ) -> None:
        self._store = store
        self._limits = limits
        self._off = off
        self.billing = billing
        self._recent: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        # Checking a limit and recording the use happen together.
        self._charging = threading.Lock()

    def _daily(self, kind: str) -> int:
        return {
            "text": self._limits.text_per_day,
            "image": self._limits.images_per_day,
            "video": self._limits.videos_per_day,
        }[kind]

    def check_on(self) -> None:
        if self._off:
            raise ApiError(
                503, ErrorCode.generation_off, "generation is turned off for now; try later"
            )

    def charge(self, actor: str, collection_id: str, items: list[Item]) -> list[str]:
        """Count calls (all of one kind) made by `actor` in a collection, and
        with billing on, have its owner pay for them. Returns a charge ID per
        item ("" with billing off), for refunds.

        Refuses all of them: 429 if they would pass the owner's daily limit
        or the actor's own limit there, 402 if the owner can't pay."""
        self.check_on()
        if not items:
            return []
        kind, amount = items[0].kind.value, len(items)
        if kind == "text":
            self._rate(actor, amount)
        with self._charging:
            return self._charge(actor, collection_id, items)

    def _charge(self, actor: str, collection_id: str, items: list[Item]) -> list[str]:
        kind, amount = items[0].kind.value, len(items)
        start = day_start()
        payer = self._store.owner_of_collection(collection_id)
        limit = self._daily(kind)
        if limit:
            used = self._store.usage_since(payer, start).get(kind, 0)
            if used + amount > limit:
                whose = "today" if payer == actor else "today by this collection's owner"
                raise ApiError(
                    429,
                    ErrorCode.quota_exceeded,
                    f"daily limit reached: {used} of {limit} {_WORDS[kind]} used {whose} "
                    "(resets at 00:00 UTC)",
                    {"kind": kind, "used": str(used), "limit": str(limit)},
                )
        own = self._store.member_limits(collection_id, actor)
        own_limit = getattr(own, kind) if own is not None else None
        if own_limit is not None:
            used = self._store.usage_in(collection_id, actor, start).get(kind, 0)
            if used + amount > own_limit:
                message = (
                    f"you can't generate {_WORDS[kind]} in this collection"
                    if own_limit == 0
                    else f"your limit here is reached: {used} of {own_limit} {_WORDS[kind]} "
                    "used today (resets at 00:00 UTC; the owner can raise it)"
                )
                raise ApiError(
                    429,
                    ErrorCode.quota_exceeded,
                    message,
                    {
                        "kind": kind,
                        "used": str(used),
                        "limit": str(own_limit),
                        "scope": "editor",
                    },
                )
        charges = self._store.take(payer, actor, items) if self.billing else [""] * len(items)
        try:
            self._store.record_usage(payer, actor, collection_id, kind, charges)
        except BaseException:
            self.refund(charges)
            raise
        return charges

    def settle(self, charges: list[str]) -> None:
        """A text call's result was delivered (see ``refund_unfinished``)."""
        for charge in charges:
            if charge:
                self._store.settle_charge(charge)

    def refund(self, charges: list[str]) -> None:
        for charge in charges:
            if charge:
                self._store.refund_charge(charge)

    def _rate(self, person: str, amount: int) -> None:
        limit = self._limits.text_per_minute
        if not limit:
            return
        now = time.monotonic()
        with self._lock:
            recent = self._recent[person]
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) + amount > limit:
                raise ApiError(
                    429,
                    ErrorCode.quota_exceeded,
                    f"too many requests: at most {limit} a minute; wait a moment",
                    {"kind": "rate"},
                )
            recent.extend([now] * amount)

    def check_jobs(self, collection_id: str, adding: int) -> None:
        """Refuse (429) if `adding` more jobs would pass the waiting cap (for
        everything the collection's owner pays for)."""
        limit = self._limits.active_jobs
        if not limit:
            return
        active = self._store.active_job_count(self._store.owner_of_collection(collection_id))
        if active + adding > limit:
            raise ApiError(
                429,
                ErrorCode.quota_exceeded,
                f"{active} generations are already waiting or running (at most {limit}); "
                "wait for some to finish",
                {"kind": "jobs"},
            )
