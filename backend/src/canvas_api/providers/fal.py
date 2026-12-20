"""Images and videos from models hosted by fal, over its queue API.

Not in use: every model it ran is on OpenRouter (openrouter.py) or no longer
offered. Kept because we might use it in the future.

Submit a request, poll its status, fetch the result and download the file.
Reference files go inline as data URIs, shrunk like every provider's
(``RefFile.load``). An image for a Seedance model is also padded to an aspect
ratio it takes.

Not paying twice follows billing_safety.py. fal's own parts:

- fal retries queued requests by itself unless told not to
  (``X-Fal-No-Retry``).
- ``X-Fal-Request-Start-Timeout``: a request still queued when we would have
  given up is never started.
- fal takes no idempotency key and lets us attach no id of our own. A lost
  request is searched for in fal's request history, by endpoint, time and
  what was sent (the key needs ``models:requests:read``).
- Once fal answers, the request's URL is saved (``on_submitted``), and a
  restarted server polls it instead of sending again.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any

import httpx

from ..contract import ImageParams, MediaKind, VideoParams
from ..domain.workflow import image_label
from .base import (
    SHUTDOWN,
    GenerationRequest,
    GenerationResult,
    ProviderError,
    RefFile,
    label_mentions,
    reason,
)
from .billing_safety import (
    CANCEL_TIMEOUT_S,
    GaveUp,
    MaybeCreated,
    TimedOut,
    download,
    read,
    send_once,
)
from .media import mp4_info, sniff_image

log = logging.getLogger(__name__)

QUEUE_URL = "https://queue.fal.run"
HISTORY_URL = "https://api.fal.ai/v1/models/requests/by-endpoint"
# How far back before the send time a lost request is searched for (clock skew).
HISTORY_SLACK_S = 60
MAX_RESULT_BYTES = 500 * 1024 * 1024
# What a job says (its user is refunded; the log tells us what to check).
MAYBE_MADE = "fal may have run the request without answering"


# --- what each model is sent --------------------------------------------------------


@dataclass(frozen=True)
class Call:
    endpoint: str
    body: dict[str, Any]


def _data_uri(ref: RefFile, *, pad: bool = False) -> str:
    return ref.load(pad=pad).data_url()


def _flux(prompt: str, params: ImageParams, images: list[str]) -> Call:
    body: dict[str, Any] = {"prompt": prompt, "output_format": "png"}
    if params.size != "auto":
        width, height = (int(n) for n in params.size.split("x"))
        body["image_size"] = {"width": width, "height": height}
    if not images:
        return Call("fal-ai/flux-2/flash", body)
    return Call("fal-ai/flux-2/flash/edit", {**body, "image_urls": images})


# Seedream draws large pictures only: the app's sizes, scaled to its range.
_SEEDREAM_SIZES = {
    "1024x1024": (2048, 2048),
    "1536x1024": (2880, 1920),
    "1024x1536": (1920, 2880),
}


def _seedream(prompt: str, params: ImageParams, images: list[str]) -> Call:
    body: dict[str, Any] = {"prompt": prompt}
    if size := _SEEDREAM_SIZES.get(params.size):
        body["image_size"] = {"width": size[0], "height": size[1]}
    base = "fal-ai/bytedance/seedream/v4.5"
    if not images:
        return Call(f"{base}/text-to-image", body)
    return Call(f"{base}/edit", {**body, "image_urls": images})


_NANO_RATIOS = {"auto": "auto", "1024x1024": "1:1", "1536x1024": "3:2", "1024x1536": "2:3"}


def _nano_banana(prompt: str, params: ImageParams, images: list[str]) -> Call:
    ratio = _NANO_RATIOS[params.size]
    body: dict[str, Any] = {"prompt": prompt, "output_format": "png", "resolution": "1K"}
    if not images:
        body["aspect_ratio"] = "1:1" if ratio == "auto" else ratio
        return Call("fal-ai/nano-banana-pro", body)
    return Call(
        "fal-ai/nano-banana-pro/edit", {**body, "aspect_ratio": ratio, "image_urls": images}
    )


IMAGE_CALLS: dict[str, Callable[[str, ImageParams, list[str]], Call]] = {
    "flux-2-flash": _flux,
    "seedream-4.5": _seedream,
    "nano-banana-pro": _nano_banana,
}


def _seedance(version: str) -> Callable[..., Call]:
    def call(prompt: str, params: VideoParams, images: list[str], videos: list[str]) -> Call:
        body: dict[str, Any] = {
            "prompt": prompt,
            "resolution": params.resolution,
            "aspect_ratio": params.ratio,
            "duration": str(params.duration_s),
            "generate_audio": params.generate_audio,
        }
        base = f"bytedance/seedance-{version}/us"
        if not images and not videos:
            return Call(f"{base}/text-to-video", body)
        if images:
            body["image_urls"] = images
        if videos:
            body["video_urls"] = videos
        return Call(f"{base}/reference-to-video", body)

    return call


def _wan(prompt: str, params: VideoParams, images: list[str], videos: list[str]) -> Call:
    body: dict[str, Any] = {
        "prompt": prompt,
        "resolution": params.resolution,
        "aspect_ratio": params.ratio,
        "duration": params.duration_s,
        "audio": params.generate_audio,
    }
    if not images and not videos:
        return Call("alibaba/wan-3.0/text-to-video", body)
    if images:
        body["reference_image_urls"] = images
    if videos:
        body["reference_video_urls"] = videos
    return Call("alibaba/wan-3.0/reference-to-video", body)


def _magi(prompt: str, params: VideoParams, images: list[str], videos: list[str]) -> Call:
    # 1080p only: there is no resolution to send.
    body: dict[str, Any] = {
        "prompt": prompt,
        "aspect_ratio": params.ratio,
        "duration": params.duration_s,
        "generate_audio": params.generate_audio,
    }
    if not images and not videos:
        return Call("sand-ai/magi-2/text-to-video", body)
    if images:
        body["reference_image_urls"] = images
    if videos:
        body["reference_video_urls"] = videos
    return Call("sand-ai/magi-2/reference-to-video", body)


def _veo(prompt: str, params: VideoParams, images: list[str], videos: list[str]) -> Call:
    body: dict[str, Any] = {
        "prompt": prompt,
        "resolution": params.resolution,
        "aspect_ratio": params.ratio,
        "duration": f"{params.duration_s}s",
        "generate_audio": params.generate_audio,
    }
    if not images:
        return Call("fal-ai/veo3.1", body)
    return Call("fal-ai/veo3.1/reference-to-video", {**body, "image_urls": images})


VIDEO_CALLS: dict[str, Callable[..., Call]] = {
    "seedance-2.0": _seedance("2.0"),
    "seedance-2.5": _seedance("2.5"),
    "wan-3.0": _wan,
    "magi-2": _magi,
    "veo-3.1": _veo,
}


def _labels(model: str) -> tuple[Callable[[int], str], Callable[[int], str]]:
    """How a model's prompt names its image and video inputs."""
    if model.startswith("seedance"):
        return (lambda n: f"@Image{n}"), (lambda n: f"@Video{n}")
    return (lambda n: f"Image {n}"), (lambda n: f"Video {n}")


def build_call(request: GenerationRequest) -> Call:
    """The endpoint and body for a request (blocking: encodes the files)."""
    params = request.params
    if isinstance(params, ImageParams) and params.model in IMAGE_CALLS:
        images = [f for f in request.files if f.kind == MediaKind.image]
        prompt = label_mentions(
            request.prompt, images, lambda n: image_label(n, request.prompt)
        )
        return IMAGE_CALLS[params.model](prompt, params, [_data_uri(f) for f in images])
    if isinstance(params, VideoParams) and params.model in VIDEO_CALLS:
        images = [f for f in request.files if f.kind == MediaKind.image]
        videos = [f for f in request.files if f.kind == MediaKind.video]
        image_name, video_name = _labels(params.model)
        # Seedance refuses an image outside 0.4 to 2.5.
        pad = params.model.startswith("seedance")
        prompt = label_mentions(request.prompt, images, image_name)
        prompt = label_mentions(prompt, videos, video_name)
        call = VIDEO_CALLS[params.model](
            prompt,
            params,
            [_data_uri(f, pad=pad) for f in images],
            [_data_uri(f) for f in videos],
        )
        if request.end_user and call.endpoint.startswith("bytedance/"):
            call.body["end_user_id"] = request.end_user
        return call
    raise ProviderError(f"fal has no model {params.model!r} for this kind of node")


# --- the queue ---------------------------------------------------------------------


class FalGenerator:
    """Runs image and video jobs on fal. A video's request URL is its task id."""

    # The worker may hand a saved request URL back via resume_task_id.
    resumable = True

    def __init__(
        self,
        api_key: str,
        *,
        poll_interval_s: float = 5,
        poll_timeout_s: float = 1800,
        http_timeout_s: float = 600,
        transport: httpx.AsyncBaseTransport | None = None,
        backoff_s: float = 2,
    ) -> None:
        self._api_key = api_key
        self._poll_interval_s = poll_interval_s
        self._poll_timeout_s = poll_timeout_s
        self._timeout = httpx.Timeout(http_timeout_s, connect=15)
        self._transport = transport
        self._backoff_s = backoff_s

    async def run(self, request: GenerationRequest) -> GenerationResult:
        if not self._api_key:
            raise ProviderError("FAL_KEY is not set on the backend")
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            url = request.resume_task_id
            if url is None:
                call = await asyncio.to_thread(build_call, request)
                if request.resume_seed is None:
                    url = await self._create(client, request, call)
                else:  # the server stopped while sending it (rule 3)
                    url = await self._find(client, request, call, request.resume_since or 0)
                    if url is None:
                        raise self._lost(call, "the server restarted while sending it")
                if request.on_submitted:
                    request.on_submitted(url)
            try:
                result = await self._wait(client, url)
            except (asyncio.CancelledError, GaveUp) as exc:
                # Stops a request still in the queue from being run and billed.
                if SHUTDOWN not in exc.args:
                    await asyncio.shield(self._cancel(client, url))
                raise
            return await self._file(client, request, result)

    async def _create(
        self, client: httpx.AsyncClient, request: GenerationRequest, call: Call
    ) -> str:
        """Send the request; if its answer is lost, look for it."""
        sent = time.time()
        if request.on_sending:
            request.on_sending(0, sent)  # fal takes no seed to tell it by
        try:
            return await self._submit(client, call)
        except MaybeCreated as exc:
            if url := await self._find(client, request, call, sent):
                return url
            raise self._lost(call, str(exc)) from exc

    @staticmethod
    def _lost(call: Call, why: str) -> ProviderError:
        log.warning("check fal's dashboard: %s may be billed (%s)", call.endpoint, why)
        return ProviderError(f"{why}. {MAYBE_MADE}")

    async def _submit(self, client: httpx.AsyncClient, call: Call) -> str:
        log.info("sending %s: %.2f MB", call.endpoint, len(json.dumps(call.body)) / 1024 / 1024)
        headers = self._auth() | {
            "X-Fal-No-Retry": "1",
            "X-Fal-Request-Start-Timeout": str(int(self._poll_timeout_s)),
        }
        response = await send_once(
            partial(
                client.post, f"{QUEUE_URL}/{call.endpoint}", headers=headers, json=call.body
            ),
            "fal",
            _error,
            self._backoff_s,
        )
        url = str(response.json().get("response_url") or "")
        if not url.startswith(f"{QUEUE_URL}/"):
            raise MaybeCreated("fal gave no request URL")
        return url

    async def _find(
        self,
        client: httpx.AsyncClient,
        request: GenerationRequest,
        call: Call,
        since: float,
    ) -> str | None:
        """The URL of a request like `call`, sent since `since`, that no other
        job has: from fal's history. None if it isn't there, the history can't
        be read, or it might be someone else's: the account is shared, and
        files are only counted."""
        has_files = any(isinstance(v, list) for v in call.body.values())
        if has_files and "end_user_id" not in call.body:
            return None
        start = datetime.fromtimestamp(max(0, since - HISTORY_SLACK_S), UTC)
        try:
            listing = await self._get(
                client,
                HISTORY_URL,
                params={
                    "endpoint_id": call.endpoint,
                    "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "expand": "payloads",
                    "limit": "100",
                },
            )
        except ProviderError as exc:
            log.warning("could not read fal's request history: %s", exc)
            return None
        # A queue URL names only the owner and the app, not the whole endpoint.
        app = "/".join(call.endpoint.split("/")[:2])
        matches = [
            f"{QUEUE_URL}/{app}/requests/{item.get('request_id')}"
            for item in listing.get("items") or []
            if _same_request(call.body, item.get("json_input"))
        ]
        free = [u for u in matches if not (request.claimed and request.claimed(u))]
        if len(free) != 1:  # none, or no telling which
            return None
        log.info("found the lost fal request for %s", call.endpoint)
        return free[0]

    async def _wait(self, client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        # A saved URL comes from the database: the key goes to fal only.
        if not url.startswith(f"{QUEUE_URL}/"):
            raise ProviderError("this job's saved request is not a fal one")
        deadline = time.monotonic() + self._poll_timeout_s
        while True:
            try:
                status = await self._get(client, f"{url}/status")
            except ProviderError as exc:
                raise GaveUp(str(exc)) from exc
            if status.get("status") == "COMPLETED":
                if status.get("error"):
                    raise ProviderError(f"fal: {status['error']}")
                return await self._get(client, url)
            if time.monotonic() >= deadline:
                raise TimedOut(f"fal was not done after {self._poll_timeout_s:.0f}s")
            await asyncio.sleep(self._poll_interval_s)

    async def _get(
        self, client: httpx.AsyncClient, url: str, params: dict[str, str] | None = None
    ) -> dict[str, Any]:
        send = partial(client.get, url, headers=self._auth(), params=params)
        return (await read(send, "fal", _error, self._backoff_s)).json()

    async def _cancel(self, client: httpx.AsyncClient, url: str) -> None:
        try:
            async with asyncio.timeout(CANCEL_TIMEOUT_S):
                await client.put(f"{url}/cancel", headers=self._auth())
        except (httpx.HTTPError, TimeoutError) as exc:
            log.warning("could not cancel a fal request: %s", reason(exc))

    async def _file(
        self, client: httpx.AsyncClient, request: GenerationRequest, result: dict[str, Any]
    ) -> GenerationResult:
        video = isinstance(request.params, VideoParams)
        try:
            url = result["video"]["url"] if video else result["images"][0]["url"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("fal returned no file") from exc
        data = await _download(client, url, self._backoff_s)
        if video:
            duration, width, height = mp4_info(data)
            return GenerationResult(
                kind=MediaKind.video,
                data=data,
                mime="video/mp4",
                ext="mp4",
                width=width,
                height=height,
                duration_s=duration,
            )
        mime, ext, width, height = sniff_image(data)
        return GenerationResult(
            kind=MediaKind.image, data=data, mime=mime, ext=ext, width=width, height=height
        )

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Key {self._api_key}"}


async def _download(client: httpx.AsyncClient, url: str, backoff_s: float) -> bytes:
    # A public result URL: no key goes with it. The result is paid for, so a
    # failed download is tried again (rule 5).
    if not url.startswith("https://"):
        raise ProviderError("fal returned a file address that isn't https")
    return await download(client, url, MAX_RESULT_BYTES, backoff_s)


def _same_request(sent: dict[str, Any], listed: Any) -> bool:
    """Whether a history entry's input is what was sent. Files are compared by
    number: fal may list them under other addresses."""
    if not isinstance(listed, dict):
        return False
    for key, value in sent.items():
        other = listed.get(key)
        if isinstance(value, list):
            if not isinstance(other, list) or len(other) != len(value):
                return False
        elif other != value:
            return False
    return True


def _error(response: httpx.Response) -> str:
    try:
        detail = response.json()["detail"]
        if isinstance(detail, list):
            detail = "; ".join(str(d.get("msg", d)) for d in detail)
        return f"fal {response.status_code}: {str(detail)[:300]}"
    except (ValueError, KeyError, TypeError, AttributeError):
        return f"fal {response.status_code}: {response.text[:300] or response.reason_phrase}"
