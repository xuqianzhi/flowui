"""Crashes in people's browsers, written to the server log (frontend
src/reportErrors.ts). Open to anyone, since signed-out pages report too, so
it's short, capped in size and rate, and stores nothing."""

from __future__ import annotations

import logging
import time
from collections import deque

from fastapi import APIRouter
from pydantic import Field

from ..contract.common import ContractModel

log = logging.getLogger(__name__)

router = APIRouter(tags=["client errors"])

# The most written a minute, whoever sends them.
PER_MINUTE = 30
_recent: deque[float] = deque()


class ClientError(ContractModel):
    message: str = Field(max_length=500)
    stack: str = Field(default="", max_length=2000)
    page: str = Field(default="", max_length=200)


@router.post("/client-errors", status_code=204, include_in_schema=False)
def report_client_error(body: ClientError) -> None:
    now = time.monotonic()
    while _recent and _recent[0] < now - 60:
        _recent.popleft()
    if len(_recent) >= PER_MINUTE:
        return
    _recent.append(now)
    # One line each: nothing a sender writes can pose as another log line.
    parts = (body.page, body.message, body.stack)
    page, message, stack = (" | ".join(p.splitlines()) for p in parts)
    log.error("browser error on %s: %s %s", page, message, stack)
