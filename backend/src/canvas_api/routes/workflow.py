"""Running a project's workflow steps, hand-written takes, and AI edits
of a node. Plus the app's settings. (Workflows themselves belong to
collections: routes/collections.py.)"""

from __future__ import annotations

import asyncio
import io
import logging
import mimetypes
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, replace
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.concurrency import iterate_in_threadpool, run_in_threadpool
from fastapi.responses import Response, StreamingResponse

from ..auth import is_admin
from ..billing import costs
from ..billing.plans import Plan
from ..catalog import Catalog
from ..contract import (
    AiEdit,
    AiEditRequest,
    AppSettings,
    AppSettingsUpdate,
    EditTarget,
    ErrorCode,
    JobInput,
    MediaKind,
    Node,
    NodeId,
    NodeSource,
    Output,
    ProjectGraph,
    ProjectId,
    RunStatus,
    StepCompleteRequest,
    StepCountRequest,
    StepGenerateRequest,
    StepRunRequest,
    TakeCreate,
    TextParams,
    VideoParams,
    WorkflowStep,
    name_key,
)
from ..deps import (
    CatalogDep,
    ReferenceVersion,
    SettingsDep,
    SpendingDep,
    StoreDep,
    TextModelDep,
    UserDep,
    WorkerDep,
)
from ..domain.video_prompt import VideoTarget
from ..domain.workflow import (
    Instructions,
    Naming,
    Piece,
    RunFormatError,
    RunItem,
    W,
    edit_messages,
    edit_spec,
    keep_used,
    mentioned,
    name_images,
    parse_edit,
    parse_run,
    redo_messages,
    run_messages,
    run_spec,
    step_by_key,
    step_index,
    video_draft,
)
from ..errors import ApiError, responses
from ..files import FileMissing
from ..jobs.context import StepContext, check_image_count, load_images, pieces
from ..jobs.queue import plan_generation, start_job
from ..providers.base import ProviderError, RefPayload
from ..providers.openai_text import TextModel, write_text
from ..spending import item
from ..store.workflow import check_slot_kind, is_empty, step_names

router = APIRouter(tags=["workflow"])
log = logging.getLogger(__name__)


def _provider_error(exc: ProviderError) -> ApiError:
    return ApiError(502, ErrorCode.provider_error, str(exc))


def _step_or_404(project, key: str) -> WorkflowStep:
    step = step_by_key(project.workflow, key)
    if step is None:
        raise ApiError(404, ErrorCode.not_found, f"workflow step {key} not found")
    return step


# --- running a step --------------------------------------------------------------------


@dataclass(frozen=True)
class _Run:
    """A step run, worked out before it starts."""

    project_id: str
    collection_id: str
    context: StepContext
    count: int
    media: bool
    # The text model that writes the results or prompts.
    model: str
    # In output order. Empty nodes can each have different settings.
    videos: tuple[VideoTarget, ...] = ()
    # The owner's, who pays (None: billing is off).
    owner_plan: Plan | None = None
    # The empty nodes being filled; none: the step's nodes are replaced.
    fill: tuple[str, ...] = ()

    @property
    def step(self) -> WorkflowStep:
        return self.context.step


@router.post(
    "/projects/{project_id}/workflow/steps/{step_key}/run",
    status_code=202,
    operation_id="runStep",
    responses=responses(402, 404, 409, 429, 503),
)
async def run_step(
    project_id: ProjectId,
    step_key: str,
    body: StepRunRequest,
    request: Request,
    store: StoreDep,
    worker: WorkerDep,
    text_model: TextModelDep,
    spending: SpendingDep,
    user: UserDep,
    catalog: CatalogDep,
    version: ReferenceVersion = 1,
) -> ProjectGraph:
    """Start running a step; returns the graph with the run ``running``.

    It finishes in the background: poll ``getProjectGraph`` until the step's
    run is ``done`` (its nodes replaced) or ``failed`` (``error`` says why;
    the old nodes are untouched). 409 if the step is already running.

    One text action covers the batch. For text, plan each assignment, then
    write its result separately using the same context as an individual run.
    Only a successful batch replaces the saved step prompt. Image and video
    steps fill prompts only. Call ``generateStep`` separately to render them.
    Clients using X-FlowUI-References: 2 select text in video steps with
    ``@{name}``. Its content informs the writer without becoming a render input.

    With ``mode`` "empty", the step's nodes stay: only those with no prompt
    and no result are filled, and the model is shown what the others hold.
    409 if none is empty.
    """
    run = await run_in_threadpool(
        _plan_run,
        store,
        catalog,
        spending,
        project_id,
        step_key,
        body,
        version == 1,
    )
    cost = item(catalog.get(MediaKind.text, run.model))
    charges = await run_in_threadpool(
        spending.charge, user.id, run.collection_id, [cost], run.owner_plan
    )
    try:
        await run_in_threadpool(store.start_run, project_id, step_key, run.count)
    except BaseException:
        spending.refund(charges)
        raise
    task = asyncio.create_task(
        _finish_run(run, store, worker, text_model, spending, charges, user.id)
    )
    tasks: set[asyncio.Task] = request.app.state.tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return await run_in_threadpool(store.get_graph, project_id)


@router.put(
    "/projects/{project_id}/workflow/steps/{step_key}/count",
    operation_id="setStepCount",
    responses=responses(404, 409),
)
def set_step_count(
    project_id: ProjectId,
    step_key: str,
    body: StepCountRequest,
    store: StoreDep,
) -> ProjectGraph:
    """Give a step this many nodes: empty ones are added under it, or its
    last empty ones removed. 409 while the step is running, or if the count
    is fewer than its nodes that hold a prompt or a result (delete those
    with ``deleteNode``)."""
    store.set_step_count(project_id, step_key, body.count)
    return store.get_graph(project_id)


@router.post(
    "/projects/{project_id}/workflow/steps/{step_key}/complete",
    operation_id="completeStep",
    responses=responses(404, 409),
)
def complete_step(
    project_id: ProjectId,
    step_key: str,
    body: StepCompleteRequest,
    store: StoreDep,
    worker: WorkerDep,
) -> ProjectGraph:
    """Complete a step by hand: its nodes are replaced by the given results,
    in order -- texts for a text step, uploaded files (``uploadMaterial``)
    for an image or video step, each copied in as its node's take. Nothing
    is generated or charged. 409 while the step is running."""
    cancelled = store.complete_step(project_id, step_key, body.entries)
    for job_id in cancelled:
        worker.abort(job_id)
    return store.get_graph(project_id)


# --- downloading a step ----------------------------------------------------------------

# Extensions for the usual media types (mimetypes guesses oddly for some).
_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}


def _extension(mime: str) -> str:
    return _EXTENSIONS.get(mime) or mimetypes.guess_extension(mime) or ".bin"


def _safe_name(text: str) -> str:
    """A file-name-safe version of `text` (letters in any script kept)."""
    cleaned = re.sub(r"[^\w.-]+", "-", text.strip()).strip("-.")
    return cleaned[:60] or "untitled"


@router.get(
    "/projects/{project_id}/workflow/steps/{step_key}/download",
    operation_id="downloadStep",
    response_class=Response,
    responses={
        200: {"description": "A zip of the step's results", "content": {"application/zip": {}}},
        **responses(404),
    },
)
async def download_step(project_id: ProjectId, step_key: str, store: StoreDep) -> Response:
    """A zip of every result of a step: each node's chosen take, named by
    the node's number (``<step>_01.png``, ``<step>_02.png``, ...; text as
    ``.txt``). Nodes with no take yet are left out; 404 if none has one.
    The zip is streamed as it's made (a step of videos can be large)."""
    name, files = await run_in_threadpool(_step_files, store, project_id, step_key)
    return StreamingResponse(
        iterate_in_threadpool(_zip_stream(store, files)),
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "Cache-Control": "no-store",
        },
    )


@dataclass(frozen=True)
class _ZipEntry:
    name: str
    text: str | None = None  # a text result
    key: str | None = None  # else the media file's key


def _step_files(store, project_id: str, step_key: str) -> tuple[str, list[_ZipEntry]]:
    """The zip's name and what goes in it (checked before anything is sent,
    so a missing step is a plain 404)."""
    project = store.get_project(project_id)
    step = _step_or_404(project, step_key)
    nodes = store.step_nodes(project_id, step_key)
    # Numbered by place in the step, as the views show them.
    done = [(i, n) for i, n in enumerate(nodes, start=1) if n.selected_output_id]
    if not done:
        raise ApiError(404, ErrorCode.not_found, f"{step.name} has no results to download yet")
    width = max(2, len(str(len(nodes))))
    entries = []
    for number, node in done:
        stem = f"{step_key}_{number:0{width}d}"
        output = store.get_output(node.selected_output_id)
        if output.asset is None:
            entries.append(_ZipEntry(f"{stem}.txt", text=output.text or ""))
        else:
            _, key = store.asset_file(output.asset.id)
            entries.append(_ZipEntry(f"{stem}{_extension(output.asset.mime)}", key=key))
    number = step_index(project.workflow, step_key) + 1
    name = f"{_safe_name(project.name)}_step{number}_{_safe_name(step.name)}.zip"
    return name, entries


class _Pipe(io.RawIOBase):
    """Where the zip writes; each chunk is taken out as soon as it's written."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.offset = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:  # type: ignore[override]
        self.chunks.append(bytes(data))
        self.offset += len(data)
        return len(data)

    def tell(self) -> int:
        return self.offset

    def take(self) -> bytes:
        out, self.chunks = b"".join(self.chunks), []
        return out


def _zip_stream(store, entries: list[_ZipEntry]) -> Iterator[bytes]:
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w") as archive:  # type: ignore[arg-type]
        for entry in entries:
            if entry.key is None:
                archive.writestr(
                    entry.name, entry.text or "", compress_type=zipfile.ZIP_DEFLATED
                )
            else:
                try:
                    data = store.files.read(entry.key)
                except FileMissing:
                    log.warning("download: %s is missing", entry.key)
                    continue
                # Media is compressed already: store it as is.
                archive.writestr(entry.name, data)
                del data
            yield pipe.take()
    yield pipe.take()


def _plan_run(
    store, catalog, spending, project_id: str, step_key: str, body: StepRunRequest, legacy: bool
) -> _Run:
    project = store.get_project(project_id)
    step = _step_or_404(project, step_key)
    media = step.kind != MediaKind.text
    owner_plan = spending.plan_of(project.collection_id)
    allowed = spending.models_of(owner_plan)
    count = body.count
    fill: list[tuple[int, Node]] = []
    if body.mode == "empty":
        nodes = store.step_nodes(project_id, step_key)
        fill = [(i, n) for i, n in enumerate(nodes, 1) if is_empty(n)]
        if not fill:
            raise ApiError(409, ErrorCode.workflow_blocked, "this step has no empty node")
        for _, node in fill:
            check_slot_kind(node, step)
        count = len(fill)
    videos: tuple[VideoTarget, ...] = ()
    if step.kind == MediaKind.video:
        if legacy and body.prompt:
            body.prompt = store.legacy_video_prompt(project_id, body.prompt)
        if fill:
            videos = tuple(_video_target(catalog, node, allowed, i) for i, node in fill)
        else:
            defaults = store.node_defaults(project_id).video
            wanted = catalog.inherited_model(defaults.model, allowed)
            model = catalog.get(MediaKind.video, wanted, allowed)
            videos = (VideoTarget(model, defaults.generate_audio),) * count
    context = StepContext.read(store, project, step, body.prompt.strip())
    if not media:
        check_image_count(context.sources)
    return _Run(
        project_id,
        project.collection_id,
        context,
        count,
        media,
        catalog.get(MediaKind.text, body.text_model).id,
        videos,
        owner_plan,
        tuple(n.id for _, n in fill),
    )


def _video_target(
    catalog: Catalog, node: Node, allowed: frozenset[str] | None, position: int | None
) -> VideoTarget:
    """An existing node keeps its own choices. Only a blank model follows the plan."""
    assert isinstance(node.params, VideoParams)
    try:
        model = catalog.get(MediaKind.video, node.params.model, allowed)
    except ApiError as exc:
        # Keep old prompts editable even when their video model is unavailable.
        # Generation still validates the choice in the planner.
        if exc.detail.code != ErrorCode.validation_error:
            raise
        model = None
    return VideoTarget(
        model,
        node.params.generate_audio,
        white_model=node.white_model_id is not None,
        position=position,
    )


@dataclass(frozen=True)
class _Asked:
    """What a run (read from the database) asks the text model."""

    system: str
    user: str
    images: list[RefPayload]
    image_cache: dict[str, RefPayload]
    # Decisions and references, to turn "image 2" in the answer into IDs.
    pieces: list[Piece]
    # The IDs the prompt mentions: each media prompt keeps the ones it uses.
    mentioned: list[str]
    nodes: list[Node]
    taken: list[str]
    media: dict[str, str]


async def _finish_run(
    run: _Run, store, worker, text_model, spending, charges: list[str], actor: str
) -> None:
    """The slow part of a run (the text model), then its new nodes. The
    database work runs in threads, off the event loop."""

    async def fail(message: str) -> None:
        log.warning(
            "step run failed: project=%s step=%s model=%s: %s",
            run.project_id,
            run.step.key,
            run.model,
            message,
        )
        await run_in_threadpool(spending.refund, charges)
        await run_in_threadpool(store.fail_run, run.project_id, run.step.key, message)

    try:
        asked = await run_in_threadpool(_ask_for_run, store, run)
        with costs.measure() as usage:
            try:
                items = await _write_items(text_model, run, asked)
                if not run.media:
                    drafts = await run_in_threadpool(_text_drafts, store, run, asked, items)
                    items = await _write_results(text_model, worker.text_slots, drafts)
            finally:
                await run_in_threadpool(_record_cost, store, charges, usage)
        cancelled = await run_in_threadpool(_save_run, store, run, items)
        await run_in_threadpool(spending.settle, charges)
        if not run.media:
            await run_in_threadpool(store.conversions.generated, "text", user=actor)
        for job_id in cancelled:
            worker.abort(job_id)
    except ProviderError as exc:
        await fail(str(exc))
    except ApiError as exc:
        await fail(exc.detail.message)
    except Exception as exc:  # noqa: BLE001 - shown on the run
        log.exception("running step %s of %s failed", run.step.key, run.project_id)
        await fail(f"internal error: {type(exc).__name__}")


def _record_cost(store, charges: list[str], usage: costs.Usage) -> None:
    """Our own bookkeeping: failing at it never fails the request."""
    try:
        for charge in charges:
            store.record_cost(
                usage.usd, usage.input_tokens, usage.output_tokens, charge_id=charge
            )
    except Exception:
        log.exception("could not record a cost")


def _save_run(store, run: _Run, items: list[RunItem]) -> list[str]:
    """Put a run's results in its nodes; returns the jobs canceled with the
    ones replaced."""
    if run.fill:
        store.fill_step_nodes(
            run.project_id,
            run.step.key,
            list(run.fill),
            items,
            prompt=run.context.request,
            text_model=None if run.media else run.model,
        )
        return []
    return store.replace_step_nodes(
        run.project_id,
        run.step.key,
        run.context.request,
        [i.text for i in items],
        run.count,
        names=[i.name for i in items],
        prompts=[i.prompt or "" for i in items],
        params=[TextParams(model=run.model)] * len(items)
        if not run.media
        else [
            VideoParams(duration_s=i.seconds) if run.videos and i.seconds is not None else None
            for i in items
        ],
    )


def _video_item(item: RunItem, video: VideoTarget, media: dict[str, str]) -> RunItem:
    item = video_draft(item, media)
    if item.seconds is None or not video.model or not video.model.durations:
        return item
    images = "image" in mentioned(item.text, media)
    return replace(item, seconds=video.model.fit_duration(item.seconds, images))


@router.post(
    "/projects/{project_id}/workflow/steps/{step_key}/generate",
    operation_id="generateStep",
    responses=responses(402, 404, 409, 429, 503),
)
def generate_step(
    project_id: ProjectId,
    step_key: str,
    store: StoreDep,
    worker: WorkerDep,
    spending: SpendingDep,
    user: UserDep,
    settings: SettingsDep,
    body: StepGenerateRequest | None = None,
) -> ProjectGraph:
    """Generate an image or video step's nodes from their filled-in prompts
    and settings (``runStep`` fills them in), skipping any already
    generating: all of them, or with ``mode`` "empty" those with no result
    yet. 409 while the step is running, before it has nodes, or while a
    prompt to be generated from is empty."""
    project = store.get_project(project_id)
    step = _step_or_404(project, step_key)
    if step.kind == MediaKind.text:
        raise ApiError(409, ErrorCode.not_generatable, "a text step has nothing to generate")
    run = next((r for r in store.list_runs(project_id) if r.step == step_key), None)
    if run is not None and run.status == RunStatus.running:
        raise ApiError(409, ErrorCode.workflow_locked, "wait until the prompts are filled in")
    nodes = store.step_nodes(project_id, step_key)
    if not nodes:
        raise ApiError(409, ErrorCode.workflow_blocked, "fill in the prompts first")
    if body is not None and body.mode == "empty":
        nodes = [n for n in nodes if not n.selected_output_id]
    if any(not n.prompt.strip() for n in nodes):
        raise ApiError(409, ErrorCode.workflow_blocked, "every node needs a prompt first")
    admin = is_admin(settings, user.email)
    _generate_nodes(
        store,
        worker,
        spending,
        project.collection_id,
        nodes,
        user.id,
        admin,
        body.quotes if body else {},
    )
    return store.get_graph(project_id)


def _generate_nodes(
    store, worker, spending, collection_id: str, nodes, actor: str, admin: bool, quotes
) -> None:
    """Queue generation for a step's nodes not already generating (uploaded
    ones have nothing to generate), paid as one batch; 429 if it's over a
    limit (then nothing is queued)."""
    todo = [n for n in nodes if n.source != NodeSource.upload and not store.active_job(n.id)]
    if not todo:
        return
    # All planned, then all paid for, before any is queued.
    owner_plan = spending.plan_of(collection_id)
    allowed = spending.models_of(owner_plan)
    planned = [
        plan_generation(store, worker, node, admin, allowed, quotes.get(node.id), owner_plan)
        for node in todo
    ]
    spending.check_jobs(collection_id, len(todo))
    charges = spending.charge(actor, collection_id, [cost for _, cost in planned], owner_plan)
    started = 0
    try:
        for node, (job_plan, _), charge in zip(todo, planned, charges, strict=True):
            started += 1
            start_job(store, worker, node, job_plan, charge)
    except BaseException:
        # The one that failed was given back by start_job; so are the rest.
        spending.refund(charges[started:])
        raise


def _ask_for_run(store, run: _Run) -> _Asked:
    """What a run says to the text model (see _write_items)."""
    context = run.context
    references, decisions = pieces(context.sources, context.carried)
    image_cache: dict[str, RefPayload] = {}
    # The model names the results, afresh each run (the step's current IDs
    # are free to use again, not kept). Filling the empty ones, the others
    # stay: the model is shown what they hold, and their IDs are taken.
    nodes = store.step_nodes(run.project_id, run.step.key)
    replaced = [] if run.fill else [n.name for n in nodes if n.name]
    kinds = store.node_kinds(run.project_id)
    taken = sorted(kinds.keys() - set(replaced))
    media = {n: kinds[n] for n in taken if run.videos and kinds[n] != MediaKind.text}
    existing = _existing(store, run.step.kind, nodes) if run.fill else []
    positions = {n.id: i for i, n in enumerate(nodes, 1)}
    system, user = run_messages(
        run.step,
        run.context.request,
        run.count,
        context.instructions,
        references,
        Naming(taken=taken),
        decisions,
        existing,
        videos=run.videos,
        text_positions=[positions[n] for n in run.fill] if not run.media else [],
        total=len(nodes),
    )
    return _Asked(
        system,
        user,
        load_images(store, context.sources, image_cache),
        image_cache,
        [*decisions, *references],
        [n.name for n, _ in context.sources if n.name and run.step.kind == MediaKind.image],
        nodes,
        taken,
        media,
    )


def _existing(store, kind: MediaKind, nodes: list[Node]) -> list[Piece]:
    """What a step's filled nodes hold: a text step's results, an image or
    video step's prompts."""
    if kind != MediaKind.text:
        return [
            Piece(kind="text", text=n.prompt, name=n.name) for n in nodes if n.prompt.strip()
        ]
    chosen = [n for n in nodes if n.selected_output_id]
    outputs = store.outputs_by_id([n.selected_output_id for n in chosen])
    return [
        Piece(kind="text", text=outputs[n.selected_output_id].text or "", name=n.name)
        for n in chosen
    ]


async def _write_items(text_model, run: _Run, asked: _Asked) -> list[RunItem]:
    """Ask the text model for the run's `count` results (or prompts)."""
    for _ in range(2):  # one retry: a malformed answer is rare, and cheap to ask again
        try:
            answer = await text_model.complete(
                asked.system,
                [{"role": "user", "content": asked.user}],
                run_spec(
                    run.count,
                    named=True,
                    seconds=run.step.kind == MediaKind.video,
                    prompted=run.step.kind == MediaKind.text,
                    uses=bool(run.videos) or (run.media and bool(asked.mentioned)),
                ),
                asked.images,
                run.model,
            )
            items = parse_run(answer, run.count, prompted=not run.media)
            if not run.media:
                prompts = name_images([i.prompt or "" for i in items], asked.pieces)
                return [replace(i, prompt=p) for i, p in zip(items, prompts, strict=True)]
            # parse_run drops blanks. A missing scene would shift every following
            # prompt onto the wrong clip and possibly a different model.
            if run.videos and len(items) != run.count:
                continue
            texts = name_images([i.text for i in items], asked.pieces)
            items = [replace(i, text=t) for t, i in zip(texts, items, strict=True)]
        except ProviderError as exc:
            raise _provider_error(exc) from exc
        except RunFormatError:
            continue
        if items:
            if run.videos:
                return [
                    _video_item(i, video, asked.media)
                    for i, video in zip(items, run.videos, strict=True)
                ]
            return [keep_used(i, asked.mentioned) for i in items]
    raise ApiError(502, ErrorCode.provider_error, "the model returned no results; try again")


@dataclass(frozen=True)
class _TextDraft:
    item: RunItem
    job: JobInput
    images: list[RefPayload]


def _text_drafts(store, run: _Run, asked: _Asked, items: list[RunItem]) -> list[_TextDraft]:
    """Resolve all inputs before sending any assignment. Reuse the planning images."""
    names = step_names(
        run.step.key, [i.name for i in items], {name_key(n) for n in asked.taken}
    )
    slots = {n.id: (pos, n.name) for pos, n in enumerate(asked.nodes, 1)}
    total = len(slots) if run.fill else len(items)
    groups = store.mentioned_groups(run.project_id, [i.prompt or "" for i in items])
    drafts = []
    for index, (assignment, name) in enumerate(zip(items, names, strict=True)):
        position = index + 1
        if run.fill:
            position, existing = slots[run.fill[index]]
            name = existing or name
        prompt = assignment.prompt or ""
        inputs = [
            (n, o)
            for n, o in groups[index]
            if n.workflow_step != run.step.key or (run.fill and n.id not in run.fill)
        ]
        job, images = run.context.text_input(
            name=name,
            position=position,
            total=total,
            prompt=prompt,
            model=run.model,
            inputs=inputs,
        )
        payloads = load_images(store, images, asked.image_cache)
        drafts.append(_TextDraft(assignment, job, payloads))
    return drafts


async def _write_results(
    text_model: TextModel, slots: asyncio.Semaphore, drafts: list[_TextDraft]
) -> list[RunItem]:
    """Generate in parallel under the step charge. Publish only a complete, ordered set."""

    # Collect usage for submitted calls, even when the whole step will be refunded.
    failures: list[Exception] = []

    async def write(draft: _TextDraft) -> RunItem | None:
        job = draft.job
        async with slots:
            if failures:
                return None
            try:
                text = await write_text(
                    text_model,
                    job.system,
                    job.prompt,
                    draft.images,
                    job.params.model,
                    job.text_image_names,
                )
            except Exception as exc:
                failures.append(exc)
                return None
            return replace(draft.item, text=text)

    results = await asyncio.gather(*(write(draft) for draft in drafts))
    if failures:
        raise failures[0]
    return [result for result in results if result is not None]


# --- takes and AI edits --------------------------------------------------------------------


@router.post(
    "/nodes/{node_id}/takes",
    status_code=201,
    operation_id="createTextTake",
    responses=responses(404, 409),
)
def create_text_take(node_id: NodeId, body: TakeCreate, store: StoreDep) -> Output:
    """A text take written by hand; it becomes the selected take."""
    return store.add_text_take(node_id, body.text)


@router.post(
    "/nodes/{node_id}/ai-edit",
    operation_id="editWithAi",
    responses=responses(402, 404, 409, 429, 502, 503),
)
async def edit_with_ai(
    node_id: NodeId,
    body: AiEditRequest,
    store: StoreDep,
    text_model: TextModelDep,
    spending: SpendingDep,
    user: UserDep,
    catalog: CatalogDep,
    request: Request,
) -> AiEdit:
    """Suggest an edit of one node's prompt, changed only as ``instruction``
    asks ("a dog, not a cat": "a cat surfing" becomes "a dog surfing").
    With no instruction it is written anew instead, also from the step's
    last instruction and what its other nodes hold. Nothing is saved or
    generated: the answer is applied by the client.

    For a workflow text node (its prompt only made its result) it's the
    result that is edited, applied as a new take; so too for a text node
    with a result and no prompt. A video's length comes
    back too (kept unless asked to change). The model sees what a step run
    would: the instructions, the step, what earlier steps settled on and
    the nodes the text mentions. 409 ``not_generatable`` for an uploaded
    node; 502 if the model fails."""
    # One at a time per node, so a second click can't pay for a second call.
    editing: set[str] = request.app.state.editing
    if node_id in editing:
        raise ApiError(409, ErrorCode.job_in_progress, "this node is already being edited")
    editing.add(node_id)
    try:
        return await _edit(store, text_model, spending, catalog, user.id, node_id, body)
    finally:
        editing.discard(node_id)


async def _edit(
    store, text_model, spending, catalog, actor: str, node_id: str, body: AiEditRequest
) -> AiEdit:
    edit = await run_in_threadpool(
        _prepare_edit, store, spending, catalog, actor, node_id, body
    )
    with costs.measure() as usage:
        try:
            answer = await _ask_edit(text_model, edit)
            await run_in_threadpool(spending.settle, edit.charges)
            return answer
        except BaseException as exc:
            log.warning("AI edit failed: node=%s model=%s: %s", node_id, edit.model, exc)
            # Not in a thread: a canceled request couldn't wait for one.
            spending.refund(edit.charges)
            raise
        finally:
            await run_in_threadpool(_record_cost, store, edit.charges, usage)


async def _ask_edit(text_model, edit: _EditAsk) -> AiEdit:
    for _ in range(2):  # one retry: a malformed answer is rare, and cheap to ask again
        try:
            answer = await text_model.complete(
                edit.system,
                [{"role": "user", "content": edit.user}],
                edit_spec(edit.video),
                edit.images,
                edit.model,
            )
            item = parse_edit(answer)
            [text] = name_images([item.text], edit.references)
            item = replace(item, text=text)
            if edit.rewrite:
                item = _video_item(item, edit.rewrite, edit.media)
            elif edit.video:
                item = video_draft(item, edit.media, rewrite=False)
        except ProviderError as exc:
            raise _provider_error(exc) from exc
        except RunFormatError:
            continue
        return AiEdit(
            target=edit.target, text=item.text, seconds=item.seconds if edit.video else None
        )
    raise ApiError(502, ErrorCode.provider_error, "the model returned no text; try again")


@dataclass(frozen=True)
class _EditAsk:
    """What an AI edit says to the text model, and what it edits."""

    system: str
    user: str
    # Mentioned images go along. Carried images are known by ID only.
    images: list
    references: list[Piece]
    target: EditTarget
    video: bool
    model: str
    charges: list[str]
    media: dict[str, str]
    rewrite: VideoTarget | None = None


def _prepare_edit(
    store, spending, catalog, actor: str, node_id: str, body: AiEditRequest
) -> _EditAsk:
    node = store.get_node(node_id)
    if node.source == NodeSource.upload:
        raise ApiError(409, ErrorCode.not_generatable, "an uploaded node has no prompt to edit")
    project = store.get_project(node.project_id)
    step = step_by_key(project.workflow, node.workflow_step) if node.workflow_step else None
    anew = not body.instruction.strip()
    # A workflow text node's result is what it's for (its prompt only made
    # it): the edit changes the result, as a new take. Written anew, it needs
    # no result yet.
    edits_result = node.workflow_step is not None or not node.prompt.strip()
    has_result = node.selected_output_id is not None
    if node.kind == MediaKind.text and edits_result and (has_result or (anew and step)):
        target = EditTarget.text
        current = (store.get_output(node.selected_output_id).text or "") if has_result else ""
        what = W["what_text"]
    else:
        target, current = EditTarget.prompt, node.prompt
        what = W["what_prompt"].format(kind=node.kind.value)
    video = target == EditTarget.prompt and isinstance(node.params, VideoParams)
    seconds = node.params.duration_s if video else None
    model = catalog.get(MediaKind.text, body.text_model)
    node_prompt = node.prompt if anew and target == EditTarget.text else ""
    request, requested, existing, position = "", [], [], None
    if anew and step is not None:
        context, nodes, position = StepContext.for_node(store, project, step, node.id)
        request, requested = context.request, context.sources
        existing = _existing(store, step.kind, [n for n in nodes if n.id != node.id])
        carried = context.carried
    else:
        carried = store.carried_forward(project, step.key) if step is not None else []
    mentioned = store.mentioned_nodes(project.id, f"{current}\n{node_prompt}", node.kind)
    mentioned += requested
    mentioned = list({n.id: (n, o) for n, o in mentioned if n.id != node.id}.values())
    references, decisions = pieces(mentioned, carried)
    try:
        images = load_images(store, mentioned)  # before anything is charged
    except ProviderError as exc:
        raise _provider_error(exc) from exc
    rewrite = owner_plan = None
    if anew:
        if video:
            owner_plan = spending.plan_of(project.collection_id)
            rewrite = _video_target(catalog, node, spending.models_of(owner_plan), position)
        system, user = redo_messages(
            Instructions.of(project),
            step,
            what,
            name=node.name,
            current=current,
            node_prompt=node_prompt,
            request=request,
            references=references,
            decisions=decisions,
            existing=existing,
            seconds=seconds,
            video=rewrite,
        )
    else:
        system, user = edit_messages(
            Instructions.of(project),
            step,
            what,
            current,
            body.instruction,
            references,
            decisions,
            seconds,
        )
    media = {}
    if video:
        media = {
            name: kind
            for name, kind in store.node_kinds(project.id).items()
            if kind != MediaKind.text and name != node.name
        }
    charges = spending.charge(actor, project.collection_id, [item(model)], owner_plan)
    return _EditAsk(
        system,
        user,
        images,
        [*decisions, *references],
        target,
        video,
        model.id,
        charges,
        media,
        rewrite,
    )


# --- settings --------------------------------------------------------------------------


@router.get("/settings", operation_id="getSettings", responses=responses(), tags=["settings"])
def get_settings(store: StoreDep, user: UserDep) -> AppSettings:
    """Your settings: the language of the UI."""
    return AppSettings(language=store.get_language(user.id))


@router.put("/settings", operation_id="setSettings", responses=responses(), tags=["settings"])
def set_settings(body: AppSettingsUpdate, store: StoreDep, user: UserDep) -> AppSettings:
    return AppSettings(language=store.set_language(user.id, body.language))
