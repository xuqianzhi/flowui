from __future__ import annotations

from fastapi import APIRouter

from ..auth import is_admin
from ..contract import ModelInfo, ModelInfoV2
from ..deps import CatalogDep, SettingsDep, UserDep
from ..errors import responses

router = APIRouter(tags=["models"])


@router.get("/models", operation_id="listModels", responses=responses(401, 403))
def list_models(catalog: CatalogDep, user: UserDep, settings: SettingsDep) -> list[ModelInfo]:
    """The models a node or step can use, the cheapest of each kind first,
    with their prices in credits. Admins also get the admin-only ones."""
    # FastAPI serializes only the fields in the original ModelInfo contract.
    return [m for m in catalog.info(is_admin(settings, user.email)) if not m.requires_quote]


@router.get("/models/v2", operation_id="listModelsV2", responses=responses(401, 403))
def list_models_v2(
    catalog: CatalogDep, user: UserDep, settings: SettingsDep
) -> list[ModelInfoV2]:
    """Includes models with price caps and per-reference image pricing."""
    return catalog.info(is_admin(settings, user.email))
