from __future__ import annotations

from fastapi import APIRouter

from ..auth import is_admin
from ..contract import ModelInfo
from ..deps import CatalogDep, SettingsDep, UserDep
from ..errors import responses

router = APIRouter(tags=["models"])


@router.get("/models", operation_id="listModels", responses=responses(401, 403))
def list_models(catalog: CatalogDep, user: UserDep, settings: SettingsDep) -> list[ModelInfo]:
    """The models a node or step can use, the cheapest of each kind first,
    with their prices in credits. Admins also get the admin-only ones."""
    return catalog.info(is_admin(settings, user.email))
