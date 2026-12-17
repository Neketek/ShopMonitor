from __future__ import annotations

from fastapi import APIRouter, Path, Query, Response

from app.db import db_session
from app.schemas import MAX_SQLITE_INT, RecipeCreate, RecipeResponse, RecipeUpdate
from app.services import recipes as recipe_service

router = APIRouter(prefix="/api/recipes", tags=["recipes"])


@router.get("", response_model=list[RecipeResponse])
def list_recipes(
    search: str | None = Query(default=None),
    category_id: int | None = Query(default=None, ge=1, le=MAX_SQLITE_INT),
    include_inactive: bool = Query(default=False),
) -> list[RecipeResponse]:
    with db_session() as conn:
        return recipe_service.list_recipes(
            conn,
            search=search,
            category_id=category_id,
            include_inactive=include_inactive,
        )


@router.get("/{recipe_id}", response_model=RecipeResponse)
def get_recipe(recipe_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> RecipeResponse:
    with db_session() as conn:
        return recipe_service.get_recipe(conn, recipe_id)


@router.post("", response_model=RecipeResponse, status_code=201)
def create_recipe(payload: RecipeCreate) -> RecipeResponse:
    with db_session(write=True) as conn:
        return recipe_service.create_recipe(conn, payload)


@router.patch("/{recipe_id}", response_model=RecipeResponse)
def update_recipe(
    payload: RecipeUpdate,
    recipe_id: int = Path(..., ge=1, le=MAX_SQLITE_INT),
) -> RecipeResponse:
    with db_session(write=True) as conn:
        return recipe_service.update_recipe(conn, recipe_id, payload)


@router.delete("/{recipe_id}", status_code=204, response_class=Response)
def delete_recipe(recipe_id: int = Path(..., ge=1, le=MAX_SQLITE_INT)) -> Response:
    with db_session(write=True) as conn:
        recipe_service.delete_recipe(conn, recipe_id)
    return Response(status_code=204)
