"""The guided demo's content, for signed-out visitors: no sign-in, read
only. Demos are published from a finished project with
``python -m canvas_api.publish_demo`` (there is no route that writes one)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from ..contract import ProjectGraph
from ..deps import StoreDep
from ..errors import responses
from ..store.demos import DEMO_SLUG

router = APIRouter(tags=["demos"])

DemoSlug = Annotated[str, Path(pattern=f"^{DEMO_SLUG}$", examples=["product-ad"])]


@router.get("/demos/{slug}", operation_id="getDemo", responses=responses(404))
def get_demo(slug: DemoSlug, store: StoreDep) -> ProjectGraph:
    """A demo: a finished project's workflow, nodes, links and the take each
    node ends with. Media links work for a day or two."""
    return store.get_demo(slug)
