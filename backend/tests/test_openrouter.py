"""The OpenRouter adapter against a fake API: what each model is sent, and the
rules that keep one click from being billed twice."""

from __future__ import annotations

import asyncio
import base64
import io
import json
from dataclasses import replace

import httpx
import pytest
from PIL import Image

from canvas_api.billing import costs
from canvas_api.catalog import MODELS, Catalog
from canvas_api.contract import ImageParams, MediaKind, Operation, Provider, VideoParams
from canvas_api.providers.base import GenerationRequest, ProviderError, RefFile
from canvas_api.providers.openrouter import (
    IMAGE_MODELS,
    VIDEO_MODELS,
    OpenRouterGenerator,
    build_body,
)

from .conftest import PNG
from .helpers import VIDEO

API = "https://openrouter.ai/api/v1"
JOB = f"{API}/videos/gen-vid-1"
CONTENT = f"{JOB}/content?index=0"
SIGNED = f"{API}/videos/media/token"
LINK = "https://storage.example/v.mp4"


def ref(node: str, kind: str = "image", link: str | None = LINK) -> RefFile:
    data, mime = (PNG, "image/png") if kind == "image" else (VIDEO, "video/mp4")
    return RefFile(node, MediaKind(kind), mime, f"{node}.bin", lambda: data, lambda: link)


def image_request(model: str, files=(), size="1536x1024", **extra) -> GenerationRequest:
    return GenerationRequest(
        operation=Operation.image_generate,
        prompt="@{nod_a} on a table" if files else "a mug",
        params=ImageParams(model=model, size=size),
        files=list(files),
        **extra,
    )


def video_request(model="wan-3.0", files=(), prompt="a mug spins", **extra):
    return GenerationRequest(
        operation=Operation.video_generate,
        prompt=prompt,
        params=VideoParams(model=model, resolution="720p", ratio="16:9", duration_s=8),
        files=list(files),
        **extra,
    )


# --- what each model is sent ------------------------------------------------------


def test_every_openrouter_model_can_be_sent():
    offered = {m.id for m in MODELS if m.provider == Provider.openrouter}
    assert offered == set(IMAGE_MODELS) | set(VIDEO_MODELS)


@pytest.mark.parametrize(
    ("model", "sent_as", "extra", "auto"),
    [
        ("flux-2-klein", "black-forest-labs/flux.2-klein-4b", {"output_format": "png"}, "auto"),
        ("seedream-4.5", "bytedance-seed/seedream-4.5", {"resolution": "2K"}, "auto"),
        ("seedream-5.0-lite", "bytedance-seed/seedream-5-0-lite", {"resolution": "2K"}, "auto"),
        ("seedream-5.5", "bytedance-seed/seedream-5-5", {"resolution": "1.5K"}, "auto"),
        ("nano-banana-pro", "google/gemini-3-pro-image", {"resolution": "1K"}, None),
    ],
)
def test_image_bodies(model, sent_as, extra, auto):
    assert build_body(image_request(model)) == {
        "model": sent_as,
        "prompt": "a mug",
        "aspect_ratio": "3:2",
        **extra,
    }
    assert build_body(image_request(model, size="auto"))["aspect_ratio"] == "1:1"
    edit = build_body(image_request(model, [ref("nod_a")], size="auto", end_user="abc"))
    assert edit["prompt"] == "image 1 on a table"
    assert edit.get("aspect_ratio") == auto
    assert edit["user"] == "abc"
    [reference] = edit["input_references"]
    assert reference["image_url"]["url"].startswith("data:image/")


@pytest.mark.parametrize(
    ("quality", "resolution", "credits"),
    [("auto", "1.5K", 5), ("low", "1K", 3), ("medium", "1.5K", 5), ("high", "2K", 10)],
)
def test_seedream_resolution_and_input_pricing(quality, resolution, credits):
    model = Catalog().get(MediaKind.image, "seedream-5.5")
    params = ImageParams(model=model.id, quality=quality)
    request = replace(image_request(model.id, [ref("nod_a")]), params=params)
    assert build_body(request)["resolution"] == resolution
    assert model.price(params) == credits
    assert model.price(params, input_images=2) == credits + 2


def test_seedream_lite_has_no_input_charge():
    lite = Catalog().get(MediaKind.image, "seedream-5.0-lite")
    assert lite.price(ImageParams(model=lite.id), input_images=2) == 5


@pytest.fixture(scope="module")
def large_png():
    out = io.BytesIO()
    Image.new("RGB", (1050, 700)).save(out, "PNG")
    return replace(ref("nod_a"), read=out.getvalue)


@pytest.mark.parametrize("source", ["seedream-5.0-lite", "seedream-5.5"])
@pytest.mark.parametrize("video", ["seedance-2.0", "seedance-2.5"])
def test_seedance_only_preserves_eligible_originals(large_png, source, video):
    original = replace(large_png, source_model=source)
    other = replace(original, node_id="nod_b", source_model="seedream-4.5")
    first, second = build_body(video_request(video, [original, other]))["input_references"]
    assert (
        first["image_url"]["url"]
        == "data:image/png;base64," + base64.b64encode(original.read()).decode()
    )
    assert second["image_url"]["url"].startswith("data:image/jpeg;")


def test_non_seedance_requests_still_shrink_images(large_png):
    original = replace(large_png, source_model="seedream-5.5")
    for request in [
        video_request("wan-3.0", [original]),
        image_request("seedream-5.5", [original]),
    ]:
        [image] = build_body(request)["input_references"]
        assert image["image_url"]["url"].startswith("data:image/jpeg;")


def test_a_video_body():
    files = [ref("nod_v", "video"), ref("nod_a")]
    body = build_body(video_request("seedance-2.5", files, "@{nod_a} walks like @{nod_v}"))
    images_then_videos = body.pop("input_references")
    assert body == {
        "model": "bytedance/seedance-2.5",
        "prompt": "image 1 walks like video 1",
        "resolution": "720p",
        "aspect_ratio": "16:9",
        "duration": 8,
        "generate_audio": True,
    }
    assert [r["type"] for r in images_then_videos] == ["image_url", "video_url"]
    assert images_then_videos[1]["video_url"]["url"] == LINK
    chinese = build_body(video_request("wan-3.0", files, "@{nod_a}模仿@{nod_v}"))
    assert chinese["prompt"] == "图片1模仿视频1"


def test_a_reference_video_needs_a_web_link():
    with pytest.raises(ProviderError, match="web link"):
        build_body(video_request(files=[ref("nod_v", "video", link=None)]))


@pytest.mark.parametrize(("model", "size"), [("seedance-2.0", (900, 360)), ("wan-3.0", None)])
def test_only_images_for_seedance_are_padded_into_range(model, size):
    out = io.BytesIO()
    Image.new("RGB", (900, 300), (200, 0, 0)).save(out, "PNG")
    picture = RefFile("nod_a", MediaKind.image, "image/png", "a.png", out.getvalue)
    [reference] = build_body(video_request(model, [picture]))["input_references"]
    data = base64.b64decode(reference["image_url"]["url"].split(",", 1)[1])
    assert Image.open(io.BytesIO(data)).size == (size or (900, 300))


# --- the API ------------------------------------------------------------------------


class Api:
    """A fake OpenRouter: scripted answers to the paid request, then a job."""

    def __init__(self, *answers, job=None, broken=()) -> None:
        self.answers = list(answers) or [
            httpx.Response(202, json={"id": "gen-vid-1", "polling_url": JOB})
        ]
        self.job = job or {
            "status": "completed",
            "urls": [SIGNED],
            "unsigned_urls": [CONTENT],
            "usage": {"cost": 0.8},
        }
        self.broken = broken
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        url = str(request.url)
        if request.method == "POST":
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        if url in self.broken:
            return httpx.Response(410)
        if url == JOB:
            return httpx.Response(200, json=self.job)
        # A signed link is enough by itself: no key goes with it.
        assert ("authorization" in request.headers) == (url == CONTENT)
        return httpx.Response(200, content=VIDEO)

    def posts(self) -> int:
        return sum(r.method == "POST" for r in self.seen)


def run(api: Api, request: GenerationRequest, poll_timeout_s: float = 60):
    generator = OpenRouterGenerator(
        "key",
        poll_interval_s=0,
        poll_timeout_s=poll_timeout_s,
        transport=httpx.MockTransport(api),
        backoff_s=0,
    )
    return asyncio.run(generator.run(request))


def test_an_image_and_its_cost():
    answer = {
        "data": [{"b64_json": base64.b64encode(PNG).decode()}],
        "usage": {"cost": 0.014},
    }
    api = Api(httpx.Response(200, json=answer))
    with costs.measure() as usage:
        result = run(api, image_request("flux-2-klein"))
    assert (result.data, result.ext, usage.usd) == (PNG, "png", 0.014)
    assert str(api.seen[0].url) == f"{API}/images"


def test_a_video_saves_its_request_before_waiting():
    api, saved = Api(), []
    request = video_request(
        on_sending=lambda seed, at: saved.append("sending"), on_submitted=saved.append
    )
    with costs.measure() as usage:
        result = run(api, request)
    assert result.data == VIDEO and result.duration_s
    assert saved == ["sending", JOB]
    assert usage.usd == 0.8
    assert json.loads(api.seen[0].content)["model"] == "alibaba/wan-3.0"


def test_a_failed_signed_link_falls_back_to_the_api():
    assert run(Api(broken=[SIGNED]), video_request()).data == VIDEO


def test_a_saved_request_is_polled_not_sent_again():
    api = Api()
    run(api, video_request(resume_task_id=JOB))
    assert api.posts() == 0


def test_a_restart_mid_send_does_not_resend():
    api = Api()
    with pytest.raises(ProviderError, match="may have made"):
        run(api, video_request(resume_seed=0))
    assert api.seen == []


@pytest.mark.parametrize(
    "lost",
    [
        httpx.ReadTimeout("slow"),
        httpx.Response(503, json={"error": {"message": "unknown"}}),
        httpx.Response(202, text="not json"),
        httpx.Response(202, json={"polling_url": "https://evil.example/x"}),
    ],
)
def test_a_lost_submit_is_never_resent(lost):
    api = Api(lost)
    with pytest.raises(ProviderError, match="may have made"):
        run(api, video_request())
    assert api.posts() == 1


def test_a_rate_limit_is_retried():
    api = Api(
        httpx.Response(429, json={"error": {"message": "slow down"}}),
        httpx.Response(202, json={"polling_url": JOB}),
    )
    run(api, video_request())
    assert api.posts() == 2


def test_errors_are_shown():
    error = {"message": "Provider returned error", "metadata": {"raw": "may be a real person"}}
    with pytest.raises(ProviderError, match="400: Provider returned error: may be a real"):
        run(Api(httpx.Response(400, json={"error": error})), video_request())
    with pytest.raises(ProviderError, match="OpenRouter: blocked"):
        run(Api(job={"status": "failed", "error": "blocked"}), video_request())
    with pytest.raises(ProviderError, match="not done after"):
        run(Api(job={"status": "pending"}), video_request(), poll_timeout_s=0)


@pytest.mark.parametrize(
    "url", ["https://evil.example/x", "http://openrouter.ai/x", "https://evilopenrouter.ai/x"]
)
def test_the_key_only_goes_to_openrouter(url):
    api = Api()
    with pytest.raises(ProviderError, match="not an OpenRouter one"):
        run(api, video_request(resume_task_id=url))
    assert api.seen == []
