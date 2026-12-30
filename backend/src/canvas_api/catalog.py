"""The models people can pick: what each takes, who runs it, and what it
costs in credits, before the payer's plan discount (billing/plans.py). For each
cent of the provider's list price a video is about 1.2 credits, or 1.75 on
Seedance (estimated: it is billed by tokens); images and text vary more.
Change them here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .contract import (
    ErrorCode,
    ImageParams,
    MediaKind,
    ModelInfoV2,
    NodeDefaults,
    NodeParams,
    Provider,
    TextParams,
    VideoParams,
)
from .errors import ApiError

# A video input is billed by its length too, usually at this share of the output
# rate.
VIDEO_INPUT_RATE = 0.6

# These models use the saved image quality setting to choose a resolution.
# Keep the picker, the amount charged and the provider request in sync.
IMAGE_RESOLUTIONS = {"seedream-5.5": {"low": "1K", "medium": "1.5K", "high": "2K"}}
IMAGE_RATIOS = {"1024x1024": "1:1", "1536x1024": "3:2", "1024x1536": "2:3"}


@dataclass(frozen=True)
class Model:
    id: str
    kind: MediaKind
    label: str
    provider: Provider
    # Free (no credits) up to a plan's daily allowance.
    free: bool = False
    # Credits a call (text), an image (by quality), or a second of video
    # (by resolution).
    credits: int = 0
    by_quality: dict[str, int] = field(default_factory=dict)
    credits_per_input_image: int = 0
    # New image models require a price-aware client for single and step generation.
    requires_quote: bool = False
    show_image_ratio: bool = False
    by_resolution: dict[str, int] = field(default_factory=dict)
    max_images: int = 10
    max_videos: int = 0
    # What a second of a video input costs, as a share of the output rate.
    video_input_rate: float = VIDEO_INPUT_RATE
    # Video only: allowed ratios and lengths (None: any the app offers).
    ratios: tuple[str, ...] | None = None
    durations: tuple[int, ...] | None = None
    # Video only: whether it takes a white model reference. One that does needs
    # its own prompt in domain/white_model.py.
    white_model: bool = False
    # Offered to admins only; for anyone else it means `public_id`.
    public_id: str = ""

    def fit_duration(self, seconds: int, has_inputs: bool) -> int:
        """The length nearest `seconds` that this video model makes."""
        if not self.durations:
            return seconds
        if self.id == "veo-3.1" and has_inputs:
            return max(self.durations)
        return min(self.durations, key=lambda d: abs(d - seconds))

    def price(self, params: NodeParams, video_input_s: float = 0, input_images: int = 0) -> int:
        if isinstance(params, VideoParams):
            rate = self.by_resolution.get(params.resolution, 0)
            return math.ceil(rate * (params.duration_s + self.video_input_rate * video_input_s))
        if isinstance(params, ImageParams):
            output = self.by_quality[image_quality(params)] if self.by_quality else self.credits
            return output + self.credits_per_input_image * input_images
        return self.credits


def image_quality(params: ImageParams) -> str:
    """ "auto" lets a model pick a dearer level than was priced, so it means
    medium."""
    return "medium" if params.quality == "auto" else params.quality


_GPT_IMAGE = {"low": 8, "medium": 5, "high": 15}

# In the order the picker shows them: the cheapest of each kind first.
MODELS: tuple[Model, ...] = (
    Model("gpt-6-luna", MediaKind.text, "GPT-6 Luna", Provider.openai, free=True, credits=1),
    Model("gpt-6.1-terra", MediaKind.text, "GPT-6.1 Terra", Provider.openai, credits=1),
    Model(
        "flux-2-klein",
        MediaKind.image,
        "FLUX.2 Klein 4B",
        Provider.openrouter,
        free=True,
        credits=2,
        max_images=4,
    ),
    Model("seedream-4.5", MediaKind.image, "Seedream 4.5", Provider.openrouter, credits=5),
    Model(
        "seedream-5.0-lite",
        MediaKind.image,
        "Seedream 5.0 Lite",
        Provider.openrouter,
        credits=5,
        requires_quote=True,
        show_image_ratio=True,
    ),
    Model(
        "seedream-5.5",
        MediaKind.image,
        "Seedream 5.5",
        Provider.openrouter,
        by_quality={"low": 3, "medium": 5, "high": 10},
        credits_per_input_image=1,
        requires_quote=True,
        show_image_ratio=True,
    ),
    Model(
        "gpt-image-2.6-sunburst",
        MediaKind.image,
        "GPT Image 2.6 Sunburst",
        Provider.openai,
        by_quality=_GPT_IMAGE,
    ),
    Model(
        "gpt-image-2.6-flare",
        MediaKind.image,
        "GPT Image 2.6 Flare",
        Provider.openai,
        by_quality=_GPT_IMAGE,
    ),
    Model(
        "nano-banana-pro", MediaKind.image, "Nano Banana Pro", Provider.openrouter, credits=18
    ),
    Model(
        "wan-3.0",
        MediaKind.video,
        "Wan 3.0",
        Provider.openrouter,
        by_resolution={"480p": 6, "720p": 12, "1080p": 25},
        max_images=9,
        max_videos=3,
        video_input_rate=1,  # billed in full
        ratios=("16:9", "4:3", "1:1", "3:4", "9:16"),
    ),
    Model(
        "seedance-2.0",
        MediaKind.video,
        "Seedance 2.0",
        Provider.openrouter,
        by_resolution={"480p": 12, "720p": 26, "1080p": 64},
        max_images=9,
        max_videos=3,
    ),
    # The same model on Volcengine Ark in Beijing.
    Model(
        "seedance-2.0-beijing",
        MediaKind.video,
        "Seedance 2.0 Beijing",
        Provider.seedance,
        by_resolution={"480p": 30},
        max_images=9,
        max_videos=3,
        public_id="seedance-2.0",
    ),
    Model(
        "seedance-2.5",
        MediaKind.video,
        "Seedance 2.5",
        Provider.openrouter,
        by_resolution={"480p": 18, "720p": 40, "1080p": 98},
        max_images=9,
        max_videos=3,
        white_model=True,
    ),
    Model(
        "veo-3.1",
        MediaKind.video,
        "Veo 3.1",
        Provider.openrouter,
        by_resolution={"720p": 49, "1080p": 49},
        max_images=3,
        ratios=("16:9", "9:16"),
        durations=(4, 6, 8),
    ),
)

_BY_ID = {m.id: m for m in MODELS}

# No longer offered: their names for past use. A node still set to one (say
# from a page opened before) means the default.
RETIRED = {"flux-2-flash": "FLUX.2 Flash", "magi-2": "MAGI-2"}


class Catalog:
    """The models this server can run, given the keys it has.

    With an Ark key, admins can also pick Seedance 2.0 Beijing. Without an
    OpenRouter key, Seedance 2.0 itself runs on Volcengine Ark (if its key is
    set); the other OpenRouter models aren't offered."""

    def __init__(self, openai: bool = True, openrouter: bool = True, ark: bool = False) -> None:
        self._providers: dict[str, Provider] = {}
        for model in MODELS:
            if model.provider == Provider.openai and openai:
                self._providers[model.id] = Provider.openai
            elif model.provider == Provider.openrouter and openrouter:
                self._providers[model.id] = Provider.openrouter
        if ark:
            self._providers["seedance-2.0-beijing"] = Provider.seedance
            if not openrouter:
                self._providers["seedance-2.0"] = Provider.seedance

    def label(self, model_id: str) -> str:
        model = _BY_ID.get(model_id)
        return model.label if model else RETIRED.get(model_id, model_id)

    def models(self) -> list[Model]:
        return [m for m in MODELS if m.id in self._providers]

    def inherited_model(self, model: str, allowed: frozenset[str] | None) -> str:
        """Keep a preferred model only while the server and owner's plan offer it."""
        if model not in self._providers or (allowed is not None and model not in allowed):
            return ""
        return model

    def collection_defaults(self, allowed: frozenset[str] | None = None) -> NodeDefaults:
        """Start new collections with these models. An unavailable choice stays
        blank so the owner's plan and the server can pick a usable default."""
        defaults = NodeDefaults()
        for settings, model in (
            (defaults.text, "gpt-6-luna"),
            (defaults.image, "gpt-image-2.6-sunburst"),
            (defaults.video, "seedance-2.0"),
        ):
            settings.model = self.inherited_model(model, allowed)
        return defaults

    def default(self, kind: MediaKind, allowed: frozenset[str] | None = None) -> Model:
        """The model of a node that names none: the usual one, or for a plan
        without it (`allowed`: its models), the first of those that fits."""
        preferred = {
            MediaKind.text: ("gpt-6-luna",),
            MediaKind.image: ("flux-2-klein", "gpt-image-2.6-sunburst"),
            MediaKind.video: ("seedance-2.0",),
        }[kind]
        usual = [m for m in preferred if m in self._providers]
        # No key for any: name the last, so the provider says which is missing.
        model = _BY_ID[usual[0] if usual else preferred[-1]]
        if allowed is None or model.id in allowed:
            return model
        # None of the plan's is offered: the usual one, which it then refuses.
        return next((m for m in self.models() if m.kind == kind and m.id in allowed), model)

    def get(
        self, kind: MediaKind, model_id: str, allowed: frozenset[str] | None = None
    ) -> Model:
        """The named model of this kind ("" or a retired one: ``default``), or
        422."""
        if not model_id or model_id in RETIRED:
            return self.default(kind, allowed)
        model = _BY_ID.get(model_id)
        if model is None or model.kind != kind or model_id not in self._providers:
            raise ApiError(
                422,
                ErrorCode.validation_error,
                f"{model_id!r} is not an available {kind.value} model",
                {"model": model_id},
            )
        return model

    def allowed(self, models: frozenset[str] | None) -> frozenset[str] | None:
        """A plan's model IDs, with the admin-only ones that stand for them."""
        if models is None:
            return None
        return models | {m.id for m in MODELS if m.public_id in models}

    def names(self, models: frozenset[str] | None) -> dict[str, list[str]] | None:
        """The offered models among `models`, by kind, as people know them."""
        if models is None:
            return None
        return {
            kind.value: [m.label for m in self.models() if m.kind == kind and m.id in models]
            for kind in MediaKind
        }

    def provider(self, model: Model) -> Provider:
        return self._providers.get(model.id, model.provider)

    def check(
        self,
        model: Model,
        params: NodeParams,
        images: int,
        videos: int,
        white_model: bool = False,
    ) -> None:
        """409 / 422 if the model can't take these inputs or settings.
        `white_model`: one of the videos is a white model."""
        if isinstance(params, TextParams):
            return
        if white_model and not model.white_model:
            able = [m.label for m in self.models() if m.white_model]
            raise ApiError(
                409,
                ErrorCode.unsupported_ref,
                f"{model.label} takes no white model reference; "
                + (f"pick {' or '.join(able)}" if able else "remove it"),
                {"model": model.id},
            )
        for count, limit, word in (
            (images, model.max_images, "image"),
            (videos, model.max_videos, "video"),
        ):
            if count > limit:
                raise ApiError(
                    409,
                    ErrorCode.too_many_refs,
                    f"{model.label} takes at most {limit} {word} inputs; "
                    "use fewer or pick another model",
                    {"model": model.id},
                )
        if not isinstance(params, VideoParams):
            return
        problem = None
        if params.resolution not in model.by_resolution:
            problem = f"makes {' or '.join(model.by_resolution)}"
        elif model.ratios and params.ratio not in model.ratios:
            problem = f"makes {', '.join(model.ratios)}"
        elif model.durations and params.duration_s not in model.durations:
            problem = f"makes {', '.join(map(str, model.durations))} seconds"
        elif model.id == "veo-3.1" and images and params.duration_s != 8:
            problem = "makes 8 seconds when it has image inputs"
        if problem:
            raise ApiError(
                422,
                ErrorCode.validation_error,
                f"{model.label} {problem}",
                {"model": model.id},
            )

    def info(self, admin: bool = False) -> list[ModelInfoV2]:
        return [
            ModelInfoV2(
                id=m.id,
                kind=m.kind,
                label=m.label,
                default=m.id == self.default(m.kind).id,
                free=m.free,
                credits=m.credits,
                credits_by_quality=m.by_quality,
                credits_per_input_image=m.credits_per_input_image,
                requires_quote=m.requires_quote,
                resolution_by_quality=IMAGE_RESOLUTIONS.get(m.id),
                aspect_ratio_by_size=IMAGE_RATIOS if m.show_image_ratio else None,
                credits_by_second=m.by_resolution,
                max_images=m.max_images,
                max_videos=m.max_videos,
                ratios=list(m.ratios) if m.ratios else None,
                durations=list(m.durations) if m.durations else None,
                white_model=m.white_model,
                video_input_rate=m.video_input_rate if m.max_videos else 0,
            )
            for m in self.models()
            if admin or not m.public_id
        ]
