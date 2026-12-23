from fastapi import APIRouter, Depends, HTTPException
from app.repositories.brand_repository import (
    create_brand,
    get_brands,
    get_brand_by_id,
    set_default_brand,
    delete_brand,
    update_brand,
)
from app.api.dependencies import get_current_user
from app.infrastructure.response_cache import (
    BRANDS_TTL_SECONDS,
    get_cached_response,
    make_cache_key,
    set_cached_response,
)
from app.schemas.brands import BrandCreate, BrandResponse, BrandUpdate
from app.services.activity_log import record_activity


router = APIRouter(
    prefix="/brands",
    tags=["Brands"],
)


@router.post("/", response_model=BrandResponse)
def create_new_brand(
    req: BrandCreate,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    brand_name = req.name.strip()

    if not brand_name:
        raise HTTPException(
            status_code=400,
            detail="Brand name is required",
        )

    slug = brand_name.lower().replace(" ", "-")

    try:
        brand = create_brand(
            user_id=user_id,
            name=brand_name,
            slug=slug,
            description=req.description,
            logo_url=req.logo_url,
        )

        record_activity("brand.created", "brand", actor=current_user,
                        brand_id=brand.get("id"), brand_name=brand.get("name"),
                        entity_id=brand.get("id"))

        return brand

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        )

@router.get("/")
def get_user_brands(
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    cache_key = make_cache_key(
        "brands", user_id, {"view": "list", "role": current_user.get("role")}
    )
    cached = get_cached_response(cache_key)
    if cached is not None:
        return cached
    response = get_brands(user_id)
    set_cached_response(cache_key, response, BRANDS_TTL_SECONDS)
    return response


@router.get("/{brand_id}")
def get_user_brand(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    brand = get_brand_by_id(
        user_id=user_id,
        brand_id=brand_id,
    )

    if not brand:
        raise HTTPException(
            status_code=404,
            detail="Brand not found",
        )

    return brand


@router.delete("/{brand_id}")
def delete_user_brand(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    existing = get_brand_by_id(user_id=current_user["user_id"], brand_id=brand_id)
    result = delete_brand(
        user_id=current_user["user_id"],
        brand_id=brand_id,
    )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Brand not found",
        )

    if result is False:
        raise HTTPException(
            status_code=403,
            detail="Only a brand owner can delete the brand",
        )

    record_activity("brand.deleted", "brand", actor=current_user,
                    brand_id=brand_id, brand_name=(existing or {}).get("name"), entity_id=brand_id)

    return {
        "message": "Brand deleted successfully",
        "brand_id": brand_id,
    }


@router.patch("/{brand_id}")
def update_user_brand(
    brand_id: int,
    req: BrandUpdate,
    current_user: dict = Depends(get_current_user),
):
    updates = req.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No brand fields to update")
    if "name" in updates:
        updates["name"] = updates["name"].strip()
        if not updates["name"]:
            raise HTTPException(status_code=400, detail="Brand name is required")
    previous = get_brand_by_id(user_id=current_user["user_id"], brand_id=brand_id)
    brand = update_brand(user_id=current_user["user_id"], brand_id=brand_id, **updates)
    if not brand:
        raise HTTPException(status_code=404, detail="Brand not found")
    record_activity("brand.updated", "brand", actor=current_user, brand_id=brand_id,
                    brand_name=brand.get("name"), entity_id=brand_id,
                    details={"fields": list(updates), "previous_name": (previous or {}).get("name")})
    return brand


@router.patch("/{brand_id}/set-default")
def make_default_brand(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    brand = set_default_brand(
        user_id=user_id,
        brand_id=brand_id,
    )

    if not brand:
        raise HTTPException(
            status_code=404,
            detail="Brand not found",
        )

    record_activity("brand.default_changed", "brand", actor=current_user,
                    brand_id=brand_id, brand_name=brand.get("name"), entity_id=brand_id)

    return brand


@router.get("/{brand_id}/workspace")
def get_brand_workspace(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    brand = get_brand_by_id(
        user_id=user_id,
        brand_id=brand_id,
    )

    if not brand:
        raise HTTPException(
            status_code=404,
            detail="Brand not found",
        )

    return {
        "brand": brand,
    }


@router.post("/{brand_id}/switch")
def switch_brand(
    brand_id: int,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    brand = get_brand_by_id(
        user_id=user_id,
        brand_id=brand_id,
    )

    if not brand:
        raise HTTPException(
            status_code=404,
            detail="Brand not found",
        )

    return {
        "message": "Brand switched successfully",
        "brand": brand,
    }
