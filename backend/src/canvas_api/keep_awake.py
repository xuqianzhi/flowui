"""Keep the server up while it has work, so it can scale to zero otherwise.

Cloud Run stops an instance that gets no requests, however busy it is with
work in the background. So while there is some, the server asks itself for
its health check through its public address.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

import httpx

log = logging.getLogger(__name__)


async def keep_awake(
    url: str,
    busy: Callable[[], bool],
    every_s: float = 60,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Request `url` every `every_s` seconds while `busy()`. Runs until
    canceled. `transport`: for tests."""
    async with httpx.AsyncClient(timeout=30, transport=transport) as client:
        while True:
            await asyncio.sleep(every_s)
            if not busy():
                continue
            try:
                (await client.get(url)).raise_for_status()
            except httpx.HTTPError as exc:
                log.warning("could not keep the server awake: %s", exc)
