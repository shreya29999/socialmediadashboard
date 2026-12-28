from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi import Query

from app.api.dependencies import get_current_superadmin
from app.core.helpers import normalize_email
from app.core.utils import create_access_token, hash_password
from app.services.onboarding import create_managed_account
from app.repositories.admin_repository import get_admin_overview_detail, get_admins_overview
from app.repositories.post_repository import get_all_posts_for_superadmin
from app.repositories.social_account_repository import list_social_accounts_for_superadmin
from app.repositories.approval_repository import superadmin_final_approve, superadmin_final_reject, get_posts_awaiting_admin_approval
from app.repositories.post_repository import get_post_by_id
from app.workers.tasks import publish_due_posts_task
from app.repositories.user_repository import (
    create_user,
    delete_managed_account,
    get_superadmin,
    get_user_by_email,
    get_user_by_id,
    get_managed_account,
    list_managed_accounts,
    set_account_active,
    set_account_role,
    get_user_reassignment_options,
    reassign_user,
    recommend_admin_for_downgrade,
    downgrade_admin_with_reassignment,
    list_temporary_assignments,
    get_user_assignment_history,
)
from app.services.activity_log import record_activity
from app.services.email import send_admin_reassignment_email
from app.repositories.activity_repository import list_activity
from app.schemas.auth import DashboardRejectRequest, RegisterRequest
from app.schemas.superadmin import (
    AccountRoleUpdate,
    AccountStatusUpdate,
    CreateAdminRequest,
    AdminPostApprovalPermissionUpdate,
    UserReassignmentRequest,
    AdminDowngradeRequest,
)


router = APIRouter(
    prefix="/superadmin",
    tags=["SuperAdmin"],
)


@router.get("/social-accounts")
def superadmin_get_social_accounts(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = None,
    platform: Optional[str] = None,
    organization_id: Optional[int] = Query(None, ge=1),
    user_id: Optional[int] = Query(None, ge=1),
    brand_id: Optional[int] = Query(None, ge=1),
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_superadmin),
):
    """List connected accounts across organizations without credential data."""
    if status and status.lower() != "connected":
        raise HTTPException(status_code=400, detail="status must be connected")
    accounts, total = list_social_accounts_for_superadmin(
        page=page, limit=limit, search=search, platform=platform,
        organization_id=organization_id, user_id=user_id,
        brand_id=brand_id, status=status,
    )
    return {"social_accounts": accounts, "total": total, "page": page, "limit": limit}


@router.post("/admins")
def create_admin_account(
    req: CreateAdminRequest,
    current_user: dict = Depends(get_current_superadmin),
):
    email = normalize_email(req.email)

    existing = get_user_by_email(email)

    if existing:
        raise HTTPException(
            status_code=400,
            detail="Email already registered",
        )

    org_name = req.org_name.strip()
    personal_name = req.personal_name.strip()

    if not org_name:
        raise HTTPException(
            status_code=400,
            detail="Organization name is required",
        )

    if not personal_name:
        raise HTTPException(status_code=400, detail="Personal name is required")

    try:
        user = create_managed_account(
            email,
            role="admin",
            invite_code=req.invite_code,
            personal_name=personal_name,
            org_name=org_name,
            address=req.address,
            can_self_approve_posts=req.can_self_approve_posts,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    record_activity("user.created_by_superadmin", "user", actor=current_user,
                    subject_user_id=user["id"], subject_email=user["email"],
                    entity_id=user["id"], details={"role": "admin"})

    return {
        "message": "Admin created successfully ✅",
        "user_id": user["id"],
        "email": user["email"],
        "personal_name": user["personal_name"],
        "invite_code": req.invite_code,
        "org_name": user["org_name"],
        "can_self_approve_posts": user["can_self_approve_posts"],
    }


@router.get("/organizations")
def superadmin_organizations(
    current_user: dict = Depends(get_current_superadmin),
):
    orgs = get_admins_overview()

    platform_totals = {}

    for org in orgs:
        for platform, count in (
            org["social_accounts"] or {}
        ).items():
            platform_totals[platform] = (
                platform_totals.get(platform, 0) + count
            )

    return {
        "organizations": orgs,
        "social_totals": platform_totals,
    }


@router.get("/organizations/{admin_id}")
def superadmin_organization_detail(
    admin_id: int,
    current_user: dict = Depends(get_current_superadmin),
):
    detail = get_admin_overview_detail(admin_id)

    if not detail:
        raise HTTPException(
            status_code=404,
            detail="Organization not found",
        )

    return detail


@router.post("/create")
def create_superadmin_account(
    req: RegisterRequest,
):
    email = normalize_email(req.email)

    existing = get_superadmin()

    if existing:
        raise HTTPException(
            status_code=400,
            detail="SuperAdmin already exists",
        )

    hashed = hash_password(req.password)

    try:
        user = create_user(
            email,
            hashed,
            role="superadmin",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    token = create_access_token(
        user["id"],
        user["email"],
        user.get("auth_version", 0),
    )

    return {
        "message": "SuperAdmin created ✅",
        "access_token": token,
        "role": "superadmin",
    }


@router.get("/users")
def superadmin_get_users(
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    role: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    current_user: dict = Depends(get_current_superadmin),
):
    if role and role.upper() not in {"USER", "ADMIN"}:
        raise HTTPException(status_code=400, detail="role must be USER or ADMIN")
    if status and status.upper() not in {"ACTIVE", "INACTIVE"}:
        raise HTTPException(status_code=400, detail="status must be ACTIVE or INACTIVE")
    users, total = list_managed_accounts(
        page, limit, role.lower() if role else None,
        status.upper() if status else None, search,
    )

    return {
        "users": users,
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/users/{user_id}")
def superadmin_get_user_detail(
    user_id: str,
    current_user: dict = Depends(get_current_superadmin),
):
    parsed_user_id = _parse_user_id(user_id)
    user = get_managed_account(parsed_user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User or Admin account not found")
    return user


@router.get("/users/{user_id}/reassignment-options")
def superadmin_user_reassignment_options(
    user_id: str,
    current_user: dict = Depends(get_current_superadmin),
):
    options = get_user_reassignment_options(_parse_user_id(user_id))
    if not options:
        raise HTTPException(status_code=404, detail="User account not found")
    return options


@router.put("/users/{user_id}/reassign")
def superadmin_reassign_user(
    user_id: str,
    req: UserReassignmentRequest,
    current_user: dict = Depends(get_current_superadmin),
):
    result = reassign_user(current_user["user_id"], _parse_user_id(user_id), req.new_admin_id)
    errors = {
        "unauthorized": (403, "SuperAdmin access required"),
        "user_not_found": (404, "User account not found"),
        "admin_not_found": (404, "Destination Admin not found"),
        "admin_inactive": (409, "Destination Admin is inactive"),
        "same_admin": (400, "User is already assigned to this Admin"),
        "organization_mismatch": (403, "Cross-organization reassignment is not allowed"),
    }
    if "error" in result:
        status_code, detail = errors[result["error"]]
        raise HTTPException(status_code=status_code, detail=detail)
    if result.get("user_email") and result.get("new_admin"):
        send_admin_reassignment_email(
            to_email=result["user_email"],
            user_name=result.get("user_name"),
            previous_admin=result.get("previous_admin"),
            new_admin=result["new_admin"],
        )
    record_activity("user.reassigned", "user", actor=current_user,
                    subject_user_id=_parse_user_id(user_id), entity_id=user_id,
                    details={"new_admin_id": req.new_admin_id})
    response_data = {key: result[key] for key in ("user_id", "previous_admin_id", "new_admin_id")}
    return {"success": True, "message": "User reassigned successfully.", "data": response_data}


@router.patch("/users/{user_id}/status")
def superadmin_set_user_status(
    user_id: str,
    req: AccountStatusUpdate,
    current_user: dict = Depends(get_current_superadmin),
):
    result = set_account_active(current_user["user_id"], _parse_user_id(user_id), req.is_active)
    if not result:
        raise HTTPException(status_code=404, detail="User or Admin account not found")
    record_activity("user.activated" if req.is_active else "user.deactivated", "user",
                    actor=current_user, subject_user_id=_parse_user_id(user_id), entity_id=user_id)
    return result


@router.patch("/users/{user_id}/role")
def superadmin_set_user_role(
    user_id: str,
    req: AccountRoleUpdate,
    current_user: dict = Depends(get_current_superadmin),
):
    parsed_user_id = _parse_user_id(user_id)
    requested_role = req.role.lower()
    if parsed_user_id == current_user["user_id"] and requested_role == "user":
        raise HTTPException(status_code=409, detail="You cannot downgrade your own account")
    target = get_managed_account(parsed_user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User or Admin account not found")
    if target["role"] == requested_role:
        raise HTTPException(status_code=400, detail="Account already has this role")
    result = set_account_role(current_user["user_id"], parsed_user_id, requested_role)
    if result and result.get("error") == "users_need_reassignment":
        raise HTTPException(status_code=409, detail="Reassign all managed users before downgrading this Admin")
    if not result:
        raise HTTPException(status_code=404, detail="User or Admin account not found")
    record_activity("user.role_changed", "user", actor=current_user,
                    subject_user_id=parsed_user_id, entity_id=parsed_user_id,
                    details={"new_role": requested_role, "previous_role": target["role"]})
    return result


@router.get("/admins/{admin_id}/downgrade-recommendation")
def superadmin_downgrade_recommendation(admin_id: int, current_user: dict = Depends(get_current_superadmin)):
    result = recommend_admin_for_downgrade(admin_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Admin account not found")
    return result


@router.post("/admins/{admin_id}/downgrade")
def superadmin_downgrade_admin(admin_id: int, req: AdminDowngradeRequest,
                               current_user: dict = Depends(get_current_superadmin)):
    result = downgrade_admin_with_reassignment(current_user["user_id"], admin_id, req.strategy,
        req.assignments, req.approved_admin_id, req.successor_admin_id)
    errors = {
        "unauthorized": (403, "SuperAdmin access required"), "admin_not_found": (404, "Admin account not found"),
        "no_eligible_admin": (409, "No eligible Admin is available; choose temporary assignment"),
        "stale_recommendation": (409, "Recommendation changed; review and approve the new recommendation"),
        "incomplete_assignments": (400, "Assignments must cover every user currently assigned to this Admin"),
        "invalid_destination": (409, "Destination must be active and eligible"),
        "organization_mismatch": (403, "Cross-organization reassignment is not allowed"),
        "invalid_strategy": (400, "Invalid reassignment strategy"),
        "successor_required": (400, "Choose an Admin to manage the former Admin account"),
    }
    if "error" in result:
        status_code, detail = errors[result["error"]]
        raise HTTPException(status_code=status_code, detail=detail)
    for reassignment in result.get("reassigned_users", []):
        send_admin_reassignment_email(
            to_email=reassignment["user_email"],
            user_name=reassignment.get("user_name"),
            previous_admin=reassignment.get("previous_admin"),
            new_admin=reassignment["new_admin"],
        )
    return {"success": True, "data": result}


@router.get("/temporary-assignments")
def superadmin_temporary_assignments(current_user: dict = Depends(get_current_superadmin)):
    return {"users": list_temporary_assignments()}


@router.get("/users/{user_id}/assignment-history")
def superadmin_user_assignment_history(user_id: str, current_user: dict = Depends(get_current_superadmin)):
    history = get_user_assignment_history(_parse_user_id(user_id))
    if history is None:
        raise HTTPException(status_code=404, detail="User account not found")
    return {"user_id": int(user_id), "history": history}


@router.patch("/admins/{admin_id}/self-approval")
def superadmin_set_admin_self_approval(
    admin_id: int,
    req: AdminPostApprovalPermissionUpdate,
    current_user: dict = Depends(get_current_superadmin),
):
    from app.db.models import User
    from app.db.session import SessionLocal
    with SessionLocal() as db:
        admin = db.get(User, admin_id)
        if not admin or admin.role != "admin" or admin.deleted_at is not None:
            raise HTTPException(status_code=404, detail="Admin account not found")
        admin.can_self_approve_posts = req.can_self_approve_posts
        db.commit()
        record_activity("admin.self_approval_permission_changed", "user", actor=current_user,
                        subject_user_id=admin_id, entity_id=admin_id,
                        details={"can_self_approve_posts": req.can_self_approve_posts})
        return {"admin_id": admin.id, "can_self_approve_posts": admin.can_self_approve_posts}


@router.delete("/users/{user_id}")
def superadmin_delete_user(
    user_id: str,
    current_user: dict = Depends(get_current_superadmin),
):
    parsed_user_id = _parse_user_id(user_id)
    if parsed_user_id == current_user["user_id"]:
        raise HTTPException(status_code=409, detail="You cannot delete your own account")
    result = delete_managed_account(current_user["user_id"], parsed_user_id)
    if not result:
        raise HTTPException(status_code=404, detail="User or Admin account not found")
    record_activity("user.deleted", "user", actor=current_user,
                    subject_user_id=parsed_user_id,
                    subject_email=result.get("email") if isinstance(result, dict) else None,
                    entity_id=parsed_user_id)
    return {"message": "Account deleted", "user": result}


def _parse_user_id(user_id: str) -> int:
    try:
        parsed = int(user_id)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid user ID") from exc
    if parsed < 1:
        raise HTTPException(status_code=400, detail="Invalid user ID")
    return parsed


@router.get("/posts")
def superadmin_get_all_posts(
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_superadmin),
):
    posts = get_all_posts_for_superadmin(
        status_filter=status,
    )

    return {
        "posts": posts,
        "total": len(posts) if posts else 0,
    }


@router.get("/activity")
def superadmin_get_activity(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    actor_user_id: Optional[int] = Query(None, ge=1),
    subject_user_id: Optional[int] = Query(None, ge=1),
    brand_id: Optional[int] = Query(None, ge=1),
    post_id: Optional[int] = Query(None, ge=1),
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    current_user: dict = Depends(get_current_superadmin),
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must be before date_to")
    entries, total = list_activity(
        page=page, limit=limit, actor_user_id=actor_user_id,
        subject_user_id=subject_user_id, brand_id=brand_id, post_id=post_id,
        action=action, entity_type=entity_type, date_from=date_from, date_to=date_to,
    )
    return {"activity": entries, "total": total, "page": page, "limit": limit}


@router.get("/posts/pending-approval")
def superadmin_pending_admin_posts(current_user: dict = Depends(get_current_superadmin)):
    posts = get_posts_awaiting_admin_approval()
    posts = [post for post in posts if (get_user_by_id(post["user_id"]) or {}).get("role") == "admin"]
    return {"pending": posts, "count": len(posts)}


@router.post("/posts/{post_id}/approve")
def superadmin_approve_admin_post(post_id: int, current_user: dict = Depends(get_current_superadmin)):
    post = get_post_by_id(post_id)
    owner = get_user_by_id(post["user_id"]) if post else None
    if not post or not owner or owner.get("role") != "admin":
        raise HTTPException(status_code=404, detail="Admin post not found")
    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(status_code=400, detail=f"Post status is: {post['status']}")
    superadmin_final_approve(post_id)
    record_activity("post.approved", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id,
                    details={"reviewer_role": "superadmin"})
    try:
        publish_due_posts_task.delay()
    except Exception:
        pass
    return {"post_id": post_id, "status": "approved"}


@router.post("/posts/{post_id}/reject")
def superadmin_reject_admin_post(post_id: int, req: DashboardRejectRequest, current_user: dict = Depends(get_current_superadmin)):
    post = get_post_by_id(post_id)
    owner = get_user_by_id(post["user_id"]) if post else None
    if not post or not owner or owner.get("role") != "admin":
        raise HTTPException(status_code=404, detail="Admin post not found")
    reason = req.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required")
    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(status_code=400, detail=f"Post status is: {post['status']}")
    superadmin_final_reject(post_id, reason)
    record_activity("post.rejected", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id,
                    details={"reviewer_role": "superadmin", "reason": reason})
    return {"post_id": post_id, "status": "cancelled", "reason": reason}
