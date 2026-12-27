"""Settings from the environment. Empty values mean "use the default"."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def _flag(name: str) -> bool:
    return _env(name, "0").lower() in ("1", "true", "yes")


def _emails(raw: str) -> frozenset[str]:
    return frozenset(e.strip().lower() for e in raw.replace(";", ",").split(",") if e.strip())


# Local development: the compose `db` service (never your Supabase database).
LOCAL_DATABASE_URL = "postgresql://canvas:canvas@127.0.0.1:5433/canvas"


@dataclass(frozen=True)
class Limits:
    """What one user may spend. Counted per UTC day; 0 means no limit."""

    text_per_day: int = 200
    images_per_day: int = 50
    videos_per_day: int = 10
    # Jobs queued or running at once (more are refused, not queued).
    active_jobs: int = 30
    # Text actions per minute, independent of provider dispatches.
    text_per_minute: int = 10


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    openai_api_key: str
    openai_base_url: str
    openai_image_model: str
    openai_timeout_s: float
    # Jobs that may run at once across all providers.
    worker_concurrency: int
    ark_api_key: str = ""
    # OpenRouter: most image and all video models (see catalog.py).
    openrouter_api_key: str = ""
    ark_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    seedance_model: str = "doubao-seedance-2-0-fast-260128"
    # How often, and for how long, a video is checked on (any provider).
    video_poll_interval_s: float = 10
    video_poll_timeout_s: float = 1800
    # How long one Ark request may take. Creating a task sends every
    # reference inline, and from outside China the route to Beijing can run
    # at a few KB/s, so a request of a couple of MB takes minutes (matches
    # seedance-ui's default).
    seedance_http_timeout_s: float = 900
    # How long an image or video generation waits before it is sent to the
    # model, so its user can still cancel it.
    send_delay_s: float = 3
    # Replace real providers with offline fakes (for UI work).
    fake_generators: bool = False
    # Text steps and AI edits.
    openai_text_model: str = "gpt-6-luna"
    text_provider_per_minute: int = 60

    # --- data -------------------------------------------------------------------
    # Postgres. Locally the compose `db` service; in production Supabase.
    database_url: str = LOCAL_DATABASE_URL
    # Where media lives: "local" (data_dir/assets, data_dir/global) or "gcs"
    # (the bucket below, e.g. Cloud Storage for Firebase's default bucket).
    storage: str = "local"
    bucket: str = ""
    # Local storage only: a test bucket where reference videos are copied for a
    # while, as providers fetch them by web link. Never the live bucket.
    link_bucket: str = ""
    # Signs media links (/api/assets/<id>/content?e=…&s=…), so <img> and
    # <video> tags work without a sign-in header. Keep it stable: changing it
    # breaks links already handed out (a page reload fixes them).
    url_secret: str = ""

    # --- sign-in ----------------------------------------------------------------
    # Firebase project whose ID tokens are accepted ("" turns Firebase off).
    firebase_project_id: str = ""
    # Accept "Bearer dev:<email>" tokens. Local development and tests only;
    # refused on Cloud Run.
    dev_auth: bool = False
    # The admins (lowercase emails), who get a free plan and the admin-only models.
    # Anyone with a verified email or phone number may sign in.
    allowed_emails: frozenset[str] = field(default_factory=frozenset)

    # --- spending ---------------------------------------------------------------
    limits: Limits = field(default_factory=Limits)
    # Turns every model call off at once (503), e.g. while costs look wrong.
    generation_off: bool = False

    # --- billing ----------------------------------------------------------------
    # Generating costs credits (or free daily use). Always on in the running
    # app: there is no setting for it. Tests of other things turn it off.
    billing: bool = True
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # Let Stripe Tax add tax at checkout (needs it set up in Stripe).
    stripe_tax: bool = True
    # Where Stripe sends people back, e.g. https://flowui.studio
    app_url: str = "http://localhost:5180"
    # New accounts given the free plan per day (0: none).
    new_free_per_day: int = 50
    # Meta Conversions API (see ads.py): the pixel's ID and an access token
    # made in Events Manager. Without both, nothing is sent to Meta. The test
    # code (Events Manager > Test events) makes events show there only.
    meta_pixel_id: str = ""
    meta_capi_token: str = ""
    meta_test_event_code: str = ""
    ga4_id: str = ""
    ga4_secret: str = ""

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            data_dir=Path(_env("CANVAS_DATA_DIR", "./data")),
            openai_api_key=_env("OPENAI_API_KEY", ""),
            openai_base_url=_env("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            openai_image_model=_env("OPENAI_IMAGE_MODEL", "gpt-image-2.6-sunburst"),
            openai_timeout_s=float(_env("OPENAI_TIMEOUT_S", "300")),
            worker_concurrency=int(_env("CANVAS_WORKER_CONCURRENCY", "4")),
            ark_api_key=_env("ARK_API_KEY", ""),
            ark_base_url=_env("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3"),
            seedance_model=_env("SEEDANCE_MODEL", "doubao-seedance-2-0-fast-260128"),
            video_poll_interval_s=float(_env("SEEDANCE_POLL_INTERVAL", "10")),
            video_poll_timeout_s=float(_env("SEEDANCE_POLL_TIMEOUT", "1800")),
            seedance_http_timeout_s=float(_env("SEEDANCE_HTTP_TIMEOUT", "900")),
            fake_generators=_flag("CANVAS_FAKE_GENERATORS"),
            text_provider_per_minute=int(_env("CANVAS_TEXT_PROVIDER_PER_MINUTE", "60")),
            openai_text_model=_env("OPENAI_TEXT_MODEL", "gpt-6-luna"),
            openrouter_api_key=_env("OPEN_ROUTER_KEY", ""),
            database_url=_env("DATABASE_URL", LOCAL_DATABASE_URL),
            storage=_env("CANVAS_STORAGE", "local").lower(),
            bucket=_env("CANVAS_BUCKET", ""),
            link_bucket=_env("CANVAS_LINK_BUCKET", ""),
            url_secret=_env("CANVAS_URL_SECRET", ""),
            firebase_project_id=_env("FIREBASE_PROJECT_ID", ""),
            dev_auth=_flag("CANVAS_DEV_AUTH"),
            allowed_emails=_emails(_env("CANVAS_ALLOWED_EMAILS", "")),
            limits=Limits(
                text_per_day=int(_env("CANVAS_LIMIT_TEXT_PER_DAY", "200")),
                images_per_day=int(_env("CANVAS_LIMIT_IMAGES_PER_DAY", "50")),
                videos_per_day=int(_env("CANVAS_LIMIT_VIDEOS_PER_DAY", "10")),
                active_jobs=int(_env("CANVAS_LIMIT_ACTIVE_JOBS", "30")),
                text_per_minute=int(_env("CANVAS_LIMIT_TEXT_PER_MINUTE", "10")),
            ),
            generation_off=_flag("CANVAS_GENERATION_OFF"),
            stripe_secret_key=_env("STRIPE_SECRET_KEY", ""),
            stripe_webhook_secret=_env("STRIPE_WEBHOOK_SECRET", ""),
            stripe_tax=_env("CANVAS_STRIPE_TAX", "1").lower() in ("1", "true", "yes"),
            app_url=_env("CANVAS_APP_URL", "http://localhost:5180").rstrip("/"),
            new_free_per_day=int(_env("CANVAS_NEW_FREE_PER_DAY", "50")),
            meta_pixel_id=_env("META_PIXEL_ID", ""),
            meta_capi_token=_env("META_CAPI_TOKEN", ""),
            meta_test_event_code=_env("META_TEST_EVENT_CODE", ""),
            ga4_id=_env("GA4_MEASUREMENT_ID", ""),
            ga4_secret=_env("GA4_API_SECRET", ""),
        )

    def check(self) -> None:
        """Refuse settings that would run unsafely."""
        on_cloud_run = bool(os.environ.get("K_SERVICE"))
        if self.dev_auth and on_cloud_run:
            raise RuntimeError("CANVAS_DEV_AUTH must not be set on Cloud Run")
        if not self.dev_auth and not self.firebase_project_id:
            raise RuntimeError("set FIREBASE_PROJECT_ID (or CANVAS_DEV_AUTH=1 for local work)")
        # A live key moves real money: only the deployed app may hold one, and
        # it must not run on a test key.
        if self.stripe_secret_key:
            live = "_live_" in self.stripe_secret_key
            if live and not on_cloud_run:
                raise RuntimeError("use a Stripe test key locally, not a live one")
            if not live and on_cloud_run:
                raise RuntimeError("STRIPE_SECRET_KEY is a test key: use the live one")
        if self.storage not in ("local", "gcs"):
            raise RuntimeError("CANVAS_STORAGE must be 'local' or 'gcs'")
        if self.storage == "gcs" and not self.bucket:
            raise RuntimeError("CANVAS_STORAGE=gcs needs CANVAS_BUCKET")
        if self.link_bucket and (on_cloud_run or self.storage != "local"):
            raise RuntimeError("CANVAS_LINK_BUCKET is for local work only")
        # Firebase's default buckets, the live one among them.
        if self.link_bucket.endswith((".firebasestorage.app", ".appspot.com")):
            raise RuntimeError("CANVAS_LINK_BUCKET must be a test bucket, not the live one")
        if on_cloud_run and len(self.url_secret) < 32:
            raise RuntimeError("CANVAS_URL_SECRET must be set (32+ characters) on Cloud Run")
