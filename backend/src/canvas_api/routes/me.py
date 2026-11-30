from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Request, Response

from ..auth import is_admin
from ..billing.close import close_billing
from ..billing.stripe import StripeError
from ..contract import AccountDelete, ErrorCode, Me, UsageCounts
from ..deps import FilesDep, SettingsDep, StoreDep, UserDep, WorkerDep
from ..errors import ApiError, responses
from ..files import delete_all
from ..store.base import day_start

log = logging.getLogger(__name__)

router = APIRouter(tags=["me"])

# Deleting needs a sign-in this recent: a borrowed, long-open tab can't.
RECENT_SIGN_IN_S = 300


@router.get("/me", operation_id="getMe", responses=responses(401, 403))
def get_me(store: StoreDep, user: UserDep, settings: SettingsDep) -> Me:
    """Who you're signed in as (401 if not, 403 if your email isn't verified),
    and what you pay for today (everything generated in your collections,
    by anyone) against your limits."""
    start = day_start()
    used = store.usage_since(user.id, start)
    limits = settings.limits
    return Me(
        email=user.email,
        phone=user.phone,
        admin=is_admin(settings, user.email),
        used_today=UsageCounts(
            text=used.get("text", 0), image=used.get("image", 0), video=used.get("video", 0)
        ),
        daily_limits=UsageCounts(
            text=limits.text_per_day, image=limits.images_per_day, video=limits.videos_per_day
        ),
        breakdown=store.usage_breakdown(user.id, start),
    )


@router.delete(
    "/me",
    status_code=204,
    response_class=Response,
    operation_id="deleteAccount",
    responses=responses(401, 403, 502, 503),
)
def delete_account(
    body: AccountDelete,
    request: Request,
    store: StoreDep,
    worker: WorkerDep,
    files: FilesDep,
    user: UserDep,
) -> None:
    """Delete your account for good: subscriptions are canceled at once, then
    every collection you own (also for its editors) with its files, your
    credits and your records. 403 (``context.reason`` "stale_sign_in") unless
    you signed in within the last five minutes; if the subscription can't be
    canceled (502, 503), nothing is deleted. The Firebase sign-in itself is
    removed by the client."""
    if user.auth_time and time.time() - user.auth_time > RECENT_SIGN_IN_S:
        raise ApiError(
            403,
            ErrorCode.forbidden,
            "sign out and sign in again, then delete your account",
            {"reason": "stale_sign_in"},
        )
    try:
        close_billing(store, request.app.state.stripe, user.id)
    except StripeError as exc:
        log.error("account not deleted, Stripe failed for user %s: %s", user.id, exc)
        raise ApiError(
            502,
            ErrorCode.provider_error,
            "your subscription couldn't be canceled, so nothing was deleted; try again",
        ) from exc
    for collection in store.owned_collections(user.id):
        keys, active_jobs = store.delete_collection(collection)
        for job_id in active_jobs:
            worker.abort(job_id)
        delete_all(files, keys)
    store.delete_user(user.id, user.email)
    request.app.state.seen_users.pop(user.id, None)
    log.info("account deleted: user %s", user.id)
