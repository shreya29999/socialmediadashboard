from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import get_current_user
from app.core.utils import verify_confirmation_token
from app.core.logging import logger

from app.repositories.post_repository import (
    get_post_by_id,
    mark_token_used,
)
from app.core.utils import utc_datetime_to_isoformat

from app.repositories.approval_repository import (
    admin_final_approve,
    admin_final_reject,
    get_posts_awaiting_hr_approval,
    update_hr_approval,
)

from app.schemas.auth import DashboardRejectRequest, RejectRequest

from app.workers.tasks import escalate_to_admin, publish_due_posts_task


router = APIRouter(
    prefix="/approvals",
    tags=["Approvals"],
)


@router.get("/hr/pending")
def hr_get_pending(
    current_user: dict = Depends(get_current_user),
):
    posts = get_posts_awaiting_hr_approval(current_user["user_id"])
    return {
        "pending": posts,
        "count": len(posts),
    }


@router.post("/hr/{post_id}/approve")
def hr_approve_dashboard(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Not your post")
    if post["status"] != "awaiting_hr_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post is not awaiting User approval. Current status: {post['status']}",
        )

    mark_token_used(post_id)
    update_hr_approval(post_id, "approved")
    escalate_to_admin(post_id, "approved")

    return {
        "message": "User approved. Post is now waiting for admin final approval.",
        "post_id": post_id,
    }


@router.post("/hr/{post_id}/reject")
def hr_reject_dashboard(
    post_id: int,
    req: DashboardRejectRequest,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Not your post")
    if post["status"] != "awaiting_hr_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post is not awaiting User approval. Current status: {post['status']}",
        )
    reason = req.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required")

    mark_token_used(post_id)
    update_hr_approval(post_id, "rejected", reason)
    escalate_to_admin(post_id, "rejected", reason)

    return {
        "message": "User rejected the post.",
        "post_id": post_id,
        "reason": reason,
    }


# ============================================================
# USER APPROVE
# ============================================================

@router.get("/{post_id}/hr-approve")
def hr_approve(
    post_id: int,
    token: str = Query(...),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if not verify_confirmation_token(
        token,
        post["confirmation_token"],
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired token",
        )

    if post["token_used"]:
        raise HTTPException(
            status_code=400,
            detail="Token already used",
        )

    if post["status"] != "awaiting_hr_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post is not awaiting User approval. Current status: {post['status']}",
        )

    # Mark user confirmation token as used
    mark_token_used(post_id)

    # Update user approval status
    update_hr_approval(
        post_id,
        "approved",
    )

    escalate_to_admin(post_id, "approved")

    return {
        "message": "User approved. Post is now waiting for admin final approval.",
        "post_id": post_id,
        "scheduled_at": utc_datetime_to_isoformat(post["scheduled_at"]),
    }


# ============================================================
# USER REJECT
# ============================================================

@router.post("/{post_id}/hr-reject")
def hr_reject(
    post_id: int,
    req: RejectRequest,
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if not verify_confirmation_token(
        req.token,
        post["confirmation_token"],
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid token",
        )

    if post["token_used"]:
        raise HTTPException(
            status_code=400,
            detail="Token already used",
        )

    if post["status"] != "awaiting_hr_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post status is: {post['status']}",
        )

    # Mark token as used
    mark_token_used(post_id)

    # Update user status to rejected
    update_hr_approval(
        post_id,
        "rejected",
        req.reason,
    )

    escalate_to_admin(post_id, "rejected", req.reason)

    return {
        "message": "User rejected the post.",
        "post_id": post_id,
        "reason": req.reason,
    }


# ============================================================
# ADMIN APPROVE
# ============================================================
# Kept for compatibility with the existing application.
# It is no longer part of the normal user approval flow.
# ============================================================

@router.get("/{post_id}/admin-approve")
def admin_approve_email(
    post_id: int,
    token: str = Query(...),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post status is: {post['status']}",
        )

    if not verify_confirmation_token(
        token,
        post["admin_token"],
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired token",
        )

    if post["admin_token_used"]:
        raise HTTPException(
            status_code=400,
            detail="Token already used",
        )

    admin_final_approve(post_id)

    # The email link is a separate approval route from the admin dashboard.
    # Trigger the same due-post check here so already-due posts are queued
    # immediately; future posts remain for the scheduled Celery Beat check.
    try:
        publish_due_posts_task.delay()
    except Exception:
        logger.exception(
            "Could not trigger due-post check after email approval for post %s",
            post_id,
        )

    return {
        "message": "Admin approved. The post will publish at its scheduled time.",
        "post_id": post_id,
    }


# ============================================================
# ADMIN REJECT
# ============================================================

@router.post("/{post_id}/admin-reject")
def admin_reject_email(
    post_id: int,
    req: RejectRequest,
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post status is: {post['status']}",
        )

    if not verify_confirmation_token(
        req.token,
        post["admin_token"],
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid token",
        )

    if post["admin_token_used"]:
        raise HTTPException(
            status_code=400,
            detail="Token already used",
        )

    admin_final_reject(
        post_id,
        req.reason,
    )

    return {
        "message": "Admin rejected. Post cancelled.",
        "post_id": post_id,
        "reason": req.reason,
    }
