"""Not paying twice: the rules for every paid model call.

Providers bill what they run, whether or not we ever see the answer. These
rules keep one click from becoming two paid requests. The shared code is
here; each adapter applies it, and says in a comment where it can't.

The rules:

1. A create request is never blindly resent. Retried only when it can't have
   created anything: it never connected, or the provider said 429. A timeout,
   a dropped connection or a 5xx after sending raises ``MaybeCreated``.
2. Every request can be told apart, to find it again or ask about it.
3. A request whose answer was lost, or that was being sent when the server
   stopped, is looked up at the provider and picked up, not sent again.
4. An accepted request's id is saved at once, so a restarted server polls it.
5. Reads (status, listing, downloading the result) are retried freely: they
   cost nothing, and giving up on one can waste a paid result.
6. A request we give up on (too slow, unreadable, or its node deleted) is
   canceled at the provider if that can still stop it being billed. Not one
   the server leaves behind when it stops: the next start resumes it. A user
   can't cancel one that has been sent (jobs/worker.py).
7. The provider must not retry on its own.

========================  ==========  ===========  ==========  ===========
rule                      Ark         OpenRouter   OpenAI      OpenAI
                          (Seedance)  (all) [f]    images      text
========================  ==========  ===========  ==========  ===========
1 never resent            yes         yes          yes         yes [a]
2 told apart              seed        no [b]       request id  request id
3 looked up               yes         no [b]       no [c]      no [c][d]
4 resumed                 yes         videos       no [c]      no [c]
5 reads retried           yes         yes          no reads    no reads
6 canceled                if queued   no [b]       no [e]      no [e]
7 no provider retries     none        none         none        none
========================  ==========  ===========  ==========  ===========

a. A step run or AI edit asks once more when an answer arrives but can't be
   read (routes/workflow.py): a second paid call, on purpose.
b. OpenRouter documents no idempotency key, no search for a job whose answer
   was lost and no way to cancel one. A lost video says it may have been made;
   its activity page shows whether it was billed. An image that never reached
   us is not billed.
c. OpenAI answers on the same connection and hands out no id before that:
   there is nothing to save, resume or fetch once it is lost. Its API
   documents no idempotency key either. ``X-Client-Request-Id`` is sent so
   support can be asked about a lost request.
d. Chat completions can be listed only if stored (``store: true``), which
   keeps users' prompts at OpenAI, so it is left off.
e. OpenAI documents no way to cancel these calls.
f. providers/fal.py follows the rules too; no model uses it.

The rest of the app's guards (each small, where the thing it guards is):

- One generation per node at a time: ``Store.create_job`` refuses a second
  active job inside one transaction; ``POST /nodes/{id}/generate`` answers
  409 ``job_in_progress``. One run per step, and one AI edit per node, too
  (routes/workflow.py).
- A step's Generate skips nodes already generating, and asks before paying
  for videos (workflow/confirm.ts). A node's Generate turns into Cancel, usable
  only while the job waits to be sent.
- Jobs live in the database: ``on_submitted`` saves the provider's id, and
  ``on_sending`` the seed and time before a create goes out (jobs/worker.py).
- Spending limits cap what can be run per day (spending.py).

Ark's own details (ark_safety.py):

- Every task gets a seed (random unless the node sets one), which Ark lists
  with it. After ``MaybeCreated`` or a restart mid-send, recent tasks are
  searched for that seed and the same settings. Found: picked up. Not found:
  the job fails, saying generating again is safe. The search itself failing:
  it says to check the Ark console first.
- Cancel sends DELETE only for a task still queued: on a finished one DELETE
  removes its record and video link instead.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

import httpx

from .base import ProviderError, reason

log = logging.getLogger(__name__)

SEND_ATTEMPTS = 4
# Statuses worth retrying for a read. A create is retried only on 429.
RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})

# How long cancelling may take before it is given up on (seconds).
CANCEL_TIMEOUT_S = 15


class MaybeCreated(ProviderError):
    """A create request went out but its answer was lost: it may be billed."""


class GaveUp(ProviderError):
    """We stopped following an accepted request (rule 6: cancel it)."""


class TimedOut(GaveUp):
    """It took too long."""


async def send_once(
    send: Callable[[], Awaitable[httpx.Response]],
    who: str,
    error: Callable[[httpx.Response], str],
    backoff_s: float = 2,
) -> httpx.Response:
    """Rule 1: make a paid request, resending only when it can't have
    arrived. Raises ``MaybeCreated`` if it may have, ``ProviderError`` if
    the provider refused it; ``error`` says why from its answer."""
    for attempt in range(1, SEND_ATTEMPTS + 1):
        last = attempt == SEND_ATTEMPTS
        try:
            response = await send()
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if last:
                raise ProviderError(f"could not connect to {who}: {reason(exc)}") from exc
        except httpx.TimeoutException as exc:
            raise MaybeCreated(f"{who} did not answer in time") from exc
        except httpx.HTTPError as exc:
            raise MaybeCreated(f"the connection to {who} dropped: {reason(exc)}") from exc
        else:
            if response.status_code < 400:
                return response
            if response.status_code >= 500:
                raise MaybeCreated(error(response))
            if response.status_code != 429 or last:
                raise ProviderError(error(response))
        await asyncio.sleep(backoff_s * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def openai_error(response: httpx.Response) -> str:
    """Why OpenAI refused, from its answer."""
    try:
        message = response.json()["error"]["message"]
        if message:
            return str(message)
    except (ValueError, KeyError, TypeError):
        pass
    return response.text[:300] or response.reason_phrase


async def openai_post(
    client: httpx.AsyncClient,
    url: str,
    api_key: str,
    backoff_s: float = 2,
    **kwargs: Any,
) -> httpx.Response:
    """A paid OpenAI call (rules 1 and 2). Its request id is logged if the
    answer is lost, to ask OpenAI whether it was billed."""
    request_id = str(uuid.uuid4())
    headers = {"Authorization": f"Bearer {api_key}", "X-Client-Request-Id": request_id}
    try:
        return await send_once(
            partial(client.post, url, headers=headers, **kwargs),
            "OpenAI",
            lambda r: f"OpenAI {r.status_code}: {openai_error(r)}",
            backoff_s,
        )
    except MaybeCreated:
        log.warning("OpenAI may bill a request whose answer was lost: %s", request_id)
        raise


async def read(
    send: Callable[[], Awaitable[httpx.Response]],
    who: str,
    error: Callable[[httpx.Response], str],
    backoff_s: float = 2,
) -> httpx.Response:
    """Rule 5: a free request, retried."""
    for attempt in range(1, SEND_ATTEMPTS + 1):
        last = attempt == SEND_ATTEMPTS
        try:
            response = await send()
        except httpx.HTTPError as exc:
            if last:
                raise ProviderError(f"could not reach {who}: {reason(exc)}") from exc
        else:
            if response.status_code < 400:
                return response
            if response.status_code not in RETRY_STATUSES or last:
                raise ProviderError(error(response))
        await asyncio.sleep(backoff_s * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


async def download(
    client: httpx.AsyncClient,
    url: str,
    max_bytes: int,
    backoff_s: float = 2,
    **options: Any,
) -> bytes:
    """Rule 5: fetch a finished result, trying again if it breaks off. `url`
    is a public or pre-signed one, unless `options` has the headers it needs
    (httpx drops a key when redirected to another host)."""
    for attempt in range(1, SEND_ATTEMPTS + 1):
        last = attempt == SEND_ATTEMPTS
        try:
            async with client.stream("GET", url, follow_redirects=True, **options) as r:
                if r.status_code >= 400:
                    if r.status_code not in RETRY_STATUSES or last:
                        raise ProviderError(f"downloading failed: HTTP {r.status_code}")
                else:
                    chunks, size = [], 0
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise ProviderError("the generated file is unexpectedly large")
                        chunks.append(chunk)
                    return b"".join(chunks)
        except httpx.HTTPError as exc:
            if last:
                raise ProviderError(f"downloading failed: {reason(exc)}") from exc
        await asyncio.sleep(backoff_s * 2 ** (attempt - 1))
    raise AssertionError("unreachable")
