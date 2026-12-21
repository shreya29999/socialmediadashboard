from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.db.models import ProfileCategory, ProfileCategoryRequest, User
from app.db.session import SessionLocal


def _category_dict(category: ProfileCategory, parent_name: str | None = None) -> dict:
    return {
        "id": category.id,
        "owner_user_id": category.owner_user_id,
        "category_type": category.category_type,
        "name": category.name,
        "parent_category_id": category.parent_category_id,
        "parent_category_name": parent_name or category.parent_category_name,
        "created_at": category.created_at,
    }


def _request_dict(
    request: ProfileCategoryRequest,
    user_email: str | None = None,
    parent_name: str | None = None,
) -> dict:
    return {
        "id": request.id,
        "user_id": request.user_id,
        "user_email": user_email,
        "category_type": request.category_type,
        "request_type": request.request_type,
        "name": request.name,
        "parent_category_id": request.parent_category_id,
        "parent_category_name": parent_name or request.parent_category_name,
        "status": request.status,
        "rejection_reason": request.rejection_reason,
        "created_at": request.created_at,
        "reviewed_at": request.reviewed_at,
    }


def create_category_request(
    user_id: int,
    admin_id: int,
    category_type: str,
    request_type: str,
    name: str,
    parent_category_id: int | None,
    parent_category_name: str | None,
    review_token_hash: str,
    review_token_expires_at: datetime,
) -> dict:
    normalized_name = " ".join(name.split()).casefold()
    with SessionLocal() as db:
        parent = None
        if parent_category_id is not None:
            parent = db.get(ProfileCategory, parent_category_id)
            if (
                not parent
                or not parent.is_active
                or parent.owner_user_id != user_id
                or parent.category_type != category_type
                or parent.parent_category_id is not None
            ):
                raise ValueError("Choose an active top-level category you own.")
            parent_category_name = parent.name
        elif parent_category_name:
            parent_category_name = " ".join(parent_category_name.split())

        existing_category = db.execute(
            select(ProfileCategory).where(
                ProfileCategory.owner_user_id == user_id,
                ProfileCategory.category_type == category_type,
                ProfileCategory.normalized_name == normalized_name,
            )
        ).scalar_one_or_none()
        if existing_category:
            raise ValueError("This category already exists in your list.")

        existing_request = db.execute(
            select(ProfileCategoryRequest).where(
                ProfileCategoryRequest.user_id == user_id,
                ProfileCategoryRequest.category_type == category_type,
                ProfileCategoryRequest.normalized_name == normalized_name,
                ProfileCategoryRequest.parent_category_id == parent_category_id,
                ProfileCategoryRequest.parent_category_name == parent_category_name,
                ProfileCategoryRequest.status == "pending",
            )
        ).scalar_one_or_none()
        if existing_request:
            raise ValueError("You already have a pending request for this name.")

        request = ProfileCategoryRequest(
            user_id=user_id,
            admin_id=admin_id,
            category_type=category_type,
            request_type=request_type,
            name=" ".join(name.split()),
            normalized_name=normalized_name,
            parent_category_id=parent_category_id,
            parent_category_name=parent_category_name,
            status="pending",
            review_token_hash=review_token_hash,
            review_token_expires_at=review_token_expires_at,
        )
        db.add(request)
        db.commit()
        db.refresh(request)
        return _request_dict(request, parent_name=parent.name if parent else None)


def create_profile_category(
    owner_user_id: int,
    category_type: str,
    name: str,
    parent_category_id: int | None = None,
    parent_category_name: str | None = None,
) -> dict:
    """Create a category directly for an admin, without a review request."""
    clean_name = " ".join(name.split())
    normalized_name = clean_name.casefold()
    with SessionLocal() as db:
        parent = None
        if parent_category_id is not None:
            parent = db.get(ProfileCategory, parent_category_id)
            if (
                not parent
                or not parent.is_active
                or parent.owner_user_id != owner_user_id
                or parent.category_type != category_type
                or parent.parent_category_id is not None
            ):
                raise ValueError("Choose an active top-level category you own.")
            parent_category_name = parent.name
        elif parent_category_name:
            parent_category_name = " ".join(parent_category_name.split())

        existing = db.execute(
            select(ProfileCategory).where(
                ProfileCategory.owner_user_id == owner_user_id,
                ProfileCategory.category_type == category_type,
                ProfileCategory.normalized_name == normalized_name,
            )
        ).scalar_one_or_none()
        if existing:
            raise ValueError("This category already exists in your list.")

        category = ProfileCategory(
            owner_user_id=owner_user_id,
            category_type=category_type,
            name=clean_name,
            normalized_name=normalized_name,
            parent_category_id=parent_category_id,
            parent_category_name=parent_category_name,
            is_active=True,
        )
        db.add(category)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise ValueError("This category already exists in your list.")
        db.refresh(category)
        return _category_dict(category, parent.name if parent else None)


def get_category_request_by_review_token(token_hash: str) -> dict | None:
    parent = aliased(ProfileCategory)
    with SessionLocal() as db:
        row = db.execute(
            select(ProfileCategoryRequest, User.email, parent.name)
            .join(User, ProfileCategoryRequest.user_id == User.id)
            .outerjoin(parent, ProfileCategoryRequest.parent_category_id == parent.id)
            .where(
                ProfileCategoryRequest.review_token_hash == token_hash,
                ProfileCategoryRequest.review_token_expires_at > datetime.now(timezone.utc),
                ProfileCategoryRequest.status == "pending",
            )
        ).one_or_none()
        if not row:
            return None
        request, user_email, parent_name = row
        details = _request_dict(request, user_email, parent_name)
        details["admin_id"] = request.admin_id
        return details


def get_user_category_requests(user_id: int) -> list[dict]:
    parent = aliased(ProfileCategory)
    with SessionLocal() as db:
        rows = db.execute(
            select(ProfileCategoryRequest, parent.name)
            .outerjoin(parent, ProfileCategoryRequest.parent_category_id == parent.id)
            .where(ProfileCategoryRequest.user_id == user_id)
            .order_by(ProfileCategoryRequest.created_at.desc())
        ).all()
        return [
            _request_dict(request, parent_name=parent_name)
            for request, parent_name in rows
        ]


def get_user_categories(user_id: int, category_type: str | None = None) -> list[dict]:
    parent = aliased(ProfileCategory)
    with SessionLocal() as db:
        query = (
            select(ProfileCategory, parent.name)
            .outerjoin(parent, ProfileCategory.parent_category_id == parent.id)
            .where(
                ProfileCategory.owner_user_id == user_id,
                ProfileCategory.is_active.is_(True),
            )
        )
        if category_type:
            query = query.where(ProfileCategory.category_type == category_type)
        rows = db.execute(
            query.order_by(
                ProfileCategory.category_type,
                ProfileCategory.parent_category_id,
                ProfileCategory.name,
            )
        ).all()
        return [_category_dict(category, parent_name) for category, parent_name in rows]


def get_pending_category_requests(admin_id: int) -> list[dict]:
    parent = aliased(ProfileCategory)
    with SessionLocal() as db:
        rows = db.execute(
            select(ProfileCategoryRequest, User.email, parent.name)
            .join(User, ProfileCategoryRequest.user_id == User.id)
            .outerjoin(parent, ProfileCategoryRequest.parent_category_id == parent.id)
            .where(
                ProfileCategoryRequest.admin_id == admin_id,
                ProfileCategoryRequest.status == "pending",
            )
            .order_by(ProfileCategoryRequest.created_at.asc())
        ).all()
        return [
            _request_dict(request, user_email, parent_name)
            for request, user_email, parent_name in rows
        ]


def _approve_request_record(db, request: ProfileCategoryRequest, reviewer_id: int):
    duplicate = db.execute(
        select(ProfileCategory).where(
            ProfileCategory.owner_user_id == request.user_id,
            ProfileCategory.category_type == request.category_type,
            ProfileCategory.normalized_name == request.normalized_name,
        )
    ).scalar_one_or_none()
    if duplicate:
        return {"error": "duplicate_category"}

    category = ProfileCategory(
        owner_user_id=request.user_id,
        category_type=request.category_type,
        name=request.name,
        normalized_name=request.normalized_name,
        parent_category_id=request.parent_category_id,
        parent_category_name=request.parent_category_name,
        is_active=True,
    )
    request.status = "approved"
    request.reviewed_by = reviewer_id
    request.reviewed_at = datetime.now(timezone.utc)
    request.review_token_hash = None
    request.review_token_expires_at = None
    db.add(category)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"error": "duplicate_category"}
    db.refresh(category)
    return _category_dict(category)


def approve_category_request(request_id: int, admin_id: int, reviewer_id: int):
    with SessionLocal() as db:
        request = db.execute(
            select(ProfileCategoryRequest)
            .where(
                ProfileCategoryRequest.id == request_id,
                ProfileCategoryRequest.admin_id == admin_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if not request:
            return None
        if request.status != "pending":
            return {"error": "already_reviewed"}
        return _approve_request_record(db, request, reviewer_id)


def approve_category_request_by_token(token_hash: str):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        request = db.execute(
            select(ProfileCategoryRequest)
            .where(
                ProfileCategoryRequest.review_token_hash == token_hash,
                ProfileCategoryRequest.review_token_expires_at > now,
                ProfileCategoryRequest.status == "pending",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if not request:
            return None
        result = _approve_request_record(db, request, request.admin_id)
        if isinstance(result, dict) and not result.get("error"):
            result["request_type"] = request.request_type
        return result


def reject_category_request(
    request_id: int,
    admin_id: int,
    reviewer_id: int,
    rejection_reason: str | None,
):
    with SessionLocal() as db:
        request = db.execute(
            select(ProfileCategoryRequest)
            .where(
                ProfileCategoryRequest.id == request_id,
                ProfileCategoryRequest.admin_id == admin_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if not request:
            return None
        if request.status != "pending":
            return {"error": "already_reviewed"}

        request.status = "rejected"
        request.reviewed_by = reviewer_id
        request.reviewed_at = datetime.now(timezone.utc)
        request.rejection_reason = rejection_reason
        request.review_token_hash = None
        request.review_token_expires_at = None
        db.commit()
        return _request_dict(request)


def reject_category_request_by_token(
    token_hash: str,
    rejection_reason: str | None = None,
):
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        request = db.execute(
            select(ProfileCategoryRequest)
            .where(
                ProfileCategoryRequest.review_token_hash == token_hash,
                ProfileCategoryRequest.review_token_expires_at > now,
                ProfileCategoryRequest.status == "pending",
            )
            .with_for_update()
        ).scalar_one_or_none()
        if not request:
            return None
        request.status = "rejected"
        request.reviewed_by = request.admin_id
        request.reviewed_at = now
        request.rejection_reason = rejection_reason
        request.review_token_hash = None
        request.review_token_expires_at = None
        db.commit()
        return _request_dict(request)
