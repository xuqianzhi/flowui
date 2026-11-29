"""The published demos: what a signed-out visitor's guided demo plays back
(see publish_demo.py). Each is a snapshot of a finished project, with its own
copies of the media, tied to no user."""

from __future__ import annotations

from ..contract import ProjectGraph
from .base import _not_found, _ts, now

# A demo's name, as a regular expression for the whole of it.
DEMO_SLUG = r"[a-z0-9-]{1,40}"


def demo_key(filename: str) -> str:
    return f"demo/{filename}"


class DemosMixin:
    """Published demos."""

    def save_demo(
        self, slug: str, graph: ProjectGraph, assets: list[tuple[str, str, str]]
    ) -> list[str]:
        """Add or replace a demo. `assets`: (asset id, mime, filename) of every
        file the graph's outputs name, already written (see demo_key).
        Returns the keys of the files it replaced, to delete."""
        with self._tx() as db:
            old = [
                demo_key(r["filename"])
                for r in db.execute(
                    "SELECT filename FROM demo_assets WHERE demo_slug = ?", (slug,)
                )
            ]
            db.execute("DELETE FROM demos WHERE slug = ?", (slug,))
            db.execute(
                "INSERT INTO demos (slug, graph, updated_at) VALUES (?, ?, ?)",
                (slug, graph.model_dump_json(), _ts(now())),
            )
            for asset_id, mime, filename in assets:
                db.execute(
                    "INSERT INTO demo_assets (id, demo_slug, mime, filename) "
                    "VALUES (?, ?, ?, ?)",
                    (asset_id, slug, mime, filename),
                )
        return old

    def get_demo(self, slug: str) -> ProjectGraph:
        """The demo, with fresh media links."""
        row = self._one("SELECT graph FROM demos WHERE slug = ?", slug)
        if row is None:
            raise _not_found("demo", slug)
        graph = ProjectGraph.model_validate_json(row["graph"])
        for output in graph.outputs:
            if output.asset:
                output.asset.url = self.signer.url("demo-assets", output.asset.id)
        return graph

    def demo_asset(self, asset_id: str) -> tuple[str, str]:
        """A demo file's (key, mime)."""
        row = self._one("SELECT mime, filename FROM demo_assets WHERE id = ?", asset_id)
        if row is None:
            raise _not_found("asset", asset_id)
        return demo_key(row["filename"]), row["mime"]
