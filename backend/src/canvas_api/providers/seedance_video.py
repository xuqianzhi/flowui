"""Seedance 2.0 video on Volcengine Ark.

Submit a task, poll it, download the video. Mirrors seedance-ui's client:

- Images go inline as base64 data URLs (max 10 MiB each) as
  ``reference_image``. Videos go as ``reference_video`` by web link, which Ark
  downloads (it takes no inline video), so they need storage with public links.
- The prompt names them 图片1, 图片2 ... and 视频1 ... (numbered per kind, in
  reference order); ``@{node}`` mentions are rewritten to those labels.
- Reference images are shrunk to JPEG (long edge <= 1024 px, quality 80)
  before sending, as for every provider (``RefFile.load``), and padded to an
  aspect ratio Ark takes (0.4 to 2.5). They go inline with the create request,
  and from outside China the route to Beijing can run at a few KB/s, so a
  request of a couple of MB takes minutes to upload. 1024 px is still well
  above what a 480p or 720p video draws from a reference, and keeps Ark's
  300 px minimum side at any ratio in that range. The node's own file stays
  full size.
- One Ark request may take up to SEEDANCE_HTTP_TIMEOUT (900 s by default,
  as in seedance-ui), to allow for that slow upload.
- Not paying twice (seeds, which requests may be retried, finding a task
  whose create answer was lost, cancelling) follows billing_safety.py (and
  ark_safety.py), which also lists the app's other guards.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from functools import partial
from typing import Any

import httpx

from ..contract import MediaKind, VideoParams
from .ark_safety import (
    TASKS_PATH,
    cancel_if_queued,
    find_created,
    identity,
    pick_seed,
)
from .base import (
    SHUTDOWN,
    GenerationRequest,
    GenerationResult,
    ProviderError,
    RefFile,
    label_mentions,
)
from .billing_safety import GaveUp, MaybeCreated, TimedOut, download, read, send_once
from .media import mp4_info

log = logging.getLogger(__name__)

MAX_IMAGES = 9
MAX_VIDEOS = 3
MAX_INLINE_BYTES = 10 * 1024 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024


class SeedanceVideoGenerator:
    # The worker may hand an interrupted job's task id back via resume_task_id.
    resumable = True

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        poll_interval_s: float = 10,
        poll_timeout_s: float = 1800,
        http_timeout_s: float = 900,
        transport: httpx.AsyncBaseTransport | None = None,
        backoff_s: float = 2,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._poll_interval_s = poll_interval_s
        self._poll_timeout_s = poll_timeout_s
        self._timeout = httpx.Timeout(http_timeout_s, connect=15)
        self._transport = transport
        self._backoff_s = backoff_s

    async def run(self, request: GenerationRequest) -> GenerationResult:
        if not self._api_key:
            raise ProviderError("ARK_API_KEY is not set on the backend")
        params = request.params
        if not isinstance(params, VideoParams):
            raise ProviderError(f"expected video params, got {params.kind}")

        async with httpx.AsyncClient(
            timeout=self._timeout, transport=self._transport
        ) as client:
            task_id = request.resume_task_id
            if task_id is None and request.resume_seed is not None:
                # The backend stopped while sending this request: Ark may have
                # made the task. Look for it rather than sending it again.
                task_id = await self._find_after_restart(client, request, params)
            if task_id is None:
                seed = pick_seed(params)
                # Saved before sending, so a restart mid-send can find it.
                if request.on_sending:
                    request.on_sending(seed, time.time())
                # Encoding references (JPEG, base64) is CPU work: off the loop.
                body = await asyncio.to_thread(self._body, request, params, seed)
                task_id = await self._submit(client, body, params)
            if task_id != request.resume_task_id and request.on_submitted:
                request.on_submitted(task_id)
            try:
                url = await self._wait(client, task_id)
            except (asyncio.CancelledError, GaveUp) as exc:
                # Stop paying for it if it has not started; a running task
                # cannot be stopped on Ark's side.
                if SHUTDOWN not in exc.args:
                    await asyncio.shield(
                        cancel_if_queued(partial(self._request, client), task_id)
                    )
                raise
            data = await self._download(client, url)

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

    # --- request body ----------------------------------------------------------

    def _body(
        self, request: GenerationRequest, params: VideoParams, seed: int
    ) -> dict[str, Any]:
        images = [f for f in request.files if f.kind == MediaKind.image]
        videos = [f for f in request.files if f.kind == MediaKind.video]
        if len(images) > MAX_IMAGES:
            raise ProviderError(f"Seedance takes at most {MAX_IMAGES} reference images")
        if len(videos) > MAX_VIDEOS:
            raise ProviderError(f"Seedance takes at most {MAX_VIDEOS} reference videos")

        prompt = label_mentions(request.prompt, images, lambda n: f"图片{n}")
        prompt = label_mentions(prompt, videos, lambda n: f"视频{n}")
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        content += [_image_block(f) for f in images]
        content += [_video_block(f) for f in videos]

        body: dict[str, Any] = {
            "model": self._model,
            "content": content,
            "resolution": params.resolution,
            "ratio": params.ratio,
            "duration": params.duration_s,
            "generate_audio": params.generate_audio,
            # Explicitly off, so a server-side default can't turn it on.
            "watermark": False,
        }
        # Always set, so a task whose create answer was lost can be found.
        body["seed"] = seed
        return body

    # --- Ark calls -------------------------------------------------------------

    async def _submit(
        self, client: httpx.AsyncClient, body: dict[str, Any], params: VideoParams
    ) -> str:
        log.info(
            "creating a Seedance task: %.2f MB request", len(json.dumps(body)) / 1024 / 1024
        )
        started = time.time()
        try:
            task = await self._request(client, "POST", TASKS_PATH, json=body)
        except MaybeCreated as exc:
            found = await find_created(
                partial(self._request, client),
                self._model,
                identity(params, body["seed"]),
                started,
            )
            if found:
                log.info("recovered Seedance task %s after a lost create answer", found)
                return found
            size_mb = len(json.dumps(body)) / 1024 / 1024
            raise ProviderError(
                f"{exc} while sending the request ({size_mb:.1f} MB). Ark has no new task, "
                "so generating again is safe. If this keeps happening, your upload "
                "speed to Ark (Beijing) is too slow for this many or this large inputs."
            ) from exc
        task_id = task.get("id") or task.get("task_id")
        if not task_id:
            raise ProviderError("Seedance did not return a task id")
        return str(task_id)

    async def _find_after_restart(
        self, client: httpx.AsyncClient, request: GenerationRequest, params: VideoParams
    ) -> str:
        """The task a request cut off by a restart made; fails (safely) if none."""
        assert request.resume_seed is not None
        found = await find_created(
            partial(self._request, client),
            self._model,
            identity(params, request.resume_seed),
            request.resume_since or 0,
        )
        if found is None:
            raise ProviderError(
                "The backend restarted while sending this request to Seedance, and Ark "
                "has no task for it, so nothing was charged: generating again is safe."
            )
        log.info("recovered Seedance task %s after a restart mid-send", found)
        return found

    async def _status(self, client: httpx.AsyncClient, task_id: str) -> dict[str, Any]:
        return await self._request(client, "GET", f"{TASKS_PATH}/{task_id}")

    async def _wait(self, client: httpx.AsyncClient, task_id: str) -> str:
        deadline = time.monotonic() + self._poll_timeout_s
        while True:
            try:
                task = await self._status(client, task_id)
            except ProviderError as exc:
                raise GaveUp(str(exc)) from exc
            status = str(task.get("status") or "unknown").lower()
            if status == "succeeded":
                url = _video_url(task)
                if not url:
                    raise ProviderError(f"Seedance task {task_id} succeeded without a video")
                return url
            if status in ("failed", "cancelled", "canceled", "expired"):
                error = task.get("error") or {}
                detail = error.get("message") if isinstance(error, dict) else str(error)
                raise ProviderError(f"Seedance task {status}: {detail or 'no detail given'}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimedOut(
                    f"Seedance task {task_id} still {status} after "
                    f"{self._poll_timeout_s:.0f}s; it may still finish on Ark"
                )
            await asyncio.sleep(min(self._poll_interval_s, remaining))

    async def _download(self, client: httpx.AsyncClient, url: str) -> bytes:
        # A pre-signed storage URL: no Ark credentials go with it.
        return await download(
            client,
            url,
            MAX_VIDEO_BYTES,
            self._backoff_s,
            timeout=httpx.Timeout(600, connect=15),
        )

    async def _request(
        self, client: httpx.AsyncClient, method: str, path: str, json: Any = None
    ) -> Any:
        send = partial(
            client.request,
            method,
            f"{self._base_url}{path}",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json=json,
        )
        # A create is sent once (billing_safety.py rule 1); reading and
        # canceling are free, and retried.
        call = send_once if method == "POST" else read
        response = await call(send, "Seedance", _error_message, self._backoff_s)
        return response.json() if response.content else {}


def _image_block(ref: RefFile) -> dict[str, Any]:
    payload = ref.load(pad=True)
    if len(payload.data) > MAX_INLINE_BYTES:
        raise ProviderError(
            f"a reference image is {len(payload.data) / 1024 / 1024:.1f} MiB; "
            f"Seedance accepts at most {MAX_INLINE_BYTES // 1024 // 1024} MiB inline"
        )
    return _block("image_url", "reference_image", payload.data_url())


def _video_block(ref: RefFile) -> dict[str, Any]:
    url = ref.url() if ref.url else None
    if not url:
        raise ProviderError(
            "Seedance Beijing needs a web link to a reference video, which this "
            "server's storage can't make. Choose Seedance 2.0 instead."
        )
    return _block("video_url", "reference_video", url)


def _block(key: str, role: str, url: str) -> dict[str, Any]:
    return {"type": key, key: {"url": url}, "role": role}


def _video_url(task: dict[str, Any]) -> str | None:
    """Tolerate `content` being an object or a list of parts."""
    content = task.get("content") or task
    parts = content if isinstance(content, list) else [content]
    for part in parts:
        if not isinstance(part, dict):
            continue
        url = part.get("video_url") or part.get("url")
        if isinstance(url, dict):
            url = url.get("url")
        if isinstance(url, str) and url:
            return url
    return None


def _error_message(response: httpx.Response) -> str:
    try:
        error = response.json()["error"]
        code, message = error.get("code", ""), error.get("message", "")
        return f"Seedance {response.status_code} {code}: {message}".strip()
    except (ValueError, KeyError, TypeError, AttributeError):
        text = response.text[:300] or response.reason_phrase
        return f"Seedance {response.status_code}: {text}"
