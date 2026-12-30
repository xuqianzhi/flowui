"""Jobs: queueing, status changes and recording results."""

from __future__ import annotations

from ..contract import (
    ErrorCode,
    Job,
    JobInput,
    JobStatus,
    MediaKind,
    Node,
    Operation,
    Output,
    Provider,
)
from ..errors import ApiError
from ..files import delete_all
from ..ids import new_id
from .base import (
    ACTIVE,
    Db,
    _not_found,
    _ts,
    now,
)
from .media import asset_key


class _Abandoned(Exception):
    """The job stopped being 'running' before its result was recorded."""


class JobsMixin:
    """Jobs: queueing, status changes and recording results."""

    def get_job(self, job_id: str) -> Job:
        row = self._one("SELECT * FROM jobs WHERE id = ?", job_id)
        if not row:
            raise _not_found("job", job_id)
        return self._job(row)

    def output_models(self, output_ids: list[str], provider: Provider) -> dict[str, str]:
        """Models that made these takes on this provider, independent of later node edits."""
        if not output_ids:
            return {}
        rows = self._all(
            "SELECT o.id, j.input::json -> 'params' ->> 'model' AS model "
            "FROM outputs o JOIN jobs j ON j.id = o.job_id "
            "WHERE o.id = ANY(?) AND j.provider = ?",
            output_ids,
            provider.value,
        )
        return {r["id"]: r["model"] for r in rows}

    def active_job(self, node_id: str) -> Job | None:
        row = self._one(f"SELECT * FROM jobs WHERE node_id = ? AND status IN {ACTIVE}", node_id)
        return self._job(row) if row else None

    def job_ids_with_status(self, status: JobStatus) -> list[str]:
        rows = self._all(
            "SELECT id FROM jobs WHERE status = ? ORDER BY created_at", status.value
        )
        return [r["id"] for r in rows]

    def create_job(
        self,
        node: Node,
        provider: Provider,
        operation: Operation,
        job_input: JobInput,
        charge: str = "",
    ) -> Job:
        """Record a queued job, and with it what paid for it (`charge`)."""
        job_id = new_id("job")
        with self._tx() as db:
            # Checked inside the transaction so two quick clicks can't both queue.
            busy = db.execute(
                f"SELECT id FROM jobs WHERE node_id = ? AND status IN {ACTIVE}", (node.id,)
            ).fetchone()
            if busy:
                raise ApiError(
                    409,
                    ErrorCode.job_in_progress,
                    f"node {node.id} already has job {busy['id']} in progress",
                    {"job_id": busy["id"]},
                )
            db.execute(
                "INSERT INTO jobs (id, project_id, node_id, status, provider, operation, "
                "input, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id,
                    node.project_id,
                    node.id,
                    JobStatus.queued.value,
                    provider.value,
                    operation.value,
                    job_input.model_dump_json(
                        exclude=set() if job_input.text_image_names else {"text_image_names"}
                    ),
                    _ts(now()),
                ),
            )
            if charge:
                db.execute("UPDATE charges SET job_id = ? WHERE id = ?", (job_id, charge))
        return self.get_job(job_id)

    def task_claimed(self, task_id: str, other_than: str) -> bool:
        """Whether another job holds this provider request."""
        row = self._one(
            "SELECT 1 AS x FROM jobs WHERE provider_task_id = ? AND id <> ?",
            task_id,
            other_than,
        )
        return row is not None

    def transition_job(
        self,
        job_id: str,
        status: JobStatus,
        *,
        from_statuses: tuple[JobStatus, ...] = (),
        error: str | None = None,
    ) -> Job | None:
        """Move a job to `status` if it is currently in one of `from_statuses`.

        Returns the updated job, or None when it was not in an allowed state
        (e.g. it was cancelled meanwhile) or no longer exists.
        """
        allowed = tuple(s.value for s in from_statuses) or ACTIVE
        if status == JobStatus.queued:
            stamp = ""  # re-queued for a resume: keep started_at
        elif status == JobStatus.running:
            stamp = ", started_at = COALESCE(started_at, ?)"
        else:
            stamp = ", finished_at = ?"
        values = (status.value, error) + ((_ts(now()),) if stamp else ())
        with self._tx() as db:
            cur = db.execute(
                f"UPDATE jobs SET status = ?, error = ?{stamp} "
                "WHERE id = ? AND status = ANY(?)",
                (*values, job_id, list(allowed)),
            )
            if cur.rowcount == 0:
                return None
        return self.get_job(job_id)

    def set_provider_seed(self, job_id: str, seed: int, sent_at: float) -> None:
        """Saved just before a create request goes out (see billing_safety)."""
        with self._tx() as db:
            db.execute(
                "UPDATE jobs SET provider_seed = ?, sent_at = ? WHERE id = ?",
                (seed, sent_at, job_id),
            )

    def provider_sent_at(self, job_id: str) -> float | None:
        row = self._one("SELECT sent_at FROM jobs WHERE id = ?", job_id)
        return row["sent_at"] if row else None

    def set_provider_task_id(self, job_id: str, task_id: str) -> None:
        with self._tx() as db:
            db.execute("UPDATE jobs SET provider_task_id = ? WHERE id = ?", (task_id, job_id))

    def _select_output(self, db: Db, project_id: str, node_id: str, output_id: str) -> None:
        node = db.execute(
            "SELECT selected_output_id FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        db.execute("UPDATE nodes SET selected_output_id = ? WHERE id = ?", (output_id, node_id))
        if node and node["selected_output_id"] is None:
            self.sync_links(db, project_id)  # its step may be waiting to link it

    def complete_job(
        self,
        job_id: str,
        *,
        kind: MediaKind,
        text: str | None = None,
        media: tuple[bytes, str, str] | None = None,
        width: int | None = None,
        height: int | None = None,
        duration_s: float | None = None,
    ) -> tuple[Job, Output] | None:
        """Record a successful job: asset file, output, node's selected take.

        `media` is (bytes, mime, file extension). Returns None if the job was
        cancelled or deleted meanwhile; nothing is written then.
        """
        job = self.get_job(job_id)
        if job.status != JobStatus.running:
            return None
        output_id, ts = new_id("out"), _ts(now())
        asset_id, key, filename = None, None, None
        if media is not None:
            data, mime, ext = media
            asset_id = new_id("ast")
            filename = f"{asset_id}.{ext}"
            key = asset_key(filename)
            self.files.write(key, data, mime)
        try:
            with self._tx() as db:
                row = db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None or row["status"] != JobStatus.running.value:
                    raise _Abandoned
                if media is not None:
                    db.execute(
                        "INSERT INTO assets (id, project_id, kind, mime, filename, bytes, "
                        "width, height, duration_s, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            asset_id,
                            job.project_id,
                            kind.value,
                            mime,
                            filename,
                            len(data),
                            width,
                            height,
                            duration_s,
                            ts,
                        ),
                    )
                db.execute(
                    "INSERT INTO outputs (id, node_id, job_id, kind, text, asset_id, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        output_id,
                        job.node_id,
                        job_id,
                        kind.value,
                        text,
                        asset_id,
                        ts,
                    ),
                )
                self._select_output(db, job.project_id, job.node_id, output_id)
                db.execute(
                    "UPDATE jobs SET status = ?, output_id = ?, progress = 1, "
                    "finished_at = ? WHERE id = ?",
                    (JobStatus.succeeded.value, output_id, ts, job_id),
                )
        except _Abandoned:
            if key:
                delete_all(self.files, [key])
            return None
        except BaseException:
            if key:
                delete_all(self.files, [key])
            raise
        return self.get_job(job_id), self.get_output(output_id)
