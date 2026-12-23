import logging
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from app.api.dependencies import (
    get_current_admin,
    get_actor_user,
    require_owning_admin,
)
from app.core.helpers import normalize_email
from app.services.onboarding import create_managed_account
from app.services.activity_log import record_activity

from app.repositories.admin_repository import (
    get_all_users,
    get_users_for_admin,
)
from app.repositories.approval_repository import (
    admin_final_approve,
    admin_final_reject,
    get_posts_awaiting_admin_approval,
)
from app.repositories.category_repository import (
    approve_category_request,
    approve_category_request_by_token,
    create_profile_category,
    get_category_request_by_review_token,
    get_pending_category_requests,
    reject_category_request,
    reject_category_request_by_token,
)
from app.repositories.post_repository import get_post_by_id
from app.repositories.user_repository import (
    get_user_by_email,
    get_user_by_id,
)

from app.schemas.admin import CreateManagedUserRequest
from app.schemas.auth import DashboardRejectRequest
from app.schemas.categories import ProfileCategoryRequestCreate, ProfileCategoryRequestReject
from app.services.email import send_profile_category_decision_email
from app.core.utils import hash_token
from app.workers.tasks import publish_due_posts_task


router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
)
logger = logging.getLogger(__name__)


def _require_regular_admin(current_user: dict) -> dict:
    actor = get_actor_user(current_user)
    if not actor or actor.get("role") != "admin":
        raise HTTPException(
            status_code=403,
            detail="Only an assigned admin can review category requests.",
        )
    return actor


@router.post("/categories", status_code=201)
def admin_create_profile_category(
    req: ProfileCategoryRequestCreate,
    current_user: dict = Depends(get_current_admin),
):
    actor = _require_regular_admin(current_user)
    name = " ".join(req.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Category name cannot be empty.")

    parent_name = " ".join(req.parent_category_name.split()) if req.parent_category_name else None
    if req.request_type == "subcategory" and req.parent_category_id is None and not parent_name:
        raise HTTPException(status_code=422, detail="Choose a parent category for a subcategory.")
    if req.request_type == "category" and (req.parent_category_id is not None or parent_name):
        raise HTTPException(status_code=422, detail="A top-level category cannot have a parent.")

    try:
        category = create_profile_category(
            actor["id"], req.category_type, name,
            req.parent_category_id, parent_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_activity("category.created_by_admin", "category", actor=current_user,
                    entity_id=category.get("id") if isinstance(category, dict) else None,
                    details={"category_type": req.category_type, "name": name})
    return {"message": "Category created.", "category": category}


@router.get("/category-requests/pending")
def admin_get_pending_category_requests(
    current_user: dict = Depends(get_current_admin),
):
    actor = _require_regular_admin(current_user)
    requests = get_pending_category_requests(actor["id"])
    return {"requests": requests, "count": len(requests)}


@router.post("/category-requests/{request_id}/approve")
def admin_approve_category_request(
    request_id: int,
    current_user: dict = Depends(get_current_admin),
):
    actor = _require_regular_admin(current_user)
    result = approve_category_request(request_id, actor["id"], actor["id"])
    if result is None:
        raise HTTPException(status_code=404, detail="Pending category request not found.")
    if result.get("error") == "already_reviewed":
        raise HTTPException(status_code=409, detail="This request has already been reviewed.")
    if result.get("error") == "duplicate_category":
        raise HTTPException(
            status_code=409,
            detail="This category already exists for the user; the request was not approved.",
        )
    user = get_user_by_id(result["owner_user_id"])
    if user and not send_profile_category_decision_email(
        user["email"],
        result["category_type"],
        "subcategory" if result["parent_category_id"] or result["parent_category_name"] else "category",
        result["name"],
        approved=True,
    ):
        logger.warning("Category approval email delivery failed | category_id=%s", result["id"])
    record_activity("category_request.approved", "category_request", actor=current_user,
                    subject_user_id=result["owner_user_id"], entity_id=request_id,
                    details={"category_name": result["name"]})
    return {"message": "Category request approved.", "category": result}


@router.post("/category-requests/{request_id}/reject")
def admin_reject_category_request(
    request_id: int,
    req: ProfileCategoryRequestReject,
    current_user: dict = Depends(get_current_admin),
):
    actor = _require_regular_admin(current_user)
    reason = req.reason.strip() if req.reason else None
    result = reject_category_request(
        request_id, actor["id"], actor["id"], reason or None
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Pending category request not found.")
    if result.get("error") == "already_reviewed":
        raise HTTPException(status_code=409, detail="This request has already been reviewed.")
    user = get_user_by_id(result["user_id"])
    if user and not send_profile_category_decision_email(
        user["email"],
        result["category_type"],
        result["request_type"],
        result["name"],
        approved=False,
        rejection_reason=result.get("rejection_reason"),
    ):
        logger.warning("Category rejection email delivery failed | request_id=%s", request_id)
    record_activity("category_request.rejected", "category_request", actor=current_user,
                    subject_user_id=result["user_id"], entity_id=request_id,
                    details={"category_name": result["name"], "reason": result.get("rejection_reason")})
    return {"message": "Category request rejected.", "request": result}


def _category_review_result_page(title: str, message: str, success: bool) -> HTMLResponse:
    accent = "#15803d" if success else "#b91c1c"
    background = "#ecfdf5" if success else "#fef2f2"
    safe_title = escape(title)
    safe_message = escape(message)
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>{safe_title}</title><style>
        *{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;
        place-items:center;padding:24px;background:#f4f7fb;color:#172033;
        font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
        main{{width:min(100%,480px);padding:36px;border:1px solid #e5eaf1;
        border-radius:20px;background:white;box-shadow:0 20px 60px #17203318}}
        .mark{{width:52px;height:52px;display:grid;place-items:center;border-radius:16px;
        color:{accent};background:{background};font-size:27px;font-weight:700}}
        h1{{margin:22px 0 10px;font-size:27px;letter-spacing:-.03em}}
        p{{margin:0;color:#64748b;line-height:1.65}}
        </style></head><body><main><div class="mark" aria-hidden="true">{'✓' if success else '!'}</div>
        <h1>{safe_title}</h1><p>{safe_message}</p></main></body></html>"""
    )


@router.get("/category-requests/review", response_class=HTMLResponse)
def email_category_request_review_page(
    token: str = Query(..., min_length=1, max_length=128),
):
    request = get_category_request_by_review_token(hash_token(token))
    if not request:
        return _category_review_result_page(
            "Request unavailable",
            "This review link is invalid, expired, or has already been handled.",
            success=False,
        )

    safe_token = escape(token, quote=True)
    item = "subcategory" if request["request_type"] == "subcategory" else "category"
    parent = (
        f'<p class="parent">Under <strong>{escape(request["parent_category_name"])}</strong></p>'
        if request.get("parent_category_name")
        else ""
    )
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <meta name="color-scheme" content="light"><title>Review category request</title>
        <style>
        *{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;
        place-items:center;padding:24px;color:#172033;background:
        radial-gradient(ellipse at 10% 8%,#dbeafe 0,transparent 40%),
        radial-gradient(ellipse at 90% 90%,#ede9fe 0,transparent 38%),#f5f7fb;
        font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}}
        main{{width:min(100%,500px);padding:36px;border:1px solid #e7eaf0;
        border-radius:22px;background:#fffffff5;box-shadow:0 24px 70px #1f2d501f}}
        .eyebrow{{margin:0 0 8px;color:#64748b;font-size:12px;font-weight:700;
        letter-spacing:.1em;text-transform:uppercase}}h1{{margin:0;font-size:30px;letter-spacing:-.04em}}
        .intro{{margin:12px 0 22px;color:#64748b;line-height:1.6}}
        .request{{padding:18px;border:1px solid #e7eaf0;border-radius:14px;background:#f8fafc}}
        .request p{{margin:0 0 8px;line-height:1.5}}.request p:last-child{{margin-bottom:0}}
        .name{{font-size:20px;font-weight:700;color:#172033}}.meta{{color:#64748b;font-size:14px}}
        .actions{{display:grid;gap:11px;margin-top:24px}}button{{width:100%;min-height:48px;
        padding:12px 16px;border:1px solid transparent;border-radius:11px;font:inherit;
        font-weight:650;cursor:pointer;transition:transform .15s ease}}
        button:hover{{transform:translateY(-1px)}}button:focus-visible{{outline:3px solid #93c5fd;outline-offset:3px}}
        .approve{{color:white;background:#2563eb}}.reject{{color:#475569;border-color:#e2e8f0;background:white}}
        .note{{margin:20px 0 0;color:#94a3b8;font-size:12px;line-height:1.6}}
        @media(max-width:480px){{main{{padding:28px 22px}}}}
        @media(prefers-reduced-motion:reduce){{button{{transition:none}}}}
        </style></head><body><main><p class="eyebrow">Admin review</p>
        <h1>Category request</h1>
        <p class="intro">Review the request below and choose whether to make it available to this user.</p>
        <section class="request" aria-label="Request details">
        <p class="meta">Requested by</p><p><strong>{escape(request["user_email"])}</strong></p>
        <p class="meta">{escape(request["category_type"].title())} {item}</p>
        <p class="name">{escape(request["name"])}</p>{parent}</section>
        <div class="actions">
        <form method="post" action="/admin/category-request-email-review/approve?token={safe_token}">
        <button class="approve" type="submit">Approve request</button></form>
        <form method="post" action="/admin/category-request-email-review/reject?token={safe_token}">
        <button class="reject" type="submit">Reject request</button></form></div>
        <p class="note">This link expires in 7 days. Opening this page alone does not make a decision.</p>
        </main></body></html>"""
    )


@router.post("/category-request-email-review/approve", response_class=HTMLResponse)
def approve_category_request_from_email(
    token: str = Query(..., min_length=1, max_length=128),
):
    result = approve_category_request_by_token(hash_token(token))
    if result is None:
        return _category_review_result_page(
            "Request unavailable",
            "This review link is invalid, expired, or has already been handled.",
            success=False,
        )
    if result.get("error"):
        return _category_review_result_page(
            "Could not approve request",
            "This category already exists for the user. Review the pending request in the dashboard.",
            success=False,
        )
    user = get_user_by_id(result["owner_user_id"])
    notified = False
    if user:
        notified = send_profile_category_decision_email(
            user["email"],
            result["category_type"],
            result["request_type"],
            result["name"],
            approved=True,
        )
    return _category_review_result_page(
        "Request approved",
        "The category is now available to the user."
        + (" A confirmation email has been sent." if notified else ""),
        success=True,
    )


@router.post("/category-request-email-review/reject", response_class=HTMLResponse)
def reject_category_request_from_email(
    token: str = Query(..., min_length=1, max_length=128),
):
    result = reject_category_request_by_token(hash_token(token))
    if result is None:
        return _category_review_result_page(
            "Request unavailable",
            "This review link is invalid, expired, or has already been handled.",
            success=False,
        )
    user = get_user_by_id(result["user_id"])
    notified = False
    if user:
        notified = send_profile_category_decision_email(
            user["email"],
            result["category_type"],
            result["request_type"],
            result["name"],
            approved=False,
            rejection_reason=result.get("rejection_reason"),
        )
    return _category_review_result_page(
        "Request rejected",
        "The category was not added to the user’s available options."
        + (" A confirmation email has been sent." if notified else ""),
        success=True,
    )


@router.post("/users")
def admin_create_user(
    req: CreateManagedUserRequest,
    current_user: dict = Depends(get_current_admin),
):
    actor = get_actor_user(current_user)

    if not actor or actor["role"] != "admin":
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
        )

    email = normalize_email(req.email)

    existing = get_user_by_email(email)

    if existing:
        raise HTTPException(
            status_code=400,
            detail="Email already registered",
        )

    try:
        user = create_managed_account(
            email,
            role="user",
            admin_id=actor["id"],
            org_name=actor.get("org_name"),
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    record_activity("user.created_by_admin", "user", actor=current_user,
                    subject_user_id=user["id"], subject_email=user["email"],
                    entity_id=user["id"], details={"role": "user", "admin_id": actor["id"]})

    return {
        "message": "User created successfully ✅",
        "user_id": user["id"],
        "email": user["email"],
        "admin_id": actor["id"],
    }


@router.get("/users")
def admin_get_users(
    current_user: dict = Depends(get_current_admin),
):
    user = get_user_by_id(current_user["user_id"])

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    if user["role"] == "superadmin":
        users = get_all_users()
    else:
        users = get_users_for_admin(user["id"])

    return {
        "users": users,
        "total": len(users) if users else 0,
    }


@router.get("/pending")
def admin_get_pending(
    current_user: dict = Depends(get_current_admin),
):
    actor = get_actor_user(current_user)

    if not actor:
        raise HTTPException(
            status_code=403,
            detail="Admin access required",
        )

    if actor["role"] == "superadmin":
        posts = get_posts_awaiting_admin_approval()
    else:
        posts = get_posts_awaiting_admin_approval(
            actor["id"]
        )

    return {
        "pending": posts,
        "count": len(posts) if posts else 0,
    }


@router.post("/posts/{post_id}/approve")
def admin_approve_dashboard(
    post_id: int,
    current_user: dict = Depends(get_current_admin),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    require_owning_admin(
        post,
        current_user,
    )

    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post status is: {post['status']}",
        )

    admin_final_approve(post_id)
    record_activity("post.approved", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id,
                    details={"reviewer_role": "admin"})

    # Run the normal due-post selector immediately after approval. It will
    # publish this post if its scheduled time has arrived; future posts remain
    # queued for the periodic Celery Beat check.
    try:
        publish_due_posts_task.delay()
    except Exception:
        logger.exception(
            "Could not trigger due-post check after approving post %s",
            post_id,
        )

    return {
        "message": f"Post {post_id} approved. It will publish at its scheduled time.",
    }


@router.post("/posts/{post_id}/reject")
def admin_reject_dashboard(
    post_id: int,
    req: DashboardRejectRequest,
    current_user: dict = Depends(get_current_admin),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    require_owning_admin(
        post,
        current_user,
    )

    if post["status"] != "awaiting_admin_approval":
        raise HTTPException(
            status_code=400,
            detail=f"Post status is: {post['status']}",
        )

    reason = req.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="A rejection reason is required")

    admin_final_reject(
        post_id,
        reason,
    )
    record_activity("post.rejected", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id,
                    details={"reviewer_role": "admin", "reason": reason})

    return {
        "message": f"Post {post_id} rejected ❌",
        "reason": reason,
    }
