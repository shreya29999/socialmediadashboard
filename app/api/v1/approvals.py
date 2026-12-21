from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse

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
    superadmin_final_approve,
    superadmin_final_reject,
)
from app.repositories.worker_repository import mark_superadmin_token_used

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


@router.get("/{post_id}/superadmin-approve")
def superadmin_approve_email(post_id: int, token: str = Query(...)):
    post = get_post_by_id(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(status_code=400, detail=f"Post status is: {post['status']}")
    if not verify_confirmation_token(token, post.get("superadmin_token")):
        raise HTTPException(status_code=400, detail="Invalid or expired approval link")
    if post.get("superadmin_token_used"):
        raise HTTPException(status_code=400, detail="Approval link already used")

    superadmin_final_approve(post_id)
    mark_superadmin_token_used(post_id)
    try:
        publish_due_posts_task.delay()
    except Exception:
        logger.exception("Could not trigger publishing check after superadmin email approval for post %s", post_id)
    return {"message": "Post approved. It will publish at its scheduled time.", "post_id": post_id}


@router.get("/{post_id}/superadmin-reject", response_class=HTMLResponse)
def superadmin_reject_email_form(post_id: int, token: str = Query(...)):
    post = get_post_by_id(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(status_code=400, detail="This post is no longer awaiting approval")
    if not verify_confirmation_token(token, post.get("superadmin_token")) or post.get("superadmin_token_used"):
        raise HTTPException(status_code=400, detail="Invalid, expired, or already used approval link")
    safe_token = token.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>Reject post</title>
    <style>body{{font:16px Arial,sans-serif;max-width:620px;margin:48px auto;padding:0 20px;color:#1f2937}}textarea{{box-sizing:border-box;width:100%;min-height:130px;padding:12px;border:1px solid #cbd5e1;border-radius:8px}}button{{margin-top:14px;background:#b91c1c;color:white;border:0;border-radius:6px;padding:11px 18px;cursor:pointer}}</style></head>
    <body><h2>Reject this post?</h2><p>Enter a reason to send with your decision.</p>
    <form method="post" action="/approvals/{post_id}/superadmin-reject?token={safe_token}">
      <textarea name="reason" required maxlength="2000" placeholder="Reason for rejection"></textarea><br>
      <button type="submit">Reject post</button>
    </form></body></html>"""


@router.post("/{post_id}/superadmin-reject", response_class=HTMLResponse)
def superadmin_reject_email_submit(
    post_id: int,
    token: str = Query(...),
    reason: str = Form(..., min_length=1, max_length=2000),
):
    post = get_post_by_id(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(status_code=400, detail="This post is no longer awaiting approval")
    if not verify_confirmation_token(token, post.get("superadmin_token")) or post.get("superadmin_token_used"):
        raise HTTPException(status_code=400, detail="Invalid, expired, or already used approval link")
    clean_reason = reason.strip()
    if not clean_reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required")
    superadmin_final_reject(post_id, clean_reason)
    mark_superadmin_token_used(post_id)
    return HTMLResponse("<h2>Post rejected</h2><p>Your decision was recorded.</p>")
