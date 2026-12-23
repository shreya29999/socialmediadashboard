import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from app.api.dependencies import get_current_user
from app.repositories.user_repository import (
    get_user_profile as get_user_profile_repo,
    save_user_profile as save_user_profile_repo,
    update_user_logo,
    update_user_footer,
    get_user_by_id,
)
from app.repositories.category_repository import (
    create_category_request,
    get_user_categories,
    get_user_category_requests,
)
from app.schemas.categories import ProfileCategoryRequestCreate
from app.services.email import send_profile_category_request_email
from app.core.config import BASE_URL
from app.core.utils import generate_confirmation_token, hash_token
import cloudinary
import cloudinary.uploader
from app.core.config import configure_cloudinary
from app.schemas.users import UserProfileRequest
from app.services.activity_log import record_activity

logger = logging.getLogger(__name__)
CATEGORY_REQUEST_REVIEW_EXPIRES_HOURS = 168

configure_cloudinary()
router = APIRouter(prefix="/user", tags=["Users"])


@router.put("/profile/logo")
async def upload_profile_logo(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    allowed_types = {
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/webp",
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail="Only JPEG, PNG, and WebP logo images are supported.",
        )

    contents = await file.read()

    max_size = 5 * 1024 * 1024  # 5 MB

    if len(contents) > max_size:
        raise HTTPException(
            status_code=400,
            detail="Logo file is too large. Maximum size is 5MB.",
        )

    if not contents:
        raise HTTPException(
            status_code=400,
            detail="Logo file is empty.",
        )

    try:
        result = cloudinary.uploader.upload(
            contents,
            folder="socialdesk/logos",
            resource_type="image",
        )

        logo_url = result.get("secure_url")

        if not logo_url:
            raise HTTPException(
                status_code=500,
                detail="Cloudinary did not return a logo URL.",
            )

        save_user_profile_repo(
            user_id=current_user["user_id"],
            persona=None,
            industry=None,
            brand_name=None,
            logo_url=logo_url,
            tone=None,
            audience=None,
            country_code=None,
            language=None,
            posts_per_week=3,
            # ⭐ NEW — defaults for branding fields
            logo_size=None,
            logo_position_x=None,
            logo_position_y=None,
            footer_height=None,
            footer_width=None,
            footer_position_x=None,
            footer_position_y=None,
            overlay_color=None,
        )
        record_activity("profile.logo_updated", "profile", actor=current_user,
                        subject_user_id=current_user["user_id"])

        return {
            "success": True,
            "message": "Logo uploaded successfully.",
            "logo_url": logo_url,
        }

    except HTTPException:
        raise

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Logo upload failed: {str(e)}",
        )


@router.put("/profile/footer")
async def upload_profile_footer(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    allowed_types = {
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/webp",
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail="Only JPG, PNG, and WEBP footer images are allowed.",
        )

    contents = await file.read()

    if not contents:
        raise HTTPException(
            status_code=400,
            detail="Footer file is empty.",
        )

    max_size = 5 * 1024 * 1024

    if len(contents) > max_size:
        raise HTTPException(
            status_code=400,
            detail="Footer image must be smaller than 5 MB.",
        )

    try:
        result = cloudinary.uploader.upload(
            contents,
            folder="socialdesk/footers",
            resource_type="image",
        )

        footer_url = result.get("secure_url")

        if not footer_url:
            raise HTTPException(
                status_code=500,
                detail="Cloudinary did not return a footer URL.",
            )

        updated_footer = update_user_footer(
            user_id=current_user["user_id"],
            footer_url=footer_url,
        )

        if not updated_footer:
            raise HTTPException(
                status_code=404,
                detail="User profile not found.",
            )

        record_activity("profile.footer_updated", "profile", actor=current_user,
                        subject_user_id=current_user["user_id"])

        return {
            "success": True,
            "message": "Footer uploaded successfully.",
            "footer_url": footer_url,
        }

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "Failed to upload footer | user_id=%s",
            current_user["user_id"],
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to upload footer.",
        ) from exc


@router.post("/profile")
def save_user_profile(
    req: UserProfileRequest,
    current_user: dict = Depends(get_current_user),
):
    industry = (
        req.industry
        if isinstance(req.industry, str)
        else ", ".join(req.industry)
    )

    tone = (
        req.tone
        if isinstance(req.tone, str)
        else ", ".join(req.tone)
    )

    audience = (
        req.audience
        if isinstance(req.audience, str)
        else ", ".join(req.audience)
    )

    save_user_profile_repo(
        user_id=current_user["user_id"],
        persona=req.persona,
        industry=industry,
        brand_name=req.brand_name,
        logo_url=req.logo_url,
        tone=tone,
        audience=audience,
        country_code=req.country_code,
        language=req.language,
        posts_per_week=req.posts_per_week,

        # ⭐ NEW — branding fields (dynamic from frontend)
        logo_size=req.logo_size,
        logo_position_x=req.logo_position_x,
        logo_position_y=req.logo_position_y,

        footer_height=req.footer_height,
        footer_width=req.footer_width,
        footer_position_x=req.footer_position_x,
        footer_position_y=req.footer_position_y,

        overlay_color=req.overlay_color,
    )

    record_activity("profile.settings_updated", "profile", actor=current_user,
                    subject_user_id=current_user["user_id"],
                    details={"fields": ["persona", "industry", "brand_name", "tone",
                    "audience", "country_code", "language", "posts_per_week",
                    "branding_settings"]})

    return {"message": "Profile saved ✅"}


@router.get("/profile")
def get_user_profile(current_user: dict = Depends(get_current_user)):
    profile = get_user_profile_repo(current_user["user_id"])

    if not profile:
        raise HTTPException(
            status_code=404,
            detail="Profile not found. Please complete questionnaire.",
        )

    return profile


@router.post("/category-requests", status_code=201)
def request_profile_category(
    req: ProfileCategoryRequestCreate,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    user = get_user_by_id(user_id)
    if not user or user.get("role") != "user":
        raise HTTPException(
            status_code=403,
            detail="Only regular users can request profile categories.",
        )

    admin = get_user_by_id(user.get("admin_id")) if user.get("admin_id") else None
    if (
        not admin
        or admin.get("role") != "admin"
        or not admin.get("is_active", True)
        or admin.get("deleted_at") is not None
    ):
        raise HTTPException(
            status_code=400,
            detail="Your account needs an active assigned admin to review category requests.",
        )

    name = " ".join(req.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Category name cannot be empty.")
    parent_category_name = (
        " ".join(req.parent_category_name.split())
        if req.parent_category_name
        else None
    )
    if (
        req.request_type == "subcategory"
        and req.parent_category_id is None
        and not parent_category_name
    ):
        raise HTTPException(
            status_code=422,
            detail="Choose a parent category for a subcategory request.",
        )
    if req.request_type == "category" and (
        req.parent_category_id is not None or parent_category_name is not None
    ):
        raise HTTPException(
            status_code=422,
            detail="A top-level category cannot have a parent.",
        )

    try:
        review_token = generate_confirmation_token()
        category_request = create_category_request(
            user_id=user_id,
            admin_id=admin["id"],
            category_type=req.category_type,
            request_type=req.request_type,
            name=name,
            parent_category_id=req.parent_category_id,
            parent_category_name=parent_category_name,
            review_token_hash=hash_token(review_token),
            review_token_expires_at=datetime.now(timezone.utc)
            + timedelta(hours=CATEGORY_REQUEST_REVIEW_EXPIRES_HOURS),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if BASE_URL:
        review_url = (
            f"{BASE_URL.rstrip('/')}/admin/category-requests/review"
            f"?token={quote(review_token)}"
        )
        if not send_profile_category_request_email(
            admin["email"],
            user["email"],
            req.category_type,
            req.request_type,
            category_request["name"],
            category_request.get("parent_category_name"),
            review_url,
        ):
            logger.warning(
                "Category request email delivery failed | request_id=%s",
                category_request["id"],
            )
    else:
        logger.warning(
            "Category request review URL is not configured | request_id=%s",
            category_request["id"],
        )

    return {
        "message": "Category request submitted for admin review.",
        "request": category_request,
    }


@router.get("/category-requests")
def list_my_profile_category_requests(
    current_user: dict = Depends(get_current_user),
):
    return {
        "requests": get_user_category_requests(current_user["user_id"]),
    }


@router.get("/categories")
def list_my_profile_categories(
    category_type: str | None = None,
    current_user: dict = Depends(get_current_user),
):
    if category_type is not None and category_type not in {"persona", "industry"}:
        raise HTTPException(
            status_code=422,
            detail="category_type must be 'persona' or 'industry'.",
        )
    return {
        "categories": get_user_categories(
            current_user["user_id"], category_type=category_type
        ),
    }
