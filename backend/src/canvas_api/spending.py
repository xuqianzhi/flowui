"""What may be spent on the model APIs: each owner's daily limits (for
everything generated in their collections), editors' own limits there, a
per-minute rate for text actions (per person), a cap on jobs waiting at once
(per owner), and a switch that turns every model call off.

A text batch counts as one action, including planning and all its writers.
The provider separately limits the calls made to carry it out.

With billing on, the owner's plan also decides which models and resolutions
can be used and takes its discount off the price, and each action is paid for by
the owner, with credits or the plan's free daily use. Anything that fails is refunded: a
charge stays "pending" until its job is recorded or its text is delivered,
and what a restart cut off is given back when the server next starts.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import replace

from .billing import plans
from .catalog import Catalog, Model
from .config import Limits
from .contract import ErrorCode, NodeParams, VideoParams
from .errors import ApiError
from .store import Store
from .store.base import day_start
from .store.billing import Item

_WORDS = {"text": "text generations", "image": "images", "video": "videos"}


def item(
    model: Model,
    params: NodeParams | None = None,
    video_input_s: float = 0,
    input_images: int = 0,
) -> Item:
    """What one use of `model` is listed at, before the payer's discount
    (`params`: an image or video's)."""
    return Item(
        kind=model.kind,
        model=model.id,
        credits=model.credits
        if params is None
        else model.price(params, video_input_s, input_images),
        free=model.free,
        resolution=params.resolution if isinstance(params, VideoParams) else "",
    )


class Spending:
    def __init__(
        self,
        store: Store,
        limits: Limits,
        catalog: Catalog,
        off: bool = False,
        billing: bool = False,
    ) -> None:
        self._store = store
        self._catalog = catalog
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

    def plan_of(self, collection_id: str) -> plans.Plan | None:
        """The plan of whoever pays for a collection (None with billing off)."""
        if not self.billing:
            return None
        return self._store.account_plan(self._store.owner_of_collection(collection_id))

    def models_of(self, plan: plans.Plan | None) -> frozenset[str] | None:
        """The models a plan can use (None: all)."""
        return None if plan is None else self._catalog.allowed(plan.models)

    def _priced(
        self, actor: str, payer: str, plan: plans.Plan, items: list[Item]
    ) -> list[Item]:
        """The items at the payer's price; 403 ``plan_limit`` for a model or
        resolution their plan lacks."""
        models = self.models_of(plan)
        for one in items:
            if models is not None and one.model not in models:
                what = self._catalog.label(one.model)
                lacks, context = what, {"what": what}
            elif one.resolution and plan.resolutions and one.resolution not in plan.resolutions:
                lacks, context = f"{one.resolution} video", {"resolution": one.resolution}
            else:
                continue
            whose = (
                "your plan doesn't"
                if payer == actor
                else "the plan of this collection's owner doesn't"
            )
            raise ApiError(
                403,
                ErrorCode.plan_limit,
                f"{whose} include {lacks}; pick another, or upgrade",
                context,
            )
        return [replace(one, credits=plan.price(one.credits)) for one in items]

    def charge(
        self,
        actor: str,
        collection_id: str,
        items: list[Item],
        plan: plans.Plan | None = None,
    ) -> list[str]:
        """Count actions (all of one kind) made by `actor` in a collection, and
        with billing on, have its owner pay for them. Returns a charge ID per
        item ("" with billing off), for refunds. `plan`: the owner's, if
        already looked up (``plan_of``).

        Refuses all of them: 403 if the owner's plan lacks a model, 429 if
        they would pass the owner's daily limit or the actor's own limit there,
        402 if the owner can't pay."""
        self.check_on()
        if not items:
            return []
        kind, amount = items[0].kind.value, len(items)
        if kind == "text":
            self._rate(actor, amount)
        with self._charging:
            return self._charge(actor, collection_id, items, plan)

    def _charge(
        self, actor: str, collection_id: str, items: list[Item], plan: plans.Plan | None
    ) -> list[str]:
        kind, amount = items[0].kind.value, len(items)
        start = day_start()
        payer = self._store.owner_of_collection(collection_id)
        if self.billing:
            plan = plan or self._store.account_plan(payer)
            items = self._priced(actor, payer, plan, items)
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
        charges = (
            self._store.take(payer, actor, items, plan) if self.billing else [""] * len(items)
        )
        try:
            self._store.record_usage(payer, actor, collection_id, kind, charges)
        except BaseException:
            self.refund(charges)
            raise
        return charges

    def settle(self, charges: list[str]) -> None:
        """A text action's results were delivered (see ``refund_unfinished``)."""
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
