"""Ark's way of following billing_safety.py's rules: telling a task apart by
its seed, finding one whose create answer was lost, canceling a queued one."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import Any

from ..contract import VideoParams
from .base import ProviderError
from .billing_safety import CANCEL_TIMEOUT_S

log = logging.getLogger(__name__)

TASKS_PATH = "/contents/generations/tasks"
MAX_SEED = 2**32 - 1
# How far back (seconds) to look for a task a lost create request may have
# made, allowing for clock skew between this machine and Ark.
RECOVERY_SLACK_S = 300
RECOVERY_PAGES = 3
RECOVERY_PAGE_SIZE = 50

Request = Callable[[str, str], Awaitable[Any]]


def pick_seed(params: VideoParams) -> int:
    """Rule 2: the node's seed, else a random one (always sent)."""
    return params.seed if params.seed is not None else secrets.randbelow(MAX_SEED)


def identity(params: VideoParams, seed: int) -> dict[str, Any]:
    """What a task this request made looks like in Ark's listing."""
    return {
        "seed": seed,
        "duration": params.duration_s,
        "ratio": params.ratio,
        "resolution": params.resolution,
    }


async def find_created(
    get: Request, model: str, want: dict[str, Any], since: float
) -> str | None:
    """Rule 3: the id of the task with this seed and these settings, created
    at or after `since` (Unix seconds, less RECOVERY_SLACK_S); None if Ark
    has none. Raises ProviderError when the listing can't be read: then
    nobody can say whether the task exists."""
    try:
        for page in range(1, RECOVERY_PAGES + 1):
            listing = await get(
                "GET",
                f"{TASKS_PATH}?page_num={page}&page_size={RECOVERY_PAGE_SIZE}"
                f"&filter.model={model}",
            )
            items = listing.get("items") or []
            for task in items:  # newest first
                if (task.get("created_at") or 0) < since - RECOVERY_SLACK_S:
                    return None
                if all(task.get(k) == v for k, v in want.items()) and task.get("id"):
                    return str(task["id"])
            if len(items) < RECOVERY_PAGE_SIZE:
                return None
    except ProviderError as exc:
        raise ProviderError(
            "The request to Seedance was lost and checking whether Ark created the "
            f"task failed too ({exc}). Check the Ark console before generating again, "
            "so you don't pay twice."
        ) from exc
    return None


async def cancel_if_queued(request: Request, task_id: str) -> None:
    """Rule 6: cancel a task only while it is queued (best effort: slow or
    failed answers are logged, never raised)."""
    try:
        async with asyncio.timeout(CANCEL_TIMEOUT_S):
            task = await request("GET", f"{TASKS_PATH}/{task_id}")
            if str(task.get("status")).lower() == "queued":
                await request("DELETE", f"{TASKS_PATH}/{task_id}")
    except Exception:  # best effort; the job is cancelled either way
        log.warning("could not cancel Seedance task %s", task_id, exc_info=True)
