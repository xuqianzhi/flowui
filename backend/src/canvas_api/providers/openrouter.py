"""Images and videos from models offered by OpenRouter.

An image comes back on the same connection. A video is a job: submit it, poll
its status, download the file. Reference images go inline as data URIs, shrunk
like every provider's (``RefFile.load``), and padded for Seedance to an aspect
ratio it takes. Seedance needs original Seedream 5.x frames for face checks.
Reference videos go as web links, the only way these models
take them, so storage must be able to make one (``RefFile.url``).

OpenRouter reports what each finished request cost (billing/costs.py).

Not paying twice follows billing_safety.py. OpenRouter's own parts:

- It has no way to look up a request whose answer was lost, nor to cancel a
  video. A lost video says it may have been made; a lost image isn't billed.
- Once a video is accepted, its status URL is saved (``on_submitted``), and a
  restarted server polls it instead of sending again.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import time
from contextlib import nullcontext
from functools import partial
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..billing import costs
from ..catalog import IMAGE_RATIOS, IMAGE_RESOLUTIONS, image_quality
from ..contract import ImageParams, MediaKind, Provider, VideoParams
from ..domain.workflow import image_label
from .base import (
    GenerationRequest,
    GenerationResult,
    ProviderError,
    RefFile,
    label_mentions,
    video_prompt,
)
from .billing_safety import GaveUp, MaybeCreated, TimedOut, download, read, send_once
from .media import mp4_info, sniff_image

log = logging.getLogger(__name__)

API_URL = "https://openrouter.ai/api/v1"
MAX_RESULT_BYTES = 500 * 1024 * 1024
# What a job says (its user is refunded; the log tells us what to check).
MAYBE_MADE = "OpenRouter may have made the video without answering"

# Our model IDs -> OpenRouter's, and the settings an image model always gets.
IMAGE_MODELS: dict[str, tuple[str, dict[str, Any]]] = {
    "flux-2-klein": ("black-forest-labs/flux.2-klein-4b", {"output_format": "png"}),
    "seedream-4.5": ("bytedance-seed/seedream-4.5", {"resolution": "2K"}),
    "seedream-5.0-lite": ("bytedance-seed/seedream-5-0-lite", {"resolution": "2K"}),
    "seedream-5.5": ("bytedance-seed/seedream-5-5", {}),
    "nano-banana-pro": ("google/gemini-3-pro-image", {"resolution": "1K"}),
}
VIDEO_MODELS = {
    "seedance-2.0": "bytedance/seedance-2.0",
    "seedance-2.5": "bytedance/seedance-2.5",
    "wan-3.0": "alibaba/wan-3.0",
    "veo-3.1": "google/veo-3.1",
}
# Takes no "auto" ratio: left out, it follows the image it is given.
_NO_AUTO_RATIO = {"nano-banana-pro"}
# OpenRouter checks original, unmodified outputs from these models for 30 days.
_SEEDANCE_FACE_SOURCES = {"seedream-5.0-lite", "seedream-5.5"}


# --- what each model is sent --------------------------------------------------------


def _reference(kind: str, url: str) -> dict[str, Any]:
    return {"type": kind, kind: {"url": url}}


def _image(ref: RefFile, seedance: bool = False) -> dict[str, Any]:
    original = seedance and ref.source_model in _SEEDANCE_FACE_SOURCES
    return _reference("image_url", ref.load(pad=seedance, original=original).data_url())


def _video(ref: RefFile) -> dict[str, Any]:
    url = ref.url() if ref.url else None
    if not url:
        raise ProviderError(
            "a reference video needs a web link, which this server's storage can't make "
            "(local work: set CANVAS_LINK_BUCKET)"
        )
    return _reference("video_url", url)


def _image_body(request: GenerationRequest, params: ImageParams) -> dict[str, Any]:
    model, settings = IMAGE_MODELS[params.model]
    images = [f for f in request.files if f.kind == MediaKind.image]
    prompt = label_mentions(request.prompt, images, lambda n: image_label(n, request.prompt))
    body: dict[str, Any] = {"model": model, "prompt": prompt, **settings}
    if resolutions := IMAGE_RESOLUTIONS.get(params.model):
        body["resolution"] = resolutions[image_quality(params)]
    if params.size != "auto":
        body["aspect_ratio"] = IMAGE_RATIOS[params.size]
    elif not images:
        body["aspect_ratio"] = "1:1"
    elif params.model not in _NO_AUTO_RATIO:
        body["aspect_ratio"] = "auto"
    if images:
        body["input_references"] = [_image(f) for f in images]
    return body


def _video_body(request: GenerationRequest, params: VideoParams) -> dict[str, Any]:
    images = [f for f in request.files if f.kind == MediaKind.image]
    videos = [f for f in request.files if f.kind == MediaKind.video]
    prompt = video_prompt(request.prompt, request.files, Provider.openrouter)
    body: dict[str, Any] = {
        "model": VIDEO_MODELS[params.model],
        "prompt": prompt,
        "resolution": params.resolution,
        "aspect_ratio": params.ratio,
        "duration": params.duration_s,
        "generate_audio": params.generate_audio,
    }
    if params.seed is not None:
        body["seed"] = params.seed
    # Seedance refuses an image outside 0.4 to 2.5.
    seedance = params.model.startswith("seedance")
    if references := [_image(f, seedance) for f in images] + [_video(f) for f in videos]:
        body["input_references"] = references
    return body


def build_body(request: GenerationRequest) -> dict[str, Any]:
    """What is sent for a request (blocking: encodes and links the files)."""
    params = request.params
    if isinstance(params, ImageParams) and params.model in IMAGE_MODELS:
        body = _image_body(request, params)
    elif isinstance(params, VideoParams) and params.model in VIDEO_MODELS:
        body = _video_body(request, params)
    else:
        raise ProviderError(f"OpenRouter has no model {params.model!r} for this kind of node")
    if request.end_user:
        body["user"] = request.end_user
    return body


def _encode(request: GenerationRequest) -> bytes:
    """Its body as sent (blocking, and megabytes long with reference images)."""
    body = build_body(request)
    # Escape Unicode so a non-ASCII prompt doesn't widen every base64 character.
    data = json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    log.info("sending %s: %.2f MB", body["model"], len(data) / 1024 / 1024)
    return data


# --- the API ------------------------------------------------------------------------


class OpenRouterGenerator:
    """Runs image and video jobs. A video's status URL is its task id."""

    # The worker may hand a saved status URL back via resume_task_id.
    resumable = True

    def __init__(
        self,
        api_key: str,
        *,
        poll_interval_s: float = 10,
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
        self._original_upload = asyncio.Lock()

    async def run(self, request: GenerationRequest) -> GenerationResult:
        if not self._api_key:
            raise ProviderError("OPEN_ROUTER_KEY is not set on the backend")
        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            if isinstance(request.params, VideoParams):
                return await self._run_video(client, request)
            return await self._run_image(client, request)

    async def _run_image(
        self, client: httpx.AsyncClient, request: GenerationRequest
    ) -> GenerationResult:
        body = await asyncio.to_thread(_encode, request)
        answer = await self._post(client, "images", body)
        _report_cost(answer)
        try:
            data = base64.b64decode(answer["data"][0]["b64_json"], validate=True)
        except (KeyError, IndexError, TypeError, binascii.Error) as exc:
            raise ProviderError("OpenRouter returned no image") from exc
        mime, ext, width, height = sniff_image(data)
        return GenerationResult(
            kind=MediaKind.image, data=data, mime=mime, ext=ext, width=width, height=height
        )

    async def _run_video(
        self, client: httpx.AsyncClient, request: GenerationRequest
    ) -> GenerationResult:
        url = request.resume_task_id
        if url is None:
            if request.resume_seed is not None:  # stopped while sending it (rule 3)
                raise _lost("the server restarted while sending it")
            # Limit the large buffers to one original-frame upload per worker pool.
            original = request.params.model.startswith("seedance") and any(
                f.source_model in _SEEDANCE_FACE_SOURCES for f in request.files
            )
            async with self._original_upload if original else nullcontext():
                body = await asyncio.to_thread(_encode, request)
                if request.on_sending:
                    request.on_sending(request.params.seed or 0, time.time())
                url = await self._submit(client, body)
                del body
            if request.on_submitted:
                request.on_submitted(url)
        try:
            job = await self._wait(client, url)
        except GaveUp:
            log.warning("gave up on a video that may still be billed: %s", url)
            raise
        _report_cost(job)
        data = await self._download(client, job)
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

    async def _submit(self, client: httpx.AsyncClient, body: bytes) -> str:
        """Send a video request; its status URL."""
        try:
            answer = await self._post(client, "videos", body)
            if _is_ours(url := str(answer.get("polling_url") or "")):
                return url
            raise MaybeCreated("OpenRouter gave no status URL")
        except MaybeCreated as exc:
            raise _lost(str(exc)) from exc

    async def _wait(self, client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        # A saved URL comes from the database: the key goes to OpenRouter only.
        if not _is_ours(url):
            raise ProviderError("this job's saved request is not an OpenRouter one")
        deadline = time.monotonic() + self._poll_timeout_s
        while True:
            send = partial(client.get, url, headers=self._auth())
            try:
                job = _json(await read(send, "OpenRouter", _error, self._backoff_s))
            except ProviderError as exc:
                raise GaveUp(str(exc)) from exc
            status = job.get("status")
            if status == "completed":
                return job
            if status in ("failed", "cancelled", "expired"):
                raise ProviderError(f"OpenRouter: {job.get('error') or f'the video {status}'}")
            if time.monotonic() >= deadline:
                raise TimedOut(f"OpenRouter was not done after {self._poll_timeout_s:.0f}s")
            await asyncio.sleep(self._poll_interval_s)

    async def _download(self, client: httpx.AsyncClient, job: dict[str, Any]) -> bytes:
        """The finished video: from the signed link (no key needed), or if there
        is none or it fails, from the API."""
        links = [(u, {}) for u in (job.get("urls") or [])[:1]]
        links += [(u, self._auth()) for u in (job.get("unsigned_urls") or [])[:1]]
        failed = ProviderError("OpenRouter returned no video")
        for url, headers in links:
            if not _is_ours(url):
                continue
            try:
                return await download(
                    client, url, MAX_RESULT_BYTES, self._backoff_s, headers=headers
                )
            except ProviderError as exc:
                failed = exc
        raise failed

    async def _post(self, client: httpx.AsyncClient, path: str, body: bytes) -> dict[str, Any]:
        """A paid request, sent once (rule 1)."""
        headers = {**self._auth(), "Content-Type": "application/json"}
        send = partial(client.post, f"{API_URL}/{path}", headers=headers, content=body)
        return _json(await send_once(send, "OpenRouter", _error, self._backoff_s))

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}


def _lost(why: str) -> ProviderError:
    log.warning("check OpenRouter's activity page: a video may be billed (%s)", why)
    return ProviderError(f"{why}. {MAYBE_MADE}")


def _is_ours(url: str) -> bool:
    """Whether a URL is OpenRouter's own (a job may live on a regional host)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (
        host == "openrouter.ai" or host.endswith(".openrouter.ai")
    )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise MaybeCreated("OpenRouter's answer could not be read")
    return answer


def _report_cost(answer: dict[str, Any]) -> None:
    costs.report_usd((answer.get("usage") or {}).get("cost"))


def _error(response: httpx.Response) -> str:
    try:
        error = response.json()["error"]
        message = str(error["message"])
        # What the model's maker said, when OpenRouter only passes it on.
        if raw := (error.get("metadata") or {}).get("raw"):
            message = f"{message}: {raw}"
    except (ValueError, KeyError, TypeError, AttributeError):
        message = response.text or response.reason_phrase
    return f"OpenRouter {response.status_code}: {message[:300]}"
