"""Stored files: materials, uploaded nodes, collection assets, outputs.

A project asset's file is "assets/<asset id>.<ext>", a collection asset's
"collection/<id>.<ext>" (see files.py). Files are written before their rows and
removed again if the row can't be written.
"""

from __future__ import annotations

import logging
from pathlib import PurePath

from ..contract import (
    ASSET_NODE_STEP,
    ASSET_NODE_X,
    ASSET_NODE_Y,
    Asset,
    CollectionAsset,
    ErrorCode,
    Material,
    MediaKind,
    Node,
    NodeSource,
    Output,
    Position,
    default_params,
    name_key,
    normalize_name,
)
from ..domain.mentions import (
    ID_RULE,
    is_valid_id,
)
from ..errors import ApiError
from ..files import FileMissing, delete_all
from ..ids import new_id
from .base import (
    Db,
    Row,
    _dt,
    _not_found,
    _ts,
    now,
)


def asset_key(filename: str) -> str:
    return f"assets/{filename}"


def collection_key(filename: str) -> str:
    return f"collection/{filename}"


def _ext(filename: str) -> str:
    return PurePath(filename).suffix.lstrip(".") or "bin"


log = logging.getLogger(__name__)


class MediaMixin:
    """Stored files: materials, uploaded nodes, collection assets, outputs."""

    def _material(self, r: Row) -> Material:
        asset = self._asset(self._one("SELECT * FROM assets WHERE id = ?", r["asset_id"]))
        return Material(
            id=r["id"],
            project_id=r["project_id"],
            name=r["name"],
            asset=asset,
            created_at=_dt(r["created_at"]),
        )

    def _insert_asset(
        self,
        db: Db,
        project_id: str,
        kind: MediaKind,
        mime: str,
        ext: str,
        size: int,
        width: int | None,
        height: int | None,
        duration_s: float | None,
        *,
        data: bytes | None = None,
        copy_from: str | None = None,
    ) -> tuple[str, str]:
        """Store a file (`data`, or a copy of the file `copy_from`) and its
        asset row. Returns (asset id, the file's key)."""
        asset_id = new_id("ast")
        filename = f"{asset_id}.{ext}"
        key = asset_key(filename)
        if copy_from is not None:
            self.files.copy(copy_from, key)
        else:
            self.files.write(key, data or b"", mime)
        db.execute(
            "INSERT INTO assets (id, project_id, kind, mime, filename, bytes, width, "
            "height, duration_s, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                asset_id,
                project_id,
                kind.value,
                mime,
                filename,
                size,
                width,
                height,
                duration_s,
                _ts(now()),
            ),
        )
        return asset_id, key

    def list_materials(self, project_id: str) -> list[Material]:
        self.get_project(project_id)
        rows = self._all(
            "SELECT * FROM materials WHERE project_id = ? ORDER BY created_at DESC, id",
            project_id,
        )
        return [self._material(r) for r in rows]

    def get_material(self, material_id: str) -> Material:
        row = self._one("SELECT * FROM materials WHERE id = ?", material_id)
        if not row:
            raise _not_found("material", material_id)
        return self._material(row)

    def create_material(
        self,
        project_id: str,
        name: str,
        kind: MediaKind,
        data: bytes,
        mime: str,
        ext: str,
        width: int | None = None,
        height: int | None = None,
        duration_s: float | None = None,
    ) -> Material:
        self.get_project(project_id)
        material_id = new_id("mat")
        written: list[str] = []
        try:
            with self._tx() as db:
                asset_id, key = self._insert_asset(
                    db,
                    project_id,
                    kind,
                    mime,
                    ext,
                    len(data),
                    width,
                    height,
                    duration_s,
                    data=data,
                )
                written.append(key)
                db.execute(
                    "INSERT INTO materials (id, project_id, asset_id, name, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (material_id, project_id, asset_id, name, _ts(now())),
                )
        except BaseException:
            delete_all(self.files, written)
            raise
        return self.get_material(material_id)

    def delete_material(self, material_id: str) -> str:
        """Remove it from the library. Nodes placed from it keep their own copy.

        Returns the file to remove.
        """
        material = self.get_material(material_id)
        _, key = self.asset_file(material.asset.id)
        with self._tx() as db:
            db.execute("DELETE FROM assets WHERE id = ?", (material.asset.id,))
        return key

    def _insert_upload_node(
        self,
        db: Db,
        project_id: str,
        kind: MediaKind,
        mime: str,
        ext: str,
        size: int,
        width: int | None,
        height: int | None,
        duration_s: float | None,
        *,
        name: str,
        position: Position,
        data: bytes | None = None,
        copy_from: str | None = None,
    ) -> tuple[str, str]:
        """An uploaded node holding its own copy of the file as its one take,
        already selected. `name` is made unique in the project.

        Returns (node id, the file written), for cleanup if the caller fails.
        """
        node_id, output_id, ts = new_id("nod"), new_id("out"), _ts(now())
        unique = self._unique_name(db, project_id, name[:80], None)
        asset_id, key = self._insert_asset(
            db,
            project_id,
            kind,
            mime,
            ext,
            size,
            width,
            height,
            duration_s,
            data=data,
            copy_from=copy_from,
        )
        db.execute(
            "INSERT INTO nodes (id, project_id, kind, title, position, size, prompt, "
            "params, selected_output_id, created_at, updated_at, source) "
            "VALUES (?, ?, ?, ?, ?, NULL, '', ?, ?, ?, ?, ?)",
            (
                node_id,
                project_id,
                kind.value,
                unique,
                position.model_dump_json(),
                default_params(kind).model_dump_json(),
                output_id,
                ts,
                ts,
                NodeSource.upload.value,
            ),
        )
        db.execute(
            "INSERT INTO outputs (id, node_id, job_id, kind, text, asset_id, "
            "created_at) VALUES (?, ?, NULL, ?, NULL, ?, ?)",
            (output_id, node_id, kind.value, asset_id, ts),
        )
        return node_id, key

    def place_material(self, material_id: str, position: Position) -> Node:
        """Create an uploaded node from a material, with its own copy of the file.

        The node is named after the file (made unique), and its one take is
        the file, already selected, so it can feed other nodes right away: any
        prompt already mentioning that name is linked to it. 409
        ``already_added`` while the project has a node made from it.
        """
        material = self.get_material(material_id)
        asset, source = self.asset_file(material.asset.id)
        stem = PurePath(material.name).stem.strip() or asset.kind.value
        written: list[str] = []
        try:
            with self._tx() as db:
                # Locked, so two requests can't both find it unused.
                db.execute("SELECT id FROM materials WHERE id = ? FOR UPDATE", (material_id,))
                if db.execute(
                    "SELECT 1 FROM nodes WHERE material_id = ? AND deleted_at IS NULL",
                    (material_id,),
                ).fetchone():
                    raise ApiError(
                        409,
                        ErrorCode.already_added,
                        f"{material.name} is already in the project; "
                        "delete its node to add it again",
                    )
                node_id, key = self._insert_upload_node(
                    db,
                    material.project_id,
                    asset.kind,
                    asset.mime,
                    _ext(source),
                    asset.bytes,
                    asset.width,
                    asset.height,
                    asset.duration_s,
                    name=stem,
                    position=position,
                    copy_from=source,
                )
                written.append(key)
                self._set_material(db, node_id, material_id)
                self.sync_links(db, material.project_id)  # prompts may name it
                self._touch_project(db, material.project_id)
        except BaseException:
            delete_all(self.files, written)
            raise
        return self.get_node(node_id)

    @staticmethod
    def _set_material(db: Db, node_id: str, material_id: str) -> None:
        db.execute("UPDATE nodes SET material_id = ? WHERE id = ?", (material_id, node_id))

    def _collection_asset(self, r: Row) -> CollectionAsset:
        return CollectionAsset(
            id=r["id"],
            collection_id=r["collection_id"],
            name=r["name"],
            kind=r["kind"],
            mime=r["mime"],
            url=self.signer.url("collection-assets", r["id"]),
            bytes=r["bytes"],
            width=r["width"],
            height=r["height"],
            duration_s=r["duration_s"],
            created_at=_dt(r["created_at"]),
        )

    def list_collection_assets(self, collection_id: str) -> list[CollectionAsset]:
        rows = self._all(
            "SELECT * FROM collection_assets WHERE collection_id = ? ORDER BY created_at, id",
            collection_id,
        )
        return [self._collection_asset(r) for r in rows]

    def get_collection_asset(self, asset_id: str) -> CollectionAsset:
        return self.collection_asset_file(asset_id)[0]

    def collection_asset_file(self, asset_id: str) -> tuple[CollectionAsset, str]:
        row = self._one("SELECT * FROM collection_assets WHERE id = ?", asset_id)
        if not row:
            raise _not_found("asset", asset_id)
        return self._collection_asset(row), collection_key(row["filename"])

    def _asset_name(self, db: Db, collection_id: str, name: str, exclude_id: str | None) -> str:
        """Validate a collection asset's name: required, unique in the
        collection ignoring case."""
        cleaned = normalize_name(name)
        if not cleaned:
            raise ApiError(422, ErrorCode.validation_error, "an asset needs an ID")
        if not is_valid_id(cleaned):
            raise ApiError(422, ErrorCode.validation_error, ID_RULE, {"name": cleaned})
        taken = {
            name_key(r["name"])
            for r in db.execute(
                "SELECT id, name FROM collection_assets WHERE collection_id = ?",
                (collection_id,),
            ).fetchall()
            if r["id"] != exclude_id
        }
        if name_key(cleaned) in taken:
            raise ApiError(
                409,
                ErrorCode.duplicate_name,
                f"another asset in this collection already has the ID “{cleaned}”",
                {"name": cleaned},
            )
        return cleaned

    def create_collection_asset(
        self,
        collection_id: str,
        name: str,
        kind: MediaKind,
        data: bytes,
        mime: str,
        ext: str,
        width: int | None = None,
        height: int | None = None,
        duration_s: float | None = None,
    ) -> CollectionAsset:
        asset_id = new_id("cas")
        filename = f"{asset_id}.{ext}"
        key = collection_key(filename)
        with self._tx() as db:  # check the name before writing the file
            self._asset_name(db, collection_id, name, None)
        self.files.write(key, data, mime)
        try:
            with self._tx() as db:
                cleaned = self._asset_name(db, collection_id, name, None)
                db.execute(
                    "INSERT INTO collection_assets (id, collection_id, name, kind, mime, "
                    "filename, bytes, width, height, duration_s, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        asset_id,
                        collection_id,
                        cleaned,
                        kind.value,
                        mime,
                        filename,
                        len(data),
                        width,
                        height,
                        duration_s,
                        _ts(now()),
                    ),
                )
        except BaseException:
            delete_all(self.files, [key])
            raise
        return self.get_collection_asset(asset_id)

    def place_collection_assets(self, project_id: str) -> None:
        """Make each asset of the project's collection a node in it, down the
        left side of the canvas: those it hasn't been given yet, so one
        deleted from the canvas stays deleted.
        """
        missing = (
            "SELECT a.* FROM collection_assets a "
            "JOIN projects p ON p.collection_id = a.collection_id "
            "WHERE p.id = ? AND NOT EXISTS (SELECT 1 FROM collection_asset_nodes g "
            "WHERE g.project_id = p.id AND g.asset_id = a.id) "
            "ORDER BY a.created_at, a.id"
        )
        if not self._all(missing, project_id):
            return
        written: list[str] = []
        try:
            with self._tx() as db:
                for asset in db.execute(missing, (project_id,)).fetchall():
                    if not self._has_copy(db, project_id, asset):
                        try:
                            written.append(self._add_asset_node(db, project_id, asset))
                        except FileMissing:
                            # Tried again next time; the project still opens.
                            log.warning("collection asset %s has no file", asset["id"])
                            continue
                    db.execute(
                        "INSERT INTO collection_asset_nodes (project_id, asset_id) "
                        "VALUES (?, ?)",
                        (project_id, asset["id"]),
                    )
                self.sync_links(db, project_id)  # prompts may name them
        except BaseException:
            delete_all(self.files, written)
            raise

    def _add_asset_node(self, db: Db, project_id: str, asset: Row) -> str:
        """An uploaded node named after a collection asset, with its own copy
        of the file. Returns the key of the file written."""
        _, key = self._insert_upload_node(
            db,
            project_id,
            MediaKind(asset["kind"]),
            asset["mime"],
            PurePath(asset["filename"]).suffix.lstrip(".") or "bin",
            asset["bytes"],
            asset["width"],
            asset["height"],
            asset["duration_s"],
            name=asset["name"],
            position=self._next_asset_position(db, project_id),
            copy_from=collection_key(asset["filename"]),
        )
        return key

    def _has_copy(self, db: Db, project_id: str, asset: Row) -> bool:
        """Whether the project already has (or had) a node of this asset's
        file, uploaded since the asset was: one made before
        ``collection_asset_nodes``. Where several assets share the file, the
        node's name tells them apart."""
        nodes = db.execute(
            "SELECT n.title FROM nodes n JOIN outputs o ON o.node_id = n.id "
            "JOIN assets s ON s.id = o.asset_id WHERE n.project_id = ? "
            "AND n.source = ? AND n.created_at >= ? AND s.bytes = ? AND s.mime = ?",
            (
                project_id,
                NodeSource.upload.value,
                asset["created_at"],
                asset["bytes"],
                asset["mime"],
            ),
        ).fetchall()
        sharing = db.execute(
            "SELECT COUNT(*) AS n FROM collection_assets "
            "WHERE collection_id = ? AND bytes = ? AND mime = ?",
            (asset["collection_id"], asset["bytes"], asset["mime"]),
        ).fetchone()["n"]
        if sharing == 1:
            return bool(nodes)
        return any(name_key(r["title"]) == name_key(asset["name"]) for r in nodes)

    def _next_asset_position(self, db: Db, project_id: str) -> Position:
        """Under the lowest node in the canvas's left column, where assets go."""
        rows = db.execute(
            "SELECT position FROM nodes WHERE project_id = ? AND deleted_at IS NULL",
            (project_id,),
        ).fetchall()
        taken = [Position.model_validate_json(r["position"]) for r in rows]
        column = [p.y for p in taken if abs(p.x - ASSET_NODE_X) < ASSET_NODE_STEP / 2]
        y = max(column) + ASSET_NODE_STEP if column else ASSET_NODE_Y
        return Position(x=ASSET_NODE_X, y=y)

    def rename_collection_asset(self, asset_id: str, name: str) -> CollectionAsset:
        asset = self.get_collection_asset(asset_id)
        with self._tx() as db:
            cleaned = self._asset_name(db, asset.collection_id, name, asset_id)
            db.execute(
                "UPDATE collection_assets SET name = ? WHERE id = ?", (cleaned, asset_id)
            )
        return self.get_collection_asset(asset_id)

    def delete_collection_asset(self, asset_id: str) -> str:
        """Returns the file to remove. Projects keep their copies."""
        _, key = self.collection_asset_file(asset_id)
        with self._tx() as db:
            db.execute("DELETE FROM collection_assets WHERE id = ?", (asset_id,))
        return key

    def list_outputs(self, node_id: str) -> list[Output]:
        self.get_node(node_id)
        rows = self._all("SELECT * FROM outputs WHERE node_id = ? ORDER BY seq DESC", node_id)
        return [self._output(r) for r in rows]

    def get_output(self, output_id: str) -> Output:
        row = self._one("SELECT * FROM outputs WHERE id = ?", output_id)
        if not row:
            raise _not_found("output", output_id)
        return self._output(row)

    def outputs_by_id(self, output_ids: list[str]) -> dict[str, Output]:
        """The outputs with these ids, in one query."""
        if not output_ids:
            return {}
        marks = ", ".join("?" * len(output_ids))
        rows = self._all(f"SELECT * FROM outputs WHERE id IN ({marks})", *output_ids)
        return {r["id"]: self._output(r) for r in rows}

    def asset_file(self, asset_id: str) -> tuple[Asset, str]:
        """An asset and its file's key."""
        row = self._one("SELECT * FROM assets WHERE id = ?", asset_id)
        if not row:
            raise _not_found("asset", asset_id)
        return self._asset(row), asset_key(row["filename"])
