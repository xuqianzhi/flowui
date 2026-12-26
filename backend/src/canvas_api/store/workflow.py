"""Running a project's workflow steps."""

from __future__ import annotations

from typing import NamedTuple

from ..contract import (
    Asset,
    Carry,
    ErrorCode,
    JobStatus,
    MediaKind,
    Node,
    NodeParams,
    NodeSource,
    Output,
    Position,
    Project,
    RunStatus,
    StepEntry,
    StepRun,
    TextParams,
    WorkflowDefinition,
    WorkflowStep,
    name_key,
)
from ..domain.mentions import (
    explicit_links,
    is_current_link,
    legacy_text_mentions,
    mentioned,
    to_valid_id,
)
from ..domain.workflow import (
    LAYOUT_DY,
    RunItem,
    column_layout,
    row_y,
    step_by_key,
)
from ..errors import ApiError
from ..files import delete_all
from ..ids import new_id
from .base import (
    ACTIVE,
    Db,
    _dt,
    _not_found,
    _ts,
    now,
)
from .media import _ext


def is_empty(node: Node) -> bool:
    """Nothing in it yet: no prompt and no result. A step's run fills these."""
    return not node.prompt.strip() and node.selected_output_id is None


def check_slot_kind(node: Node, step: WorkflowStep) -> None:
    if node.kind != step.kind:
        raise ApiError(
            409,
            ErrorCode.workflow_blocked,
            "This step changed type. Remove its old empty nodes and add them again.",
            {"reason": "slot_kind"},
        )


class StepFile(NamedTuple):
    """An uploaded material, as the file to give a step's node."""

    asset: Asset
    key: str  # where its bytes are stored
    material_id: str


class WorkflowMixin:
    """Running a project's workflow steps."""

    def list_runs(self, project_id: str) -> list[StepRun]:
        rows = self._all(
            "SELECT * FROM step_runs WHERE project_id = ? ORDER BY step", project_id
        )
        return [
            StepRun(
                step=r["step"],
                prompt=r["prompt"],
                count=r["count"],
                status=r["status"],
                error=r["error"],
                updated_at=_dt(r["updated_at"]),
                manual=bool(r["manual"]),
            )
            for r in rows
        ]

    def start_run(self, project_id: str, key: str, count: int) -> None:
        """Keep the last successful instruction until the new results commit."""
        with self._tx() as db:
            row = db.execute(
                "SELECT status FROM step_runs WHERE project_id = ? AND step = ?",
                (project_id, key),
            ).fetchone()
            if row and row["status"] == RunStatus.running.value:
                raise ApiError(409, ErrorCode.workflow_locked, "this step is already running")
            db.execute(
                "INSERT INTO step_runs (project_id, step, prompt, count, updated_at, status, "
                "error) VALUES (?, ?, '', ?, ?, 'running', NULL) ON CONFLICT "
                "(project_id, step) DO UPDATE SET count = excluded.count, "
                "updated_at = excluded.updated_at, status = 'running', error = NULL, "
                "manual = FALSE",
                (project_id, key, count, _ts(now())),
            )

    def fail_run(self, project_id: str, key: str, error: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE step_runs SET status = 'failed', error = ?, updated_at = ? "
                "WHERE project_id = ? AND step = ? AND status = 'running'",
                (error, _ts(now()), project_id, key),
            )

    def fail_interrupted_runs(self) -> None:
        """Runs cut off by a restart (the model call is lost)."""
        with self._tx() as db:
            db.execute(
                "UPDATE step_runs SET status = 'failed', error = ?, updated_at = ? "
                "WHERE status = 'running'",
                ("interrupted by a server restart; run it again", _ts(now())),
            )

    def step_nodes(self, project_id: str, key: str) -> list[Node]:
        rows = self._all(
            "SELECT * FROM nodes WHERE project_id = ? AND workflow_step = ? "
            "AND deleted_at IS NULL ORDER BY workflow_item, created_at",
            project_id,
            key,
        )
        return [self._node(r) for r in rows]

    def place_step_nodes(self, project_id: str) -> None:
        """A step with a default count starts with that many empty nodes. Only
        a step never run or counted gets them, so deleted ones stay deleted."""
        workflow = self.get_project(project_id).workflow
        counted = [step for step in workflow.steps if step.count]
        if not counted:
            return
        started = {run.step for run in self.list_runs(project_id)}
        for step in counted:
            if step.key in started:
                continue
            # Not an edit of the project: opening it doesn't move it up the list.
            with self._tx() as db:
                if self._mark_step(db, project_id, step.key, step.count):
                    self._add_empty_nodes(db, project_id, workflow, step, step.count)

    def set_step_count(self, project_id: str, key: str, count: int) -> None:
        """Give a step `count` nodes, by adding empty ones or removing its
        last empty ones. Nodes with something in them are never removed here
        (409 if `count` is fewer than those)."""
        workflow = self.get_project(project_id).workflow
        step = step_by_key(workflow, key)
        if step is None:
            raise _not_found("workflow step", key)
        with self._tx() as db:
            self._check_not_running(db, project_id, key)
            nodes = self.step_nodes(project_id, key)
            empty = [n.id for n in nodes if is_empty(n)]
            if count < len(nodes) - len(empty):
                raise ApiError(
                    409,
                    ErrorCode.workflow_blocked,
                    "only empty nodes are removed this way; delete the others first",
                )
            self._mark_step(db, project_id, key, count)
            if count > len(nodes):
                self._add_empty_nodes(db, project_id, workflow, step, count - len(nodes))
            elif count < len(nodes):
                self._remove_workflow_nodes(db, empty[count - len(nodes) :])
            self.sync_links(db, project_id)
            self._touch_project(db, project_id)

    @staticmethod
    def _check_not_running(db: Db, project_id: str, key: str) -> None:
        running = db.execute(
            "SELECT 1 FROM step_runs WHERE project_id = ? AND step = ? AND status = ?",
            (project_id, key, RunStatus.running.value),
        ).fetchone()
        if running:
            raise ApiError(409, ErrorCode.workflow_locked, "this step is running")

    @staticmethod
    def _mark_step(db: Db, project_id: str, key: str, count: int) -> bool:
        """Record that a step has been given nodes; False if it already was."""
        row = db.execute(
            "INSERT INTO step_runs (project_id, step, prompt, count, updated_at) "
            "VALUES (?, ?, '', ?, ?) ON CONFLICT (project_id, step) DO NOTHING "
            "RETURNING step",
            (project_id, key, count, _ts(now())),
        ).fetchone()
        return row is not None

    def _add_empty_nodes(
        self,
        db: Db,
        project_id: str,
        workflow: WorkflowDefinition,
        step: WorkflowStep,
        count: int,
    ) -> None:
        """`count` more nodes for a step, with no ID, prompt or result, under
        the ones it has."""
        placed = [n.position for n in self.step_nodes(project_id, step.key)]
        if placed:
            x, y = placed[0].x, max(p.y for p in placed) + LAYOUT_DY
        else:
            x, y = self._make_column(db, project_id, workflow, step.key), row_y(0)
        # Past deleted nodes' numbers too, so undoing a delete doesn't tie.
        last = db.execute(
            "SELECT COALESCE(MAX(workflow_item), 0) AS last FROM nodes "
            "WHERE project_id = ? AND workflow_step = ?",
            (project_id, step.key),
        ).fetchone()["last"]
        [settings] = self._new_params(project_id, step.kind, None)
        for index in range(count):
            position = Position(x=x, y=y + index * LAYOUT_DY)
            self._insert_step_node(db, project_id, step, last + index + 1, position, settings)

    @staticmethod
    def _insert_step_node(
        db: Db,
        project_id: str,
        step: WorkflowStep,
        item: int,
        position: Position,
        params: NodeParams,
        name: str = "",
        prompt: str = "",
    ) -> str:
        """A new node of a step, the `item`-th, without a take."""
        node_id, ts = new_id("nod"), _ts(now())
        db.execute(
            "INSERT INTO nodes (id, project_id, kind, title, position, size, prompt, "
            "params, selected_output_id, created_at, updated_at, workflow_step, "
            "workflow_item) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, NULL, ?, ?, ?, ?)",
            (
                node_id,
                project_id,
                step.kind.value,
                name,
                position.model_dump_json(),
                prompt,
                params.model_dump_json(),
                ts,
                ts,
                step.key,
                item,
            ),
        )
        return node_id

    def fill_step_nodes(
        self,
        project_id: str,
        key: str,
        node_ids: list[str],
        items: list[RunItem],
        prompt: str,
        text_model: str | None = None,
    ) -> None:
        """Finish a run of a step's empty nodes: one item into each of
        `node_ids` that is still there and empty (a text step's as its take,
        an image or video step's as its prompt). A node without an ID gets
        the item's name, and a video's the item's length."""
        step = step_by_key(self.get_project(project_id).workflow, key)
        if step is None:
            raise _not_found("workflow step", key)
        text_step = step.kind == MediaKind.text
        with self._tx() as db:
            texts, names = [i.text for i in items], [i.name for i in items]
            titles = self._step_names(db, project_id, key, texts, names, media=not text_step)
            nodes = {n.id: n for n in self.step_nodes(project_id, key) if is_empty(n)}
            for index, (node_id, item) in enumerate(zip(node_ids, items, strict=False)):
                node = nodes.get(node_id)
                if node is None:
                    continue
                check_slot_kind(node, step)
                params = (
                    TextParams(model=text_model) if text_step and text_model else node.params
                )
                if item.seconds is not None:
                    params = params.model_copy(update={"duration_s": item.seconds})
                db.execute(
                    "UPDATE nodes SET title = ?, prompt = ?, params = ?, updated_at = ? "
                    "WHERE id = ?",
                    (
                        node.name or titles[index],
                        (item.prompt or "") if text_step else item.text,
                        params.model_dump_json(),
                        _ts(now()),
                        node_id,
                    ),
                )
                if text_step:
                    self._insert_text_take(db, node_id, item.text)
            db.execute(
                "UPDATE step_runs SET prompt = ?, status = ?, error = NULL, updated_at = ? "
                "WHERE project_id = ? AND step = ?",
                (prompt, RunStatus.done.value, _ts(now()), project_id, key),
            )
            self.sync_links(db, project_id)
            self._touch_project(db, project_id)

    def node_inputs(self, node: Node) -> list[tuple[Node, Output]]:
        """What a node is generated from: the nodes its prompt mentions, and,
        through a workflow edge (kept on existing data), its source's image or
        video (a text source already became the prompt). Fails with
        ``missing_ref_output`` while one has no output."""
        inputs = []
        for edge in self.incoming_edges(node.id):
            source = self.get_node(edge.source_node_id)
            if not is_current_link(source.name, source.kind, node.kind, node.prompt):
                continue
            if source.selected_output_id is None:
                raise ApiError(
                    409,
                    ErrorCode.missing_ref_output,
                    f"referenced node {source.id} has no output yet; generate it first",
                    {"node_id": source.id},
                )
            output = self.get_output(source.selected_output_id)
            if edge.workflow and output.kind == MediaKind.text:
                continue
            inputs.append((source, output))
        return inputs

    def mentioned_nodes(
        self, project_id: str, text: str, target: MediaKind | None = None
    ) -> list[tuple[Node, Output]]:
        """The nodes `text` mentions by ID, in order, with their chosen takes
        (those with none are left out)."""
        return self.mentioned_groups(project_id, [text], target)[0]

    def mentioned_groups(
        self, project_id: str, texts: list[str], target: MediaKind | None = None
    ) -> list[list[tuple[Node, Output]]]:
        """Fetch the union once, returning each assignment's original order."""
        with self._conn() as db:
            ids = self._id_map(db, project_id, target)
        groups = [mentioned(text, ids) for text in texts]
        found = set().union(*groups)
        if not found:
            return [[] for _ in texts]
        marks = ", ".join("?" * len(found))
        rows = self._all(
            f"SELECT * FROM nodes WHERE id IN ({marks}) AND deleted_at IS NULL "
            "AND selected_output_id IS NOT NULL",
            *found,
        )
        nodes = {r["id"]: self._node(r) for r in rows}
        outputs = self.outputs_by_id([n.selected_output_id for n in nodes.values()])
        return [
            [
                (nodes[i], outputs[nodes[i].selected_output_id])
                for i in group
                if i in nodes and nodes[i].selected_output_id in outputs
            ]
            for group in groups
        ]

    def carried_forward(self, project: Project, key: str) -> list[tuple[str, Node, Output]]:
        """What earlier steps settled on, for a run (or AI edit) of step `key`:
        (step name, node, its chosen take) for each earlier step's results
        that have one, in step order, for the steps that carry all (see
        Carry). Steps that carry nothing aren't even read."""
        steps = project.workflow.steps
        index = next((i for i, s in enumerate(steps) if s.key == key), None)
        if index is None:
            return []
        earlier = [s for s in steps[:index] if s.carry == Carry.all]
        if not earlier:
            return []
        marks = ", ".join("?" * len(earlier))
        rows = self._all(
            f"SELECT * FROM nodes WHERE project_id = ? AND workflow_step IN ({marks}) "
            "AND deleted_at IS NULL AND selected_output_id IS NOT NULL "
            "ORDER BY workflow_item, created_at",
            project.id,
            *(s.key for s in earlier),
        )
        by_step: dict[str, list[Node]] = {}
        for r in rows:
            by_step.setdefault(r["workflow_step"], []).append(self._node(r))
        chosen = [(s.name, n) for s in earlier for n in by_step.get(s.key, [])]
        outputs = self.outputs_by_id([n.selected_output_id for _, n in chosen])
        return [
            (name, n, outputs[n.selected_output_id])
            for name, n in chosen
            if n.selected_output_id in outputs
        ]

    def node_kinds(self, project_id: str) -> dict[str, str]:
        return {
            r["title"]: r["kind"]
            for r in self._all(
                "SELECT title, kind FROM nodes WHERE project_id = ? AND deleted_at IS NULL "
                "AND title != ''",
                project_id,
            )
        }

    def legacy_video_prompt(self, project_id: str, text: str) -> str:
        """v1 clients still insert bare text IDs via their picker."""
        return explicit_links(text, legacy_text_mentions(text, self.node_kinds(project_id)))

    def _step_names(
        self,
        db: Db,
        project_id: str,
        key: str,
        items: list[str],
        given: list[str | None] | None,
        media: bool,
    ) -> list[str]:
        """IDs for a step's new nodes (its old ones already gone): each the
        name the model gave, made valid and short, else ``<step>_<n>``; then
        ``_2``, ``_3``... while it's taken, ignoring case.

        In an image or video step, a node whose ID is written in a sibling's
        prompt would be that sibling's input before it has an output, and
        the sibling's generation would fail: it gets its number added
        (``怪人`` -> ``怪人_1``)."""
        taken = self._names_in_use(db, project_id, None)
        names = step_names(key, given or [None] * len(items), taken)
        if media and len(items) > 1:
            ids = {**self._id_map(db, project_id), **{n: f"#{i}" for i, n in enumerate(names)}}
            for index, name in enumerate(names):
                if any(
                    f"#{index}" in mentioned(item, ids)
                    for other, item in enumerate(items)
                    if other != index
                ):
                    taken.discard(name_key(name))
                    names[index] = _free(f"{name}_{index + 1}", taken)
        return names

    def replace_step_nodes(
        self,
        project_id: str,
        key: str,
        prompt: str,
        items: list[str],
        count: int,
        names: list[str | None] | None = None,
        files: list[StepFile] | None = None,
        manual: bool = False,
        params: list[NodeParams | None] | None = None,
        prompts: list[str] | None = None,
    ) -> list[str]:
        """Replace a step's nodes with one per item: a text step's nodes hold
        the item as their take and `prompts` as assignments within the step.
        An image or video step's nodes get it as
        their prompt (to be generated), or, with `files` (an asset and its
        file's key per item), a copy of that file as their take instead. `names` are
        the IDs given to the items (see _step_names). `manual`: completed by
        hand (the run's prompt is then left as it was). `params`: each
        node's settings (None: the defaults). Returns the ids of jobs cancelled
        with the old nodes."""
        written: list[str] = []
        try:
            return self._replace_step_nodes(
                project_id,
                key,
                prompt,
                items,
                count,
                names,
                files,
                manual,
                params,
                written,
                prompts,
            )
        except BaseException:
            delete_all(self.files, written)
            raise

    def _replace_step_nodes(
        self,
        project_id: str,
        key: str,
        prompt: str,
        items: list[str],
        count: int,
        names: list[str | None] | None,
        files: list[StepFile] | None,
        manual: bool,
        params: list[NodeParams | None] | None,
        written: list[str],
        prompts: list[str] | None = None,
    ) -> list[str]:
        project = self.get_project(project_id)
        wf = project.workflow
        step = step_by_key(wf, key)
        if step is None:
            raise _not_found("workflow step", key)
        with self._tx() as db:
            if manual:
                self._check_not_running(db, project_id, key)
            old = [
                r["id"]
                for r in db.execute(
                    "SELECT id FROM nodes WHERE project_id = ? AND workflow_step = ? "
                    "AND deleted_at IS NULL",
                    (project_id, key),
                )
            ]
            active = self._remove_workflow_nodes(db, old)
            titles = self._step_names(
                db, project_id, key, items, names, media=step.kind != MediaKind.text
            )
            x = self._make_column(db, project_id, wf, key)
            given = [params[i] if params else None for i in range(len(items))]
            all_settings = self._new_params(project_id, step.kind, *given)
            for index, item in enumerate(items):
                text_step = step.kind == MediaKind.text
                file = files[index] if files else None
                if text_step:
                    node_prompt = prompts[index] if prompts else ""
                else:
                    node_prompt = "" if file else item
                node_id = self._insert_step_node(
                    db,
                    project_id,
                    step,
                    index + 1,
                    Position(x=x, y=row_y(index)),
                    all_settings[index],
                    titles[index],
                    node_prompt,
                )
                if text_step:
                    self._insert_text_take(db, node_id, item)
                elif file is not None:
                    written.append(
                        self._insert_file_take(db, project_id, node_id, file.asset, file.key)
                    )
                    self._set_material(db, node_id, file.material_id)
            # By hand, the last run's prompt stays (for running it again).
            keep = "step_runs.prompt" if manual else "excluded.prompt"
            db.execute(
                "INSERT INTO step_runs (project_id, step, prompt, count, updated_at, status, "
                "error, manual) VALUES (?, ?, ?, ?, ?, ?, NULL, ?) "
                "ON CONFLICT (project_id, step) "
                f"DO UPDATE SET prompt = {keep}, count = excluded.count, "
                "updated_at = excluded.updated_at, status = excluded.status, error = NULL, "
                "manual = excluded.manual",
                (
                    project_id,
                    key,
                    prompt,
                    count,
                    _ts(now()),
                    RunStatus.done.value,
                    manual,
                ),
            )
            self.sync_links(db, project_id)
            self._touch_project(db, project_id)
        return active

    def _make_column(
        self, db: Db, project_id: str, workflow: WorkflowDefinition, key: str
    ) -> float:
        """Where step `key`'s new nodes go, pushing later steps' columns right
        of it (see column_layout)."""
        rows = db.execute(
            "SELECT id, workflow_step, position FROM nodes WHERE project_id = ? "
            "AND workflow_step IS NOT NULL AND workflow_step != ? AND deleted_at IS NULL",
            (project_id, key),
        ).fetchall()
        nodes = [
            (r["id"], r["workflow_step"], Position.model_validate_json(r["position"]))
            for r in rows
        ]
        placed: dict[str, list[float]] = {}
        for _, step, position in nodes:
            placed.setdefault(step, []).append(position.x)
        column, shifts = column_layout(workflow, key, placed)
        ts = _ts(now())
        for node_id, step, position in nodes:
            if shift := shifts.get(step):
                moved = Position(x=position.x + shift, y=position.y)
                db.execute(
                    "UPDATE nodes SET position = ?, updated_at = ? WHERE id = ?",
                    (moved.model_dump_json(), ts, node_id),
                )
        return column

    def _remove_workflow_nodes(self, db: Db, node_ids: list[str]) -> list[str]:
        """Soft-delete a step's old nodes (and their edges); returns the ids
        of jobs that were active on them."""
        ts = _ts(now())
        active: list[str] = []
        for node_id in node_ids:
            active += [
                r["id"]
                for r in db.execute(
                    f"SELECT id FROM jobs WHERE node_id = ? AND status IN {ACTIVE}", (node_id,)
                )
            ]
            db.execute(
                f"UPDATE jobs SET status = ?, error = ?, finished_at = ? "
                f"WHERE node_id = ? AND status IN {ACTIVE}",
                (JobStatus.canceled.value, "its step was run again", ts, node_id),
            )
            db.execute(
                "UPDATE edges SET deleted_at = ? WHERE deleted_at IS NULL "
                "AND (source_node_id = ? OR target_node_id = ?)",
                (ts, node_id, node_id),
            )
            db.execute("UPDATE nodes SET deleted_at = ? WHERE id = ?", (ts, node_id))
        return active

    @staticmethod
    def _insert_text_take(db: Db, node_id: str, text: str) -> str:
        """A take made without a job (a run's result, hand-written, or
        applied); it becomes the node's selected take."""
        output_id = new_id("out")
        db.execute(
            "INSERT INTO outputs (id, node_id, job_id, kind, text, asset_id, created_at) "
            "VALUES (?, ?, NULL, 'text', ?, NULL, ?)",
            (output_id, node_id, text, _ts(now())),
        )
        db.execute(
            "UPDATE nodes SET selected_output_id = ?, updated_at = ? WHERE id = ?",
            (output_id, _ts(now()), node_id),
        )
        return output_id

    def _insert_file_take(
        self, db: Db, project_id: str, node_id: str, asset: Asset, source: str
    ) -> str:
        """A copy of an uploaded file as the node's take, selected. Returns
        the key of the file written."""
        asset_id, key = self._insert_asset(
            db,
            project_id,
            asset.kind,
            asset.mime,
            _ext(source),
            asset.bytes,
            asset.width,
            asset.height,
            asset.duration_s,
            copy_from=source,
        )
        output_id, ts = new_id("out"), _ts(now())
        db.execute(
            "INSERT INTO outputs (id, node_id, job_id, kind, text, asset_id, created_at) "
            "VALUES (?, ?, NULL, ?, NULL, ?, ?)",
            (output_id, node_id, asset.kind.value, asset_id, ts),
        )
        db.execute(
            "UPDATE nodes SET selected_output_id = ?, updated_at = ? WHERE id = ?",
            (output_id, ts, node_id),
        )
        return key

    def complete_step(self, project_id: str, key: str, entries: list[StepEntry]) -> list[str]:
        """A step's nodes from the user's own results (see StepCompleteRequest):
        nothing is generated. Returns the ids of jobs cancelled with the old
        nodes."""
        step = step_by_key(self.get_project(project_id).workflow, key)
        if step is None:
            raise _not_found("workflow step", key)
        files: list[StepFile] = []
        for n, entry in enumerate(entries, start=1):
            if step.kind == MediaKind.text:
                if entry.text is None or not entry.text.strip():
                    raise ApiError(422, ErrorCode.validation_error, f"result {n}: write text")
                continue
            if entry.material_id is None:
                raise ApiError(
                    422, ErrorCode.validation_error, f"result {n}: upload a {step.kind.value}"
                )
            material = self.get_material(entry.material_id)
            if material.project_id != project_id:
                raise _not_found("material", entry.material_id)
            if material.asset.kind != step.kind:
                raise ApiError(
                    422,
                    ErrorCode.validation_error,
                    f"result {n}: this step takes a {step.kind.value}, "
                    f"not a {material.asset.kind.value}",
                )
            files.append(StepFile(*self.asset_file(material.asset.id), material.id))
        return self.replace_step_nodes(
            project_id,
            key,
            "",
            [(e.text or "").strip() for e in entries],
            len(entries),
            names=[e.id for e in entries],
            files=files or None,
            manual=True,
        )

    def add_text_take(self, node_id: str, text: str) -> Output:
        """A hand-written (or applied) take for a text node."""
        node = self.get_node(node_id)
        if node.kind != MediaKind.text or node.source != NodeSource.generate:
            raise ApiError(409, ErrorCode.not_generatable, "only text nodes take written text")
        text = text.strip()
        if not text:
            raise ApiError(422, ErrorCode.validation_error, "the text is empty")
        with self._tx() as db:
            output_id = self._insert_text_take(db, node_id, text)
            if node.workflow_step:
                db.execute("UPDATE nodes SET edited = TRUE WHERE id = ?", (node_id,))
            self._touch_project(db, node.project_id)
        return self.get_output(output_id)


# The most of a model-given name that is kept.
GIVEN_NAME_MAX = 24


def step_names(key: str, given: list[str | None], taken: set[str]) -> list[str]:
    """Assign the same unique IDs before generation and inside the save transaction."""
    return [
        _free(_clean_name(name) or f"{key}_{index}", taken)
        for index, name in enumerate(given, 1)
    ]


def _clean_name(name: str | None) -> str:
    """A model-given name as a valid ID ("" if nothing usable is left)."""
    if not name or not name.strip():
        return ""
    cleaned = to_valid_id(name)[:GIVEN_NAME_MAX].strip("_-")
    return "" if cleaned == "node" and name.strip().lower() != "node" else cleaned


def _free(wanted: str, taken: set[str]) -> str:
    """`wanted`, or `wanted_2`, `wanted_3`...: the first not in `taken`
    (which it is then added to)."""
    candidate, n = wanted, 1
    while name_key(candidate) in taken:
        n += 1
        candidate = f"{wanted}_{n}"
    taken.add(name_key(candidate))
    return candidate
