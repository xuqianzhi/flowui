"""Nodes, their IDs, edges, links that follow prompts, delete and restore."""

from __future__ import annotations

from datetime import timedelta

from ..contract import (
    Edge,
    ErrorCode,
    JobStatus,
    MediaKind,
    Node,
    NodeCreate,
    NodeDefaults,
    NodeMove,
    NodeParams,
    NodeSource,
    NodeUpdate,
    Output,
    default_params,
    name_key,
    normalize_name,
)
from ..domain.mentions import (
    ID_RULE,
    is_current_link,
    is_valid_id,
    mentioned,
    prompt_key,
    remove_mentions,
    replace_mentions,
    to_valid_id,
)
from ..errors import ApiError
from ..ids import new_id
from .base import (
    ACTIVE,
    PURGE_AFTER,
    WORKFLOW_HANDLE,
    Db,
    Row,
    _not_found,
    _ts,
    now,
)
from .media import asset_key


def _awaits_output(step: str | None, output_id: str | None, target_step: str | None) -> bool:
    """Whether a node (`step`, `output_id`) can't be linked into one of
    `target_step` yet: it is of that same step and has no output."""
    return bool(step) and step == target_step and output_id is None


def _prompt_maps(rows: list[Row]) -> tuple[dict[str, str], dict[str, str]]:
    ids = {r["title"]: r["id"] for r in rows if r["title"]}
    video_ids = {
        prompt_key(r["title"], r["kind"], MediaKind.video): r["id"] for r in rows if r["title"]
    }
    return ids, video_ids


class GraphMixin:
    """Nodes, their IDs, edges, links that follow prompts, delete and restore."""

    def get_node(self, node_id: str) -> Node:
        row = self._one("SELECT * FROM nodes WHERE id = ? AND deleted_at IS NULL", node_id)
        if not row:
            raise _not_found("node", node_id)
        return self._node(row)

    def node_defaults(self, project_id: str) -> NodeDefaults:
        """What the project's collection starts new nodes with."""
        row = self._one(
            "SELECT c.node_defaults FROM projects p "
            "JOIN collections c ON c.id = p.collection_id WHERE p.id = ?",
            project_id,
        )
        return NodeDefaults.model_validate_json(row["node_defaults"])

    def _new_params(
        self, project_id: str, kind: MediaKind, *given: NodeParams | None
    ) -> list[NodeParams]:
        """Settings for new nodes, one per item of `given`: it, with whatever
        it doesn't say taken from the collection's defaults."""
        row = self._one(
            "SELECT c.owner_id, c.default_video_ratio, c.node_defaults FROM projects p "
            "JOIN collections c ON c.id = p.collection_id WHERE p.id = ?",
            project_id,
        )
        collection = NodeDefaults.model_validate_json(row["node_defaults"])
        defaults = getattr(collection, kind.value).model_dump()
        if kind == MediaKind.video:
            defaults["ratio"] = row["default_video_ratio"]
        # Recheck inherited settings once per batch. The owner may have changed plans.
        catalog = self.billing_catalog
        if catalog and any(p is None or "model" not in p.model_fields_set for p in given):
            plan = self.account_plan(row["owner_id"])
            allowed = catalog.allowed(plan.models)
            defaults["model"] = catalog.inherited_model(defaults["model"], allowed)
            if kind == MediaKind.video and not defaults["model"]:
                video = catalog.default(kind, allowed)
                if video.ratios and defaults["ratio"] not in video.ratios:
                    defaults.pop("ratio")
                if plan.resolutions and defaults["resolution"] not in plan.resolutions:
                    defaults.pop("resolution")
        result = []
        for params in (g or default_params(kind) for g in given):
            unset = {k: v for k, v in defaults.items() if k not in params.model_fields_set}
            result.append(params.model_copy(update=unset))
        return result

    def create_node(self, project_id: str, body: NodeCreate) -> Node:
        self.get_project(project_id)
        node_id, ts = new_id("nod"), _ts(now())
        name = normalize_name(body.name)
        with self._tx() as db:
            params = self._new_params(project_id, body.kind, body.params)[0]
            self._check_name_free(db, project_id, name, None)
            db.execute(
                "INSERT INTO nodes (id, project_id, kind, title, position, size, prompt, "
                "params, selected_output_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                (
                    node_id,
                    project_id,
                    body.kind.value,
                    name or "",
                    body.position.model_dump_json(),
                    body.size.model_dump_json() if body.size else None,
                    body.prompt,
                    params.model_dump_json(),
                    ts,
                    ts,
                ),
            )
            self.sync_links(db, project_id)
            self._touch_project(db, project_id)
        return self.get_node(node_id)

    def move_nodes(self, project_id: str, moves: list[NodeMove]) -> list[Node]:
        """Move several of a project's nodes in one transaction: all of them,
        or (a node missing, or in another project) none. One query moves them
        and one reads them back, however many there are."""
        ts = _ts(now())
        positions = {m.node_id: m.position.model_dump_json() for m in moves}  # the last wins
        rows = ", ".join("(?, ?)" for _ in positions)
        with self._tx() as db:
            done = db.execute(
                "UPDATE nodes SET position = v.position, updated_at = ? "
                f"FROM (VALUES {rows}) AS v(id, position) "
                "WHERE nodes.id = v.id AND nodes.project_id = ? AND nodes.deleted_at IS NULL",
                (ts, *(x for pair in positions.items() for x in pair), project_id),
            )
            if done.rowcount != len(positions):
                alive = {
                    r["id"]
                    for r in db.execute(
                        "SELECT id FROM nodes WHERE project_id = ? AND deleted_at IS NULL",
                        (project_id,),
                    )
                }
                raise _not_found("node", next(i for i in positions if i not in alive))
            self._touch_project(db, project_id)
        marks = ", ".join("?" * len(positions))
        found = {
            r["id"]: self._node(r)
            for r in self._all(f"SELECT * FROM nodes WHERE id IN ({marks})", *positions)
        }
        return [found[m.node_id] for m in moves]

    def update_node(self, node_id: str, body: NodeUpdate) -> Node:
        node = self.get_node(node_id)
        changes = body.model_fields_set
        if node.source == NodeSource.upload and (
            (body.kind is not None and body.kind != node.kind) or body.params is not None
        ):
            raise ApiError(
                422,
                ErrorCode.validation_error,
                "an uploaded node's kind and settings come from its file",
            )
        if node.workflow_step and body.kind is not None and body.kind != node.kind:
            raise ApiError(
                409,
                ErrorCode.workflow_locked,
                "a workflow node's kind is set by its step",
                {"node_id": node_id},
            )
        name = normalize_name(body.name) if "name" in changes else node.name
        kind = body.kind or node.kind
        if body.params is not None:
            params = body.params
        elif kind != node.kind:
            [params] = self._new_params(node.project_id, kind, None)
        else:
            params = node.params
        if params.kind != kind:
            raise ApiError(
                422,
                ErrorCode.validation_error,
                f"params.kind {params.kind!r} does not match node kind {kind.value!r}",
            )

        white_model = node.white_model_id if kind == MediaKind.video else None
        if "white_model_id" in changes and body.white_model_id != node.white_model_id:
            white_model = body.white_model_id
            if white_model is not None:
                self._check_white_model(node, kind, white_model)

        selected = node.selected_output_id
        if "selected_output_id" in changes:
            selected = body.selected_output_id
            if selected is not None:
                output = self._one(
                    "SELECT kind FROM outputs WHERE id = ? AND node_id = ?", selected, node_id
                )
                if not output:
                    raise ApiError(
                        422,
                        ErrorCode.validation_error,
                        f"output {selected} is not a take of node {node_id}",
                    )
        if selected is not None:
            row = self._one("SELECT kind FROM outputs WHERE id = ?", selected)
            if row is None or row["kind"] != kind.value:
                selected = None

        size = body.size if "size" in changes else node.size
        prompt = body.prompt if body.prompt is not None else node.prompt
        # A workflow node's prompt changed after its run made it.
        edited = node.edited or (node.workflow_step is not None and prompt != node.prompt)
        with self._tx() as db:
            if "name" in changes:
                self._check_name_free(db, node.project_id, name, node_id)
                if node.name and name and name != node.name:
                    self._rename_mentions(db, node, name)
            db.execute(
                "UPDATE nodes SET kind = ?, title = ?, position = ?, size = ?, prompt = ?, "
                "params = ?, white_model_id = ?, selected_output_id = ?, edited = ?, "
                "updated_at = ? WHERE id = ?",
                (
                    kind.value,
                    name or "",
                    (body.position or node.position).model_dump_json(),
                    size.model_dump_json() if size else None,
                    prompt,
                    params.model_dump_json(),
                    white_model,
                    selected,
                    edited,
                    _ts(now()),
                    node_id,
                ),
            )
            self.sync_links(db, node.project_id)
            self._touch_project(db, node.project_id)
        return self.get_node(node_id)

    def _check_white_model(self, node: Node, kind: MediaKind, white_model_id: str) -> None:
        """Raise unless `node` (as a `kind` node) can copy that node's motion."""
        from ..domain.graph import would_create_cycle  # avoid an import cycle

        def refuse(why: str) -> ApiError:
            return ApiError(
                422, ErrorCode.validation_error, why, {"white_model_id": white_model_id}
            )

        if not self.get_project(node.project_id).white_model_reference:
            raise refuse("white model references are turned off in the collection's settings")
        if node.source != NodeSource.generate or kind != MediaKind.video:
            raise refuse("only a generated video node takes a white model")
        source = self.get_node(white_model_id)
        if source.project_id != node.project_id or source.kind != MediaKind.video:
            raise refuse("a white model must be a video node of the same project")
        if would_create_cycle(self.project_edges(node.project_id), source.id, node.id):
            raise ApiError(
                409, ErrorCode.cycle, "that video is made from this node, so it can't guide it"
            )

    @staticmethod
    def _names_in_use(db: Db, project_id: str, exclude_id: str | None) -> set[str]:
        rows = db.execute(
            "SELECT id, title FROM nodes WHERE project_id = ? AND deleted_at IS NULL "
            "AND title != ''",
            (project_id,),
        )
        return {name_key(r["title"]) for r in rows if r["id"] != exclude_id}

    def _check_name_free(
        self, db: Db, project_id: str, name: str | None, node_id: str | None
    ) -> None:
        if name and not is_valid_id(name):
            raise ApiError(422, ErrorCode.validation_error, ID_RULE, {"name": name})
        if name and name_key(name) in self._names_in_use(db, project_id, node_id):
            raise ApiError(
                409,
                ErrorCode.duplicate_name,
                f"another node already has the ID “{name}”",
                {"name": name},
            )

    def _unique_name(self, db: Db, project_id: str, wanted: str, node_id: str | None) -> str:
        """`wanted` as a valid ID, or `wanted_2`, `wanted_3`... whichever is free."""
        base = wanted if is_valid_id(wanted) else to_valid_id(wanted)
        taken = self._names_in_use(db, project_id, node_id)
        candidate, n = base, 1
        while name_key(candidate) in taken:
            n += 1
            candidate = f"{base}_{n}"
        return candidate

    @staticmethod
    def _id_map(db: Db, project_id: str, target: str | None = None) -> dict[str, str]:
        """Every live node's ID -> node id."""
        rows = db.execute(
            "SELECT id, title, kind FROM nodes WHERE project_id = ? AND deleted_at IS NULL "
            "AND title != ''",
            (project_id,),
        )
        return {prompt_key(r["title"], r["kind"], target): r["id"] for r in rows}

    def _rename_mentions(self, db: Db, source: Node, new: str) -> None:
        project_id = source.project_id
        rows = db.execute(
            "SELECT id, title, kind, prompt FROM nodes WHERE project_id = ? "
            "AND deleted_at IS NULL",
            (project_id,),
        ).fetchall()
        ids, video_ids = _prompt_maps(rows)

        def rename(text: str, kind: str) -> str:
            keys = video_ids if kind == MediaKind.video else ids
            key = prompt_key(new, source.kind, kind)
            return replace_mentions(
                text, keys, lambda node, raw: key if node == source.id else raw
            )

        for row in rows:
            prompt = rename(row["prompt"], row["kind"])
            if prompt != row["prompt"]:
                db.execute("UPDATE nodes SET prompt = ? WHERE id = ?", (prompt, row["id"]))

        steps = {s.key: s.kind for s in self.get_project(project_id).workflow.steps}
        for run in self.list_runs(project_id):
            if run.step not in steps or not run.prompt:
                continue
            prompt = rename(run.prompt, steps[run.step])
            if prompt != run.prompt:
                db.execute(
                    "UPDATE step_runs SET prompt = ? WHERE project_id = ? AND step = ?",
                    (prompt, project_id, run.step),
                )

    @staticmethod
    def sync_links(db: Db, project_id: str) -> None:
        """Make links match prompts, for the whole project.

        - A generating node's links are exactly the nodes its prompt mentions by
          ID, minus any that would make a loop
          (those mentions stay unlinked; the UI says why).
        - Nor is a node of the same workflow step linked until it has an
          output: until then its name is only text (as in the step's
          instruction), so it doesn't hold up generating.
        - A node's white model is linked to it too, whether or not the prompt
          mentions it or it has an ID or an output.
        - Nothing else may link out of a node without an ID: its links go.

        Links are soft-deleted and revived rather than re-created, so their
        ids survive undo/redo.
        """
        ts = _ts(now())
        nodes = db.execute(
            "SELECT id, title, kind, prompt, source, workflow_step, selected_output_id, "
            "white_model_id FROM nodes "
            "WHERE project_id = ? AND deleted_at IS NULL ORDER BY created_at, id",
            (project_id,),
        ).fetchall()
        ids, video_ids = _prompt_maps(nodes)
        named = set(ids.values())
        live = db.execute(
            "SELECT id, source_node_id, target_node_id, target_handle FROM edges "
            "WHERE project_id = ? AND deleted_at IS NULL",
            (project_id,),
        ).fetchall()

        by_id = {r["id"]: r for r in nodes}
        white = {(r["white_model_id"], r["id"]) for r in nodes if r["white_model_id"] in by_id}

        # Links out of nodes without an ID go, whatever input they feed --
        # except workflow edges and white models, which don't go by IDs.
        def stays(e) -> bool:
            return (
                e["source_node_id"] in named
                or e["target_handle"] == WORKFLOW_HANDLE
                or (e["source_node_id"], e["target_node_id"]) in white
            )

        for e in live:
            if not stays(e):
                db.execute("UPDATE edges SET deleted_at = ? WHERE id = ?", (ts, e["id"]))
        live = [e for e in live if stays(e)]

        wanted: list[tuple[str, str]] = []
        for r in nodes:
            if r["source"] != NodeSource.generate.value:
                continue
            # First, so a prompt's mention can't close a loop against it.
            if (r["white_model_id"], r["id"]) in white:
                wanted.append((r["white_model_id"], r["id"]))
            keys = video_ids if r["kind"] == MediaKind.video else ids
            for source in mentioned(r["prompt"], keys):
                made = by_id[source]
                waits = _awaits_output(
                    made["workflow_step"], made["selected_output_id"], r["workflow_step"]
                )
                if source != r["id"] and not waits:
                    wanted.append((source, r["id"]))
        wanted_set = set(wanted)

        kept = []
        for e in live:
            pair = (e["source_node_id"], e["target_node_id"])
            if e["target_handle"] == "" and pair not in wanted_set:
                db.execute("UPDATE edges SET deleted_at = ? WHERE id = ?", (ts, e["id"]))
            else:
                source, target = by_id.get(pair[0]), by_id.get(pair[1])
                if (
                    source
                    and target
                    and is_current_link(
                        source["title"], source["kind"], target["kind"], target["prompt"]
                    )
                ):
                    kept.append(pair)

        def reaches(start: str, goal: str, pairs: list[tuple[str, str]]) -> bool:
            stack, seen = [start], set()
            while stack:
                node = stack.pop()
                if node == goal:
                    return True
                if node not in seen:
                    seen.add(node)
                    stack.extend(t for s, t in pairs if s == node)
            return False

        present = {
            (e["source_node_id"], e["target_node_id"]) for e in live if e["target_handle"] == ""
        }
        for source, target in wanted:
            if (source, target) in present:
                continue
            if reaches(target, source, kept):
                continue  # would make a loop
            revived = db.execute(
                "UPDATE edges SET deleted_at = NULL WHERE source_node_id = ? "
                "AND target_node_id = ? AND target_handle = '' AND deleted_at IS NOT NULL",
                (source, target),
            ).rowcount
            if not revived:
                db.execute(
                    "INSERT INTO edges (id, project_id, source_node_id, target_node_id, "
                    "created_at, target_handle) VALUES (?, ?, ?, ?, ?, '')",
                    (new_id("edg"), project_id, source, target, ts),
                )
            kept.append((source, target))
            present.add((source, target))

    def link_by_mention(self, source_id: str, target_id: str) -> Edge:
        """Link into a main input the only way it can exist: by mentioning
        the source in the target's prompt (its ID appended)."""
        source, target = self.get_node(source_id), self.get_node(target_id)
        if _awaits_output(
            source.workflow_step, source.selected_output_id, target.workflow_step
        ):
            raise ApiError(
                409,
                ErrorCode.missing_ref_output,
                f"{source.name} has no output yet; generate it first",
            )
        with self._tx() as db:
            ids = self._id_map(db, target.project_id, target.kind)
            if source_id not in mentioned(target.prompt, ids):
                key = prompt_key(source.name, source.kind, target.kind)
                prompt = f"{target.prompt.rstrip()} {key}".lstrip()
                db.execute(
                    "UPDATE nodes SET prompt = ?, updated_at = ? WHERE id = ?",
                    (prompt, _ts(now()), target_id),
                )
            self.sync_links(db, target.project_id)
            self._touch_project(db, target.project_id)
        row = self._one(
            "SELECT * FROM edges WHERE source_node_id = ? AND target_node_id = ? "
            "AND target_handle = '' AND deleted_at IS NULL",
            source_id,
            target_id,
        )
        if row is None:
            raise ApiError(409, ErrorCode.cycle, "linking these would make a loop")
        return self._edge(row)

    def delete_node(self, node_id: str) -> tuple[list[str], list[str]]:
        """Soft-delete a node and every live edge touching it; cancel its jobs.

        Nothing is erased until purge_deleted(), so restore() can undo it.
        Returns (ids of the edges deleted with it, ids of jobs that were active).
        """
        node = self.get_node(node_id)
        ts = _ts(now())
        with self._tx() as db:
            edges = [
                r["id"]
                for r in db.execute(
                    "SELECT id FROM edges WHERE deleted_at IS NULL "
                    "AND (source_node_id = ? OR target_node_id = ?)",
                    (node_id, node_id),
                )
            ]
            active = [
                r["id"]
                for r in db.execute(
                    f"SELECT id FROM jobs WHERE node_id = ? AND status IN {ACTIVE}", (node_id,)
                )
            ]
            db.execute(
                f"UPDATE jobs SET status = ?, error = ?, finished_at = ? "
                f"WHERE node_id = ? AND status IN {ACTIVE}",
                (JobStatus.canceled.value, "the node was deleted", ts, node_id),
            )
            db.execute(
                "UPDATE edges SET deleted_at = ? WHERE id = ANY(?)",
                (ts, list(edges)),
            )
            db.execute("UPDATE nodes SET deleted_at = ? WHERE id = ?", (ts, node_id))
            self.sync_links(db, node.project_id)
            self._touch_project(db, node.project_id)
        return edges, active

    def restore(
        self, project_id: str, node_ids: list[str], edge_ids: list[str]
    ) -> tuple[list[Node], list[Edge], list[Output]]:
        """Undo soft deletes. Nodes first, then edges whose ends are live.

        An edge is skipped (stays deleted) if an identical live edge exists or
        it would now close a cycle. Returns what was restored, with the
        restored nodes' outputs.
        """
        from ..domain.graph import would_create_cycle  # avoid an import cycle

        self.get_project(project_id)
        with self._tx() as db:
            restored_nodes = []
            for node_id in dict.fromkeys(node_ids):
                row = db.execute(
                    "SELECT title FROM nodes "
                    "WHERE id = ? AND project_id = ? AND deleted_at IS NOT NULL",
                    (node_id, project_id),
                ).fetchone()
                if row is None:
                    continue
                # Its name may have been taken meanwhile: keep it unique.
                title = row["title"]
                if title:
                    title = self._unique_name(db, project_id, title, node_id)
                db.execute(
                    "UPDATE nodes SET deleted_at = NULL, title = ? WHERE id = ?",
                    (title, node_id),
                )
                restored_nodes.append(node_id)
            live = [
                self._edge(r)
                for r in db.execute(
                    "SELECT * FROM edges WHERE project_id = ? AND deleted_at IS NULL",
                    (project_id,),
                )
            ]
            restored_edges = []
            for edge_id in dict.fromkeys(edge_ids):
                row = db.execute(
                    "SELECT e.* FROM edges e "
                    "JOIN nodes s ON s.id = e.source_node_id AND s.deleted_at IS NULL "
                    "JOIN nodes t ON t.id = e.target_node_id AND t.deleted_at IS NULL "
                    "WHERE e.id = ? AND e.project_id = ? AND e.deleted_at IS NOT NULL",
                    (edge_id, project_id),
                ).fetchone()
                if row is None:
                    continue
                edge = self._edge(row)
                duplicate = any(
                    e.source_node_id == edge.source_node_id
                    and e.target_node_id == edge.target_node_id
                    and e.workflow == edge.workflow
                    for e in live
                )
                if duplicate or would_create_cycle(
                    live, edge.source_node_id, edge.target_node_id
                ):
                    continue
                db.execute("UPDATE edges SET deleted_at = NULL WHERE id = ?", (edge_id,))
                live.append(edge)
                restored_edges.append(edge)
            # Mentions of restored nodes link again (and their own prompts do);
            # a main-input link whose mention is gone does not survive this.
            self.sync_links(db, project_id)
            still = {
                r["id"]
                for r in db.execute(
                    "SELECT id FROM edges WHERE project_id = ? AND deleted_at IS NULL",
                    (project_id,),
                )
            }
            restored_edges = [e for e in restored_edges if e.id in still]
            if restored_nodes or restored_edges:
                self._touch_project(db, project_id)
        nodes = [self.get_node(n) for n in restored_nodes]
        outputs = [o for n in restored_nodes for o in self.list_outputs(n)]
        return nodes, restored_edges, outputs

    def purge_deleted(self, older_than: timedelta = PURGE_AFTER) -> list[str]:
        """Erase nodes and edges soft-deleted before `older_than` ago.

        Returns the asset files of purged nodes, for the caller to remove.
        """
        cutoff = _ts(now() - older_than)
        with self._tx() as db:
            files = [
                asset_key(r["filename"])
                for r in db.execute(
                    "SELECT a.filename FROM assets a JOIN outputs o ON o.asset_id = a.id "
                    "JOIN nodes n ON n.id = o.node_id "
                    "WHERE n.deleted_at IS NOT NULL AND n.deleted_at < ?",
                    (cutoff,),
                )
            ]
            db.execute(
                "DELETE FROM assets WHERE id IN (SELECT o.asset_id FROM outputs o "
                "JOIN nodes n ON n.id = o.node_id "
                "WHERE n.deleted_at IS NOT NULL AND n.deleted_at < ?)",
                (cutoff,),
            )
            db.execute(
                "DELETE FROM nodes WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
            )
            db.execute(
                "DELETE FROM edges WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
            )
        return files

    def project_edges(self, project_id: str, nodes: dict[str, Row] | None = None) -> list[Edge]:
        """Use the same live links for graph display and cycle/duplicate checks."""
        if nodes is None:
            nodes = {
                r["id"]: r
                for r in self._all(
                    "SELECT id, title, kind, prompt FROM nodes "
                    "WHERE project_id = ? AND deleted_at IS NULL",
                    project_id,
                )
            }
        rows = self._all(
            "SELECT * FROM edges WHERE project_id = ? AND deleted_at IS NULL "
            "ORDER BY created_at, id",
            project_id,
        )
        edges = []
        for row in rows:
            source = nodes.get(row["source_node_id"])
            target = nodes.get(row["target_node_id"])
            if (
                source
                and target
                and is_current_link(
                    source["title"], source["kind"], target["kind"], target["prompt"]
                )
            ):
                edges.append(self._edge(row))
        return edges

    def edge_by_id(self, edge_id: str) -> list[Edge]:
        """The live edge with this id, as a list (empty if none)."""
        row = self._one("SELECT * FROM edges WHERE id = ? AND deleted_at IS NULL", edge_id)
        return [self._edge(row)] if row else []

    def incoming_edges(self, node_id: str) -> list[Edge]:
        rows = self._all(
            "SELECT * FROM edges WHERE target_node_id = ? AND deleted_at IS NULL "
            "ORDER BY created_at, id",
            node_id,
        )
        return [self._edge(r) for r in rows]

    def delete_edge(self, edge_id: str) -> None:
        row = self._one("SELECT * FROM edges WHERE id = ? AND deleted_at IS NULL", edge_id)
        if not row:
            raise _not_found("edge", edge_id)
        with self._tx() as db:
            if row["target_handle"] == "":
                # A main-input link exists because the target's prompt has the
                # source's ID in it, or it is the target's white model: remove
                # those, and the link follows.
                target = db.execute(
                    "SELECT prompt, kind, white_model_id FROM nodes WHERE id = ?",
                    (row["target_node_id"],),
                ).fetchone()
                white_model = target["white_model_id"]
                if white_model == row["source_node_id"]:
                    white_model = None
                ids = self._id_map(db, row["project_id"], target["kind"])
                prompt = remove_mentions(target["prompt"], ids, row["source_node_id"])
                db.execute(
                    "UPDATE nodes SET prompt = ?, white_model_id = ?, updated_at = ? "
                    "WHERE id = ?",
                    (prompt, white_model, _ts(now()), row["target_node_id"]),
                )
            # Soft: restore() can bring it back until purge_deleted().
            db.execute("UPDATE edges SET deleted_at = ? WHERE id = ?", (_ts(now()), edge_id))
            self.sync_links(db, row["project_id"])
            self._touch_project(db, row["project_id"])
