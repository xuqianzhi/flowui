"""The fal adapter against a fake queue: what each model is sent, and the
rules that keep one click from being billed twice."""

from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path

import httpx
import pytest
from PIL import Image

from canvas_api.contract import ImageParams, MediaKind, Operation, VideoParams
from canvas_api.providers.base import SHUTDOWN, GenerationRequest, ProviderError, RefFile
from canvas_api.providers.fal import FalGenerator, build_call

from .conftest import PNG

REQUEST_URL = "https://queue.fal.run/owner/app/requests/r1"
VIDEO = (
    Path(__file__).resolve().parents[1] / "src/canvas_api/providers/fake_assets/landscape.mp4"
).read_bytes()


def ref(node: str, kind: str = "image") -> RefFile:
    data, mime = (PNG, "image/png") if kind == "image" else (VIDEO, "video/mp4")
    return RefFile(node, MediaKind(kind), mime, f"{node}.bin", lambda: data)


def image_request(model: str, files=(), **extra) -> GenerationRequest:
    return GenerationRequest(
        operation=Operation.image_generate,
        prompt="@{nod_a} on a table" if files else "a mug",
        params=ImageParams(model=model, size="1536x1024"),
        files=list(files),
        **extra,
    )


def video_request(model: str, files=(), **extra) -> GenerationRequest:
    return GenerationRequest(
        operation=Operation.video_generate,
        prompt="@{nod_a} spins" if files else "a mug spins",
        params=VideoParams(model=model, resolution="720p", ratio="16:9", duration_s=8),
        files=list(files),
        **extra,
    )


@pytest.mark.parametrize(
    ("model", "files", "endpoint"),
    [
        ("flux-2-flash", [], "fal-ai/flux-2/flash"),
        ("flux-2-flash", ["a"], "fal-ai/flux-2/flash/edit"),
        ("seedream-4.5", ["a"], "fal-ai/bytedance/seedream/v4.5/edit"),
        ("nano-banana-pro", [], "fal-ai/nano-banana-pro"),
    ],
)
def test_image_calls(model, files, endpoint):
    call = build_call(image_request(model, [ref("nod_a") for _ in files]))
    assert call.endpoint == endpoint
    assert call.body["prompt"] == ("image 1 on a table" if files else "a mug")
    if files:
        assert call.body["image_urls"][0].startswith("data:image/")


@pytest.mark.parametrize(
    ("model", "endpoint", "label", "images_key", "duration"),
    [
        (
            "seedance-2.0",
            "bytedance/seedance-2.0/us/reference-to-video",
            "@Image1",
            "image_urls",
            "8",
        ),
        (
            "seedance-2.5",
            "bytedance/seedance-2.5/us/reference-to-video",
            "@Image1",
            "image_urls",
            "8",
        ),
        (
            "wan-3.0",
            "alibaba/wan-3.0/reference-to-video",
            "Image 1",
            "reference_image_urls",
            8,
        ),
        ("veo-3.1", "fal-ai/veo3.1/reference-to-video", "Image 1", "image_urls", "8s"),
        (
            "magi-2",
            "sand-ai/magi-2/reference-to-video",
            "Image 1",
            "reference_image_urls",
            8,
        ),
    ],
)
def test_video_calls(model, endpoint, label, images_key, duration):
    call = build_call(video_request(model, [ref("nod_a")], end_user="abc"))
    assert call.endpoint == endpoint
    assert call.body["prompt"] == f"{label} spins"
    assert call.body["duration"] == duration
    assert len(call.body[images_key]) == 1
    # Only ByteDance's endpoints take an end user.
    assert ("end_user_id" in call.body) == endpoint.startswith("bytedance/")


class Queue:
    """A fake fal: scripted answers to the submit, then a finished result."""

    def __init__(self, *submits, status=None, history=()) -> None:
        self.history = list(history)
        self.headers: httpx.Headers | None = None
        self.submits = list(submits) or [
            httpx.Response(200, json={"response_url": REQUEST_URL})
        ]
        self.status = status or {"status": "COMPLETED"}
        self.seen: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.seen.append((request.method, url))
        if request.url.host == "api.fal.ai":
            return httpx.Response(200, json={"items": self.history, "has_more": False})
        if request.method == "PUT":
            return httpx.Response(200, json={"status": "OK"})
        if request.method == "POST":
            self.headers = request.headers
            answer = self.submits.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        if url.endswith("/status"):
            return httpx.Response(200, json=self.status)
        if url == REQUEST_URL:
            return httpx.Response(200, json={"video": {"url": "https://files.example/v.mp4"}})
        assert "Authorization" not in request.headers  # downloads carry no key
        return httpx.Response(200, content=VIDEO)

    def posts(self) -> int:
        return sum(method == "POST" for method, _ in self.seen)


def run(queue: Queue, request: GenerationRequest, poll_timeout_s: float = 60):
    generator = FalGenerator(
        "key",
        poll_interval_s=0,
        poll_timeout_s=poll_timeout_s,
        transport=httpx.MockTransport(queue),
        backoff_s=0,
    )
    return asyncio.run(generator.run(request))


def test_a_video_saves_its_request_before_waiting():
    queue, saved = Queue(), []
    result = run(
        queue,
        video_request(
            "wan-3.0",
            on_sending=lambda seed, at: saved.append("sending"),
            on_submitted=saved.append,
        ),
    )
    assert result.data == VIDEO and result.duration_s
    assert saved == ["sending", REQUEST_URL]


def test_a_saved_request_is_polled_not_sent_again():
    queue = Queue()
    run(queue, video_request("wan-3.0", resume_task_id=REQUEST_URL))
    assert queue.posts() == 0


def test_a_restart_mid_send_does_not_resend():
    queue = Queue()
    with pytest.raises(ProviderError, match="may have run"):
        run(queue, video_request("wan-3.0", resume_seed=0))
    assert queue.posts() == 0


@pytest.mark.parametrize(
    "lost", [httpx.ReadTimeout("slow"), httpx.Response(502, json={"detail": "bad gateway"})]
)
def test_a_lost_submit_is_never_resent(lost):
    queue = Queue(lost)
    with pytest.raises(ProviderError, match="may have run"):
        run(queue, video_request("wan-3.0"))
    assert queue.posts() == 1


def test_a_rate_limit_is_retried():
    queue = Queue(
        httpx.Response(429, json={"detail": "slow down"}),
        httpx.Response(200, json={"response_url": REQUEST_URL}),
    )
    run(queue, video_request("wan-3.0"))
    assert queue.posts() == 2


def test_errors_are_shown():
    with pytest.raises(ProviderError, match="fal 422: bad ratio"):
        run(
            Queue(httpx.Response(422, json={"detail": [{"msg": "bad ratio"}]})),
            video_request("wan-3.0"),
        )
    with pytest.raises(ProviderError, match="fal: content policy"):
        run(
            Queue(status={"status": "COMPLETED", "error": "content policy"}),
            video_request("wan-3.0"),
        )


def test_the_key_only_goes_to_fal():
    queue = Queue()
    with pytest.raises(ProviderError, match="not a fal one"):
        run(queue, video_request("wan-3.0", resume_task_id="https://evil.example/x"))
    assert queue.seen == []


# A request fal has that the app never heard back about.
LOST_URL = "https://queue.fal.run/alibaba/wan-3.0/requests/r1"


def history_of(request: GenerationRequest, **changes) -> list[dict]:
    return [{"request_id": "r1", "json_input": build_call(request).body | changes}]


class Found(Queue):
    def __call__(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == LOST_URL:
            return httpx.Response(200, json={"video": {"url": "https://files.example/v.mp4"}})
        return super().__call__(request)


@pytest.mark.parametrize("restart", [False, True])
def test_a_lost_request_is_found_in_fals_history_and_picked_up(restart):
    request = video_request("wan-3.0")
    queue = Found(httpx.ReadTimeout("slow"), history=history_of(request))
    saved = []
    extra = {"resume_seed": 0} if restart else {}
    result = run(queue, video_request("wan-3.0", on_submitted=saved.append, **extra))
    assert result.data == VIDEO
    assert saved == [LOST_URL]
    assert queue.posts() == (0 if restart else 1)


@pytest.mark.parametrize(
    ("changes", "claimed"), [({"prompt": "something else"}, False), ({}, True)]
)
def test_another_request_is_never_taken_for_the_lost_one(changes, claimed):
    request = video_request("wan-3.0")
    queue = Found(httpx.ReadTimeout("slow"), history=history_of(request, **changes))
    with pytest.raises(ProviderError, match="may have run"):
        run(queue, video_request("wan-3.0", claimed=lambda url: claimed))


def test_fal_is_told_not_to_retry_and_a_slow_request_is_canceled():
    queue = Queue(status={"status": "IN_QUEUE"})
    with pytest.raises(ProviderError, match="not done after"):
        run(queue, video_request("wan-3.0"), poll_timeout_s=0)
    assert queue.headers["x-fal-no-retry"] == "1"
    assert "x-fal-request-start-timeout" in queue.headers
    assert queue.seen[-1] == ("PUT", f"{REQUEST_URL}/cancel")


def test_a_shutdown_leaves_the_request_for_the_next_start():
    queue = Queue(status={"status": "IN_QUEUE"})
    generator = FalGenerator("key", poll_interval_s=0.01, transport=httpx.MockTransport(queue))

    async def waiting_on(request: GenerationRequest) -> None:
        # As the worker does: it waits on the task, and is itself canceled.
        async def consume():
            await asyncio.create_task(generator.run(request))

        consumer = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        consumer.cancel(SHUTDOWN)
        with pytest.raises(asyncio.CancelledError):
            await consumer

    asyncio.run(waiting_on(video_request("wan-3.0")))
    assert "PUT" not in [method for method, _ in queue.seen]


def test_a_request_that_cant_be_followed_is_canceled():
    class Unreadable(Queue):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("/status"):
                return httpx.Response(401, json={"detail": "no"})
            return super().__call__(request)

    queue = Unreadable()
    with pytest.raises(ProviderError, match="fal 401"):
        run(queue, video_request("wan-3.0"))
    assert queue.seen[-1] == ("PUT", f"{REQUEST_URL}/cancel")


@pytest.mark.parametrize("model", ["wan-3.0", "flux-2-flash"])
def test_a_lost_request_that_might_be_someone_elses_is_left(model):
    # Two alike; or files, which are only counted, and no end user to tell by.
    video = model == "wan-3.0"
    request = video_request(model) if video else image_request(model, [ref("nod_a")])
    history = history_of(request)
    if video:
        history = history + [history[0] | {"request_id": "r2"}]
    queue = Queue(httpx.ReadTimeout("slow"), history=history)
    with pytest.raises(ProviderError, match="may have run"):
        run(queue, request)


@pytest.mark.parametrize(
    ("size", "padded"),
    [((900, 300), (900, 360)), ((200, 800), (320, 800)), ((500, 200), (500, 200))],
)
def test_images_for_seedance_are_padded_into_range(size, padded):
    out = io.BytesIO()
    Image.new("RGB", size, (200, 0, 0)).save(out, "PNG")
    picture = RefFile("nod_a", MediaKind.image, "image/png", "a.png", out.getvalue)

    def sent_size(call, key):
        data = base64.b64decode(call.body[key][0].split(",", 1)[1])
        return Image.open(io.BytesIO(data)).size

    seedance = build_call(video_request("seedance-2.0", [picture]))
    assert sent_size(seedance, "image_urls") == padded
    # Other models get the picture's own shape.
    wan = build_call(video_request("wan-3.0", [picture]))
    assert sent_size(wan, "reference_image_urls") == size
    image = build_call(image_request("seedream-4.5", [picture]))
    assert sent_size(image, "image_urls") == size
