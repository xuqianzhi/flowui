"""Runs queued jobs on the event loop.

Jobs live in the database, so the queue survives restarts: queued jobs are
re-queued on start. A job that was running when the process stopped picks up
where it left off if its provider can resume it: Seedance on Ark by its
task's id (or, if the stop came while the request was being sent, by looking
it up), a video on OpenRouter by its status URL (see
providers/billing_safety.py). Otherwise it is marked failed, as its provider
call is lost.

An image or video waits ``send_delay_s`` before it runs; only a job not yet
sent can be canceled. A failed or canceled job is refunded.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable
from functools import partial

from ..billing import costs
from ..catalog import Catalog
from ..contract import ErrorCode, Job, JobStatus, MediaKind, Operation, Provider
from ..errors import ApiError
from ..providers.base import SHUTDOWN, GenerationRequest, Generator, ProviderError
from ..store import Store
from .context import ref_file

log = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        store: Store,
        generators: dict[Operation, Generator],
        concurrency: int = 4,
        catalog: Catalog | None = None,
        send_delay_s: float = 0,
    ) -> None:
        self.catalog = catalog or Catalog()
        self._store = store
        self._generators = generators
        self._concurrency = max(1, concurrency)
        # A workflow can ask for many text nodes at once. Bound fan-out across runs.
        self.text_slots = asyncio.Semaphore(self._concurrency)
        self._send_delay_s = send_delay_s
        self._queue: asyncio.Queue[str] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._consumers: list[asyncio.Task] = []
        self._running: dict[str, asyncio.Task] = {}
        # Jobs enqueued and not yet finished with, held ones included.
        self._pending: set[str] = set()

    @property
    def busy(self) -> bool:
        return bool(self._pending)

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        for job_id in self._store.job_ids_with_status(JobStatus.running):
            job = self._store.get_job(job_id)
            generator = self._generators.get(job.operation)
            sent = job.provider_task_id or job.provider_seed is not None
            if sent and getattr(generator, "resumable", False):
                # The provider has it (or may: it was being sent). Pick up
                # where we left off: poll it, or look it up by its seed.
                self._store.transition_job(
                    job_id, JobStatus.queued, from_statuses=(JobStatus.running,)
                )
                continue
            self._fail(job_id, "interrupted by a server restart; generate again")
        for job_id in self._store.job_ids_with_status(JobStatus.queued):
            self._pending.add(job_id)
            self._queue.put_nowait(job_id)
        self._consumers = [
            asyncio.create_task(self._consume(), name=f"job-worker-{i}")
            for i in range(self._concurrency)
        ]

    async def stop(self) -> None:
        for task in self._consumers:
            # Reaches the provider call it is waiting on, too.
            task.cancel(SHUTDOWN)
        await asyncio.gather(*self._consumers, return_exceptions=True)
        self._consumers = []

    def enqueue(self, job_id: str, hold: bool = False) -> None:
        """Queue a job to run. Safe to call from any thread (sync routes and
        threadpool work call it too). `hold`: only after ``send_delay_s``,
        while it can still be canceled."""
        assert self._queue is not None and self._loop is not None, "worker not started"
        put = self._queue.put_nowait
        self._pending.add(job_id)
        if hold and self._send_delay_s:
            self._loop.call_soon_threadsafe(
                self._loop.call_later, self._send_delay_s, put, job_id
            )
        else:
            self._loop.call_soon_threadsafe(put, job_id)

    def cancel(self, job_id: str) -> Job:
        """Cancel a job still waiting to be sent, and refund it. Once sent it
        runs to the end: the provider may bill it whatever we do."""
        job = self._store.get_job(job_id)
        # A queued job may have been sent already: one being resumed.
        if job.provider_task_id is None and job.provider_seed is None:
            canceled = self._store.transition_job(
                job_id, JobStatus.canceled, from_statuses=(JobStatus.queued,)
            )
            if canceled is not None:
                self._store.refund_job(job_id)
                return canceled
            job = self._store.get_job(job_id)
        if job.status in (JobStatus.queued, JobStatus.running):
            raise ApiError(
                409,
                ErrorCode.job_sent,
                "already sent to the model, so it can't be canceled",
            )
        raise ApiError(409, ErrorCode.job_finished, f"job {job_id} already {job.status.value}")

    def abort(self, job_id: str) -> None:
        """Stop a running provider call without touching the job row."""
        task = self._running.get(job_id)
        if task is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(task.cancel)

    async def _consume(self) -> None:
        assert self._queue is not None
        while True:
            job_id = await self._queue.get()
            try:
                await self._run(job_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Saving the result, say. Whatever it was, the job failed.
                log.exception("job %s crashed the worker", job_id)
                try:
                    self._fail(job_id, f"internal error: {type(exc).__name__}")
                except Exception:  # the next start refunds it
                    log.exception("job %s could not be marked failed", job_id)
            finally:
                self._pending.discard(job_id)

    async def _run(self, job_id: str) -> None:
        job = self._store.transition_job(
            job_id, JobStatus.running, from_statuses=(JobStatus.queued,)
        )
        if job is None:  # cancelled or deleted while queued
            self._refund_unstarted(job_id)
            return
        try:
            generator = self._generators[job.operation]
            request = self._request(job)
        except Exception as exc:  # noqa: BLE001 - reported on the job
            self._fail(job_id, f"cannot start: {exc}")
            return

        # The task copies the context, so what it reports lands in `usage`.
        with costs.measure() as usage:
            task = asyncio.create_task(generator.run(request))
        self._running[job_id] = task
        try:
            result = await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # the worker itself is stopping
                raise
            return  # abandoned: its row was already updated or removed
        except ProviderError as exc:
            self._fail(job_id, str(exc))
            return
        except Exception as exc:
            log.exception("job %s failed", job_id)
            self._fail(job_id, f"internal error: {type(exc).__name__}: {exc}")
            return
        finally:
            self._running.pop(job_id, None)
            # A failed call may have been billed too: keep what it reported.
            self._keep_cost(
                partial(
                    self._store.record_cost,
                    usage.usd,
                    usage.input_tokens,
                    usage.output_tokens,
                    job_id=job_id,
                )
            )

        media = None
        if result.data is not None:
            media = (
                result.data,
                result.mime or "application/octet-stream",
                result.ext or "bin",
            )
        completed = self._store.complete_job(
            job_id,
            kind=result.kind,
            text=result.text,
            media=media,
            width=result.width,
            height=result.height,
            duration_s=result.duration_s,
        )
        if completed and self._store.conversions.provider:
            await asyncio.to_thread(
                self._store.conversions.generated, result.kind.value, job_id=job_id
            )

    @staticmethod
    def _keep_cost(record: Callable[[], None]) -> None:
        """Our own bookkeeping: failing at it never fails the job."""
        try:
            record()
        except Exception:
            log.exception("could not record a cost")

    def _refund_unstarted(self, job_id: str) -> None:
        """A job canceled or deleted before it ever ran costs nothing."""
        try:
            job = self._store.get_job(job_id)
        except ApiError:  # deleted with its project
            self._store.refund_job(job_id)
            return
        if job.status == JobStatus.canceled and job.started_at is None:
            self._store.refund_job(job_id)

    def _request(self, job: Job) -> GenerationRequest:
        files = []
        sources = {}
        if (
            job.operation == Operation.video_generate
            and job.provider == Provider.openrouter
            and job.input.params.model.startswith("seedance")
            and not job.provider_task_id
            and job.provider_seed is None
        ):
            sources = self._store.output_models(
                [r.output_id for r in job.input.refs if r.kind == MediaKind.image], job.provider
            )
        for ref in job.input.refs:
            output = self._store.get_output(ref.output_id)
            if output.asset is not None:
                files.append(
                    ref_file(
                        self._store,
                        ref.node_id,
                        output.asset.id,
                        source_model=sources.get(output.id),
                    )
                )
        return GenerationRequest(
            operation=job.operation,
            text_image_names=job.input.text_image_names,
            prompt=job.input.prompt,
            params=job.input.params,
            files=files,
            provider=job.provider,
            end_user=hashlib.sha256(
                self._store.owner_of_project(job.project_id).encode()
            ).hexdigest()[:32],
            system=job.input.system,
            resume_task_id=job.provider_task_id,
            on_submitted=lambda task_id: self._store.set_provider_task_id(job.id, task_id),
            resume_seed=None if job.provider_task_id else job.provider_seed,
            resume_since=self._store.provider_sent_at(job.id)
            if job.provider_seed is not None
            else None,
            on_sending=lambda seed, at: self._store.set_provider_seed(job.id, seed, at),
            claimed=partial(self._store.task_claimed, other_than=job.id),
        )

    def _fail(self, job_id: str, message: str) -> None:
        failed = self._store.transition_job(
            job_id, JobStatus.failed, from_statuses=(JobStatus.running,), error=message
        )
        if failed is not None:
            log.warning(
                "generation failed: job=%s model=%s operation=%s: %s",
                job_id,
                failed.input.params.model or "default",
                failed.operation.value,
                message,
            )
            self._store.refund_job(job_id)
