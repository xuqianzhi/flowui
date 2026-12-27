"""FastAPI application: routes under /api, contract-shaped errors."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request

from . import __version__, errors, logs
from .ads import MetaEvents
from .analytics.google import Google
from .auth import Authenticator
from .billing.stripe import Stripe
from .catalog import Catalog
from .config import Settings
from .contract import Operation, Provider
from .deps import authorize
from .files import UrlSigner, delete_all, make_files
from .jobs.worker import Worker
from .keep_awake import keep_awake
from .providers.base import Generator
from .providers.fake import FakeImageGenerator, FakeTextModel, FakeVideoGenerator
from .providers.openai_image import OpenAIImageGenerator
from .providers.openai_text import OpenAITextModel, TextGenerator, TextModel
from .providers.openrouter import OpenRouterGenerator
from .providers.routed import ByProvider
from .providers.seedance_video import SeedanceVideoGenerator
from .routes import (
    assets,
    billing,
    client_errors,
    collection_assets,
    collections,
    demos,
    edges,
    health,
    jobs,
    materials,
    me,
    models,
    nodes,
    projects,
    track,
    workflow,
)
from .spending import Spending
from .store import Store

API_PREFIX = "/api"


log = logging.getLogger(__name__)


def default_text_model(settings: Settings) -> TextModel:
    if settings.fake_generators:
        return FakeTextModel(delay_s=1.0)
    return OpenAITextModel(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_text_model,
        per_minute=settings.text_provider_per_minute,
        timeout_s=settings.openai_timeout_s,
    )


def default_catalog(settings: Settings, offline: bool) -> Catalog:
    """What can be picked: everything offline (tests, fake generators), else
    what there are keys for."""
    if offline or settings.fake_generators:
        return Catalog(ark=True)
    return Catalog(openrouter=bool(settings.openrouter_api_key), ark=bool(settings.ark_api_key))


def default_generators(settings: Settings, text_model: TextModel) -> dict[Operation, Generator]:
    if settings.fake_generators:
        fake = FakeImageGenerator()
        return {
            Operation.text_generate: TextGenerator(text_model),
            Operation.image_generate: fake,
            Operation.image_edit: fake,
            Operation.video_generate: FakeVideoGenerator(),
        }
    openai_image = OpenAIImageGenerator(
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        model=settings.openai_image_model,
        timeout_s=settings.openai_timeout_s,
    )
    seedance = SeedanceVideoGenerator(
        api_key=settings.ark_api_key,
        base_url=settings.ark_base_url,
        model=settings.seedance_model,
        poll_interval_s=settings.video_poll_interval_s,
        poll_timeout_s=settings.video_poll_timeout_s,
        http_timeout_s=settings.seedance_http_timeout_s,
    )
    openrouter = OpenRouterGenerator(
        settings.openrouter_api_key,
        poll_interval_s=settings.video_poll_interval_s,
        poll_timeout_s=settings.video_poll_timeout_s,
    )
    image = ByProvider({Provider.openai: openai_image, Provider.openrouter: openrouter})
    video = ByProvider({Provider.seedance: seedance, Provider.openrouter: openrouter})
    return {
        Operation.text_generate: TextGenerator(text_model),
        Operation.image_generate: image,
        Operation.image_edit: image,
        Operation.video_generate: video,
    }


def create_app(
    settings: Settings | None = None,
    generators: dict[Operation, Generator] | None = None,
    text_model: TextModel | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own settings, fake generators and a
    fake text model (used for text jobs too, unless `generators` has one)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logs.setup()
        resolved = settings or Settings.from_env()
        resolved.check()
        files = make_files(
            resolved.storage, resolved.bucket, resolved.data_dir, resolved.link_bucket
        )
        catalog = default_catalog(resolved, offline=generators is not None)
        store = Store(
            resolved.database_url,
            files,
            UrlSigner(resolved.url_secret),
            admin_emails=resolved.allowed_emails,
            billing_catalog=catalog if resolved.billing else None,
            new_free_per_day=resolved.new_free_per_day if resolved.billing else 0,
        )
        model = text_model if text_model is not None else default_text_model(resolved)
        if generators is not None:
            ops = {Operation.text_generate: TextGenerator(model), **generators}
        else:
            ops = default_generators(resolved, model)
        worker = Worker(store, ops, resolved.worker_concurrency, catalog, resolved.send_delay_s)
        app.state.settings = resolved
        app.state.store, app.state.worker, app.state.text_model = store, worker, model
        app.state.catalog = catalog
        app.state.auth = Authenticator(resolved)
        app.state.spending = Spending(
            store, resolved.limits, catalog, resolved.generation_off, resolved.billing
        )
        app.state.seen_users = {}
        app.state.stripe = (
            Stripe(resolved.stripe_secret_key)
            if resolved.billing and resolved.stripe_secret_key
            else None
        )
        app.state.meta = MetaEvents(
            resolved.meta_pixel_id, resolved.meta_capi_token, resolved.meta_test_event_code
        )
        # Workflow runs finishing in the background (see routes/workflow.py).
        app.state.tasks = set()
        # Nodes an AI edit is running for: one at a time each.
        app.state.editing = set()
        # Deletes are soft (for undo); erase what has been deleted a while.
        delete_all(files, store.purge_deleted())
        store.fail_interrupted_runs()
        # Before the worker resumes anything: its jobs aren't refunded by this.
        if refunded := store.refund_unfinished():
            log.warning("refunded %d charges left unfinished", refunded)
        reporting = None
        if (
            resolved.ga4_id
            and resolved.ga4_secret
            and not resolved.dev_auth
            and resolved.app_url == "https://flowui.studio"
            and not resolved.fake_generators
        ):
            store.conversions.provider = Google(resolved.ga4_id, resolved.ga4_secret)
            reporting = asyncio.create_task(store.conversions.dispatch())
        await worker.start()
        # On Cloud Run, which may run no instance while the app sits idle.
        awake = None
        if os.environ.get("K_SERVICE"):
            url = f"{resolved.app_url}{API_PREFIX}/health"
            awake = asyncio.create_task(
                keep_awake(url, lambda: worker.busy or bool(app.state.tasks))
            )
        try:
            yield
        finally:
            if awake:
                awake.cancel()
            for task in list(app.state.tasks):
                task.cancel()
            await worker.stop()
            if reporting:
                reporting.cancel()
                await asyncio.gather(reporting, return_exceptions=True)
            store.close()

    app = FastAPI(
        lifespan=lifespan,
        title="FlowUI API",
        version=__version__,
        description=(
            "Canvas of generation nodes. A node turns a prompt (plus the outputs of "
            "the nodes it references) into text, an image or a video.\n\n"
            "Every route except /health, the demos, the price list, Stripe's webhook, "
            "browser error reports and the media links needs "
            "`Authorization: Bearer <Firebase ID token>`. Projects live in "
            "collections, shared by an owner with editors; a change to a project "
            "needs its lock (`X-Edit-Session`, see lockProject)."
        ),
        # Split input/output schemas would generate Node and Node-Input types;
        # one schema per model keeps the TypeScript names clean.
        separate_input_output_schemas=False,
    )
    errors.install(app)

    @app.middleware("http")
    async def never_cache(request: Request, call_next):
        # Firebase Hosting keeps an answer with no Cache-Control that is a 404 for
        # ten minutes, in its CDN and the browser: someone who opened a collection
        # before being invited would still be told it doesn't exist after accepting.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    # Open: the health check, media (signed links instead of sign-in), the
    # published demos, browser error reports, prices and Stripe's webhook.
    for module in (health, assets, demos, client_errors):
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(billing.public, prefix=API_PREFIX)
    # Signed in, and only things in your collections (see deps.authorize).
    signed_in = [Depends(authorize)]
    for module in (
        collections,
        projects,
        nodes,
        edges,
        jobs,
        materials,
        collection_assets,
        workflow,
        me,
        models,
        billing,
        track,
    ):
        app.include_router(module.router, prefix=API_PREFIX, dependencies=signed_in)
    return app


app = create_app()
