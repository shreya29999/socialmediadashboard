from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from app.ai.event_fetcher import (
    generate_media_url,
    generate_post_content_from_title,
)
from app.api.dependencies import (
    can_access_resource,
    get_actor_user,
    get_current_user,
)
from app.core.config import BASE_URL, FRONTEND_URL
from app.core.logging import logger
from app.infrastructure.response_cache import (
    POSTS_TTL_SECONDS,
    get_cached_response,
    make_cache_key,
    set_cached_response,
)
from app.core.utils import (
    calculate_next_dates as calc_dates,
    build_schedule_label,
    generate_confirmation_token,
    generate_post_preview,
    hash_token,
    parse_schedule_datetime,
    schedule_datetime_to_utc_naive,
    format_schedule_for_email,
    utc_datetime_to_isoformat,
)
from app.repositories.approval_repository import create_approval_stage, update_admin_approval
from app.repositories.notification_repository import create_notification
from app.repositories.post_repository import (
    approve_post,
    create_post_template,
    create_scheduled_post,
    delete_post as delete_post_record,
    get_post_by_id,
    get_posts_by_status,
    get_posts_by_status_for_admin,
    get_template_by_id,
    pause_template,
    resume_template,
    update_post,
    update_post_status,
    update_post_template,
)
from app.repositories.user_repository import get_user_by_id
from app.services.superadmin_approval import email_superadmin_post_approval

from app.repositories.brand_repository import get_brand_by_id
from app.repositories.social_account_repository import (
    get_brand_social_account_by_id,
)
from app.repositories.worker_repository import create_post_targets, save_admin_token
from app.schemas.posts import (
    CreatePostRequest,
    GeneratePostRequest,   
    SubmitPostRequest,
    UpdatePostRequest,
)
from app.services.email import send_admin_approval_email
from app.services.activity_log import record_activity

from app.workers.tasks import (
    publish_post_task,
    generate_post_task,
    send_confirmation_task,
)
from app.workers.celery_app import celery_app

router = APIRouter(
    tags=["Posts"],
)


def _ensure_manual_publish_allowed(post: dict):
    owner = get_user_by_id(post["user_id"])
    if owner and owner.get("admin_id") and owner.get("role") not in ("admin", "superadmin"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Posts assigned to an admin must complete approval and publish "
                "at their scheduled time."
            ),
        )


def _queue_admin_post_for_superadmin(post: dict) -> None:
    """Route an admin's direct publish request to the superadmin review queue."""
    scheduled_at = datetime.now(timezone.utc)
    update_post(
        post["id"],
        scheduled_at=schedule_datetime_to_utc_naive(scheduled_at),
        status="awaiting_admin_approval",
        clear_confirmation=True,
    )
    create_approval_stage(post["id"])
    update_admin_approval(post["id"], "pending")
    if not email_superadmin_post_approval(post["id"]):
        logger.error("Could not email superadmin approval request for post %s", post["id"])


# @router.post("/posts/")
# def create_post(
#     req: CreatePostRequest,
#     current_user: dict = Depends(get_current_user),
# ):
#     user_id = current_user["user_id"]

#     start = datetime.fromisoformat(
#         req.start_date.replace("Z", "+00:00")
#     )

#     end = (
#         datetime.fromisoformat(
#             req.end_date.replace("Z", "+00:00")
#         )
#         if req.end_date
#         else None
#     )

#     template = create_post_template(
#         user_id=user_id,
#         content_text=req.content_text,
#         media_url=req.media_url,
#         platforms=req.platforms,
#         recurrence_type=req.recurrence_type,
#         interval_days=req.interval_days,
#         start_date=start,
#         end_date=end,
#         max_occurrences=req.max_occurrences,
#         timezone=req.timezone,
#     )

#     template_id = template["id"]

#     dates = calc_dates(
#         recurrence_type=req.recurrence_type,
#         start_date=start,
#         interval_days=req.interval_days,
#         count=30,
#         end_date=end,
#         max_occurrences=req.max_occurrences,
#     )

#     created_posts = []

#     for scheduled_date in dates:
#         post = create_scheduled_post(
#             template_id,
#             scheduled_date,
#         )

#         created_posts.append(
#             {
#                 "post_id": post["id"],
#                 "scheduled_at": scheduled_date.isoformat(),
#             }
#         )

#     return {
#         "message": "Post scheduled successfully ✅",
#         "template_id": template_id,
#         "total_scheduled": len(created_posts),
#         "upcoming_posts": created_posts[:5],
#     }

@router.post("/posts/")
def create_post(
    req: CreatePostRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]

    # ---------------------------------------------------------
    # 1. Validate selected brand
    # ---------------------------------------------------------
    brand = get_brand_by_id(
        user_id=user_id,
        brand_id=req.brand_id,
    )

    if not brand:
        raise HTTPException(
            status_code=404,
            detail="Brand not found or you do not have access to this brand",
        )

    # ---------------------------------------------------------
    # 2. Validate selected social accounts
    # ---------------------------------------------------------
    selected_accounts = []

    for account_id in req.social_account_ids:
        account = get_brand_social_account_by_id(
            account_id=account_id,
            user_id=user_id,
            brand_id=req.brand_id,
        )

        if not account:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Social account {account_id} "
                    "does not belong to the selected brand"
                ),
            )

        selected_accounts.append(account)

    # ---------------------------------------------------------
    # 3. Prepare post targets
    # ---------------------------------------------------------
    post_targets = [
        {
            "social_account_id": account["id"],
            "platform": account["platform"],
        }
        for account in selected_accounts
    ]

    # ---------------------------------------------------------
    # 4. Parse dates
    # ---------------------------------------------------------
    schedule_timezone = req.timezone
    if not schedule_timezone:
        owner = get_user_by_id(user_id)
        schedule_timezone = (owner or {}).get("timezone") or "UTC"
    try:
        start_local = parse_schedule_datetime(
            req.start_date,
            schedule_timezone,
        )
        end_local = (
            parse_schedule_datetime(req.end_date, schedule_timezone)
            if req.end_date
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    start = schedule_datetime_to_utc_naive(start_local)
    end = (
        schedule_datetime_to_utc_naive(end_local)
        if end_local is not None
        else None
    )

    # ---------------------------------------------------------
    # 5. Create post template
    # ---------------------------------------------------------
    template = create_post_template(
        user_id=user_id,
        brand_id=req.brand_id,
        content_text=req.content_text,
        generation_title=req.title,
        media_url=req.media_url,
        platforms=req.platforms,
        recurrence_type=req.recurrence_type,
        interval_days=req.interval_days,
        start_date=start,
        end_date=end,
        max_occurrences=req.max_occurrences,
        timezone=schedule_timezone,
    )

    template_id = template["id"]

    # ---------------------------------------------------------
    # 6. Calculate scheduled dates
    # ---------------------------------------------------------
    dates = calc_dates(
        recurrence_type=req.recurrence_type,
        start_date=start_local,
        interval_days=req.interval_days,
        count=30,
        end_date=end_local,
        max_occurrences=req.max_occurrences,
    )

    created_posts = []

    # ---------------------------------------------------------
    # 7. Create scheduled posts + targets
    # ---------------------------------------------------------
    for scheduled_date in dates:

        post = create_scheduled_post(
            template_id,
            schedule_datetime_to_utc_naive(scheduled_date),
        )

        create_post_targets(
            scheduled_post_id=post["id"],
            targets=post_targets,
        )

        created_posts.append(
            {
                "post_id": post["id"],
                "scheduled_at": utc_datetime_to_isoformat(scheduled_date),
            }
        )

    # Trigger approval emails immediately after the scheduled posts exist.
    # The periodic task remains as a fallback for posts created elsewhere.
    send_confirmation_task.delay()

    for created in created_posts:
        record_activity("post.created", "post", actor=current_user,
                        subject_user_id=user_id, brand_id=req.brand_id,
                        brand_name=brand.get("name"), post_id=created["post_id"],
                        entity_id=created["post_id"], details={"template_id": template_id,
                        "status": "scheduled", "platforms": list(req.platforms)})

    # ---------------------------------------------------------
    # 8. Response
    # ---------------------------------------------------------
    return {
        "message": "Post scheduled successfully ✅",
        "template_id": template_id,
        "title": req.title,
        "brand_id": req.brand_id,
        "social_account_ids": req.social_account_ids,
        "total_scheduled": len(created_posts),
        "upcoming_posts": created_posts[:5],
    }


def _serialize_post_timestamps(posts: list[dict]) -> list[dict]:
    serialized_posts = []
    for post in posts:
        serialized = dict(post)
        for field in ("scheduled_at", "created_at", "approved_at"):
            value = serialized.get(field)
            if isinstance(value, datetime):
                serialized[field] = utc_datetime_to_isoformat(value)
        serialized_posts.append(serialized)
    return serialized_posts


@router.get("/posts/")
def list_posts(
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    actor = get_actor_user(current_user)
    status_filter = "posted" if status == "published" else status

    cache_key = None
    if actor and actor.get("role") not in {"admin", "superadmin"}:
        cache_key = make_cache_key(
            "posts",
            current_user["user_id"],
            {"status": status_filter, "role": actor.get("role")},
        )
        cached = get_cached_response(cache_key)
        if cached is not None:
            return cached

    if actor and actor.get("role") == "admin":
        posts = _serialize_post_timestamps(
            get_posts_by_status_for_admin(actor["id"], status_filter)
        )

        response = {
            "posts": posts,
            "total": len(posts),
        }
        if cache_key:
            set_cached_response(cache_key, response, POSTS_TTL_SECONDS)
        return response

    user_id = current_user["user_id"]
    posts = _serialize_post_timestamps(
        get_posts_by_status(user_id, status_filter)
    )

    response = {
        "posts": posts,
        "total": len(posts),
    }
    if cache_key:
        set_cached_response(cache_key, response, POSTS_TTL_SECONDS)
    return response


@router.get("/posts/upcoming")
def get_upcoming_posts(
    current_user: dict = Depends(get_current_user),
):
    actor = get_actor_user(current_user)

    cache_key = None
    if actor and actor.get("role") not in {"admin", "superadmin"}:
        cache_key = make_cache_key(
            "posts",
            current_user["user_id"],
            {"view": "upcoming", "role": actor.get("role")},
        )
        cached = get_cached_response(cache_key)
        if cached is not None:
            return cached

    if actor and actor.get("role") == "admin":
        posts = get_posts_by_status_for_admin(
            actor["id"],
            "scheduled",
        )
    else:
        posts = get_posts_by_status(
            current_user["user_id"],
            "scheduled",
        )

    upcoming = []

    for post in posts or []:
        scheduled_at = post.get("scheduled_at")

        if isinstance(scheduled_at, datetime):
            scheduled_at = utc_datetime_to_isoformat(scheduled_at)

        content = post.get("content_text") or ""

        if len(content) > 50:
            content = content[:50].rstrip() + "..."

        upcoming.append(
            {
                "post_id": post.get("id"),
                "scheduled_at": scheduled_at,
                "content": content,
            }
        )

    response = {
        "upcoming": upcoming,
        "total": len(posts) if posts else 0,
    }
    if cache_key:
        set_cached_response(cache_key, response, POSTS_TTL_SECONDS)
    return response


@router.post("/posts/generate", status_code=202)
async def generate_ai_post(
    req: GeneratePostRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    brand_id = req.brand_id
    if brand_id is not None and not get_brand_by_id(user_id=user_id, brand_id=brand_id):
        raise HTTPException(
            status_code=404,
            detail="Brand not found or you do not have access to this brand",
        )
    title = (req.title or "").strip()
    creative_direction = (req.creative_direction or "").strip() or None
    regeneration_feedback = (
        (req.regeneration_feedback or "").strip() or None
        if req.post_id is not None
        else None
    )
    platforms = [platform.value for platform in req.platforms or []]

    if req.post_id is not None:
        existing_post = get_post_by_id(req.post_id)
        if not existing_post:
            raise HTTPException(status_code=404, detail="Post not found")
        if existing_post["user_id"] != user_id:
            raise HTTPException(status_code=403, detail="Not your post")
        if existing_post["status"] != "draft":
            raise HTTPException(status_code=400, detail="Only drafts can be regenerated")
        if brand_id is None:
            brand_id = existing_post.get("brand_id")

        regeneration_count = int(existing_post.get("regeneration_count") or 0)
        if regeneration_count >= 1 and not regeneration_feedback:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Please provide feedback before the second and subsequent "
                    "regenerations."
                ),
            )

        title = (
            existing_post.get("generation_title") or title
        ).strip()
        stored_platforms = existing_post.get("platforms") or []
        if stored_platforms:
            platforms = [
                str(getattr(platform, "value", platform))
                for platform in stored_platforms
            ]

    if len(title) < 3:
        raise HTTPException(
            status_code=400,
            detail=(
                "The original generation title is missing or invalid for "
                "this draft. Provide the original title once to enable "
                "regeneration."
            ),
        )

    if not platforms:
        raise HTTPException(
            status_code=400,
            detail=(
                "No platforms are saved for this post. Select at least one "
                "platform to regenerate it."
            ),
        )

    try:
        task = generate_post_task.delay(
            user_id=user_id,
            title=title,
            creative_direction=creative_direction,
            regeneration_feedback=regeneration_feedback,
            platforms=platforms,
            generate_image=req.generate_image,
            existing_post_id=req.post_id,
            brand_id=brand_id,
            scheduled_at=(
                req.scheduled_at.isoformat()
                if req.scheduled_at
                else None
            ),
        )
        

        logger.info(
            "AI post generation queued | user_id=%s | task_id=%s | "
            "creative_direction_provided=%s",
            user_id,
            task.id,
            bool(creative_direction),
        )

        return {
            "message": "Post generation queued successfully",
            "status": "queued",
            "task_id": task.id,
        }

    except Exception:
        logger.exception(
            "Failed to queue AI post generation | user_id=%s",
            user_id,
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to queue social media post generation",
        )

@router.get("/posts/generate/status/{task_id}")
def get_generate_post_status(
    task_id: str,
    current_user: dict = Depends(get_current_user),
):
    task = celery_app.AsyncResult(task_id)

    response = {
        "task_id": task_id,
        "status": task.status,
    }

    if task.status == "SUCCESS":
        response["result"] = task.result

    elif task.status == "FAILURE":
        response["error"] = str(task.result)

    return response



@router.get("/posts/{post_id}")
def get_post(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if not can_access_resource(post["user_id"], current_user):
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    response_post = dict(post)
    response_post.pop("timezone", None)
    return _serialize_post_timestamps([response_post])[0]


@router.put("/posts/{post_id}")
def edit_post(
    post_id: int,
    req: UpdatePostRequest,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if post["status"] not in (
        "draft",
        "scheduled",
        "awaiting_hr_approval",
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot edit post with status: {post['status']}",
        )

    updates = []

    if req.content_text is not None:
        updates.append("content_text")

    if req.media_url is not None:
        updates.append("media_url")

    if req.platforms is not None:
        updates.append("platforms")

    if req.scheduled_at is not None:
        updates.append("scheduled_at")

    if post["status"] == "draft" and req.scheduled_at is not None:
        raise HTTPException(
            status_code=400,
            detail="Submit the draft to schedule it",
        )

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No fields to update",
        )
    if req.timezone is not None and req.scheduled_at is None:
        raise HTTPException(
            status_code=400,
            detail="timezone can only be updated with scheduled_at",
        )

    template_data = {}
    post_data = {"clear_confirmation": True}
    if post["status"] != "draft":
        post_data["status"] = "scheduled"

    if req.content_text is not None:
        template_data["content_text"] = req.content_text

    if req.media_url is not None:
        template_data["media_url"] = req.media_url

    if req.platforms is not None:
        template_data["platforms"] = req.platforms

    if req.scheduled_at is not None:
        template = get_template_by_id(post["template_id"])
        owner = (
            get_user_by_id(current_user["user_id"])
            if not req.timezone
            else None
        )
        schedule_timezone = (
            req.timezone
            or (owner or {}).get("timezone")
            or (template or {}).get("timezone")
            or "UTC"
        )
        try:
            new_dt = parse_schedule_datetime(
                req.scheduled_at,
                schedule_timezone,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        post_data["scheduled_at"] = schedule_datetime_to_utc_naive(new_dt)
        template_data["timezone"] = schedule_timezone

    update_post(
        post_id,
        **post_data,
    )

    if template_data:
        update_post_template(
            post["template_id"],
            **template_data,
        )

    if req.scheduled_at is not None:
        send_confirmation_task.delay()

    record_activity("post.updated", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id,
                    entity_id=post_id, details={"fields": updates})

    return {
        "message": f"Post {post_id} updated ✅",
        "post_id": post_id,
    }


@router.delete("/posts/{post_id}")
def delete_post(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if post["status"] == "posted":
        raise HTTPException(
            status_code=400,
            detail="Cannot delete an already published post",
        )

    delete_post_record(post_id)
    record_activity("post.deleted", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id,
                    entity_id=post_id, details={"previous_status": post["status"]})

    return {
        "message": f"Post {post_id} deleted ✅",
    }


@router.post("/posts/{post_id}/submit", status_code=202)
def submit_draft_for_approval(
    post_id: int,
    req: SubmitPostRequest,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Not your post")

    if post["status"] != "draft":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot submit post with status: {post['status']}",
        )

    template = get_template_by_id(post["template_id"])
    owner = (
        get_user_by_id(current_user["user_id"])
        if not req.timezone
        else None
    )
    schedule_timezone = (
        req.timezone
        or (owner or {}).get("timezone")
        or (template or {}).get("timezone")
        or "UTC"
    )
    try:
        scheduled_at_local = parse_schedule_datetime(
            req.scheduled_at,
            schedule_timezone,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    update_post(
        post_id,
        scheduled_at=schedule_datetime_to_utc_naive(scheduled_at_local),
        status="scheduled",
        clear_confirmation=True,
    )
    update_post_template(
        post["template_id"],
        timezone=schedule_timezone,
    )
    send_confirmation_task.delay()

    record_activity("post.submitted_for_approval", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id)

    return {
        "message": f"Post {post_id} submitted for approval",
        "post_id": post_id,
        "status": "scheduled",
        "scheduled_at": utc_datetime_to_isoformat(scheduled_at_local),
    }


@router.post("/posts/{post_id}/publish")
def publish_now(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if post.get("reposted_from_id"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Reposts can only be approved via the confirmation "
                "link emailed to you, not published directly."
            ),
        )

    owner = get_user_by_id(post["user_id"])
    if (
        owner
        and owner.get("admin_id")
        and owner.get("role") not in ("admin", "superadmin")
        and post["status"] == "draft"
    ):
        scheduled_at = datetime.now(timezone.utc)
        schedule_timezone = (
            post.get("timezone")
            or owner.get("timezone")
            or "UTC"
        )
        update_post(
            post_id,
            scheduled_at=schedule_datetime_to_utc_naive(scheduled_at),
            status="scheduled",
            clear_confirmation=True,
        )
        update_post_template(
            post["template_id"],
            timezone=schedule_timezone,
        )
        send_confirmation_task.delay()
        return {
            "message": f"Post {post_id} submitted for approval",
            "post_id": post_id,
            "status": "scheduled",
            "scheduled_at": utc_datetime_to_isoformat(scheduled_at),
        }

    _ensure_manual_publish_allowed(post)

    if post["status"] in (
        "awaiting_hr_approval",
        "awaiting_admin_approval",
    ):
        raise HTTPException(
            status_code=400,
            detail="Post must complete its approval workflow before publishing.",
        )

    if post["status"] == "posted":
        raise HTTPException(
            status_code=400,
            detail="Post already published",
        )

    if post["status"] == "posting":
        raise HTTPException(
            status_code=400,
            detail="Post is currently being published",
        )

    if (
        owner
        and owner.get("role") == "admin"
        and not owner.get("can_self_approve_posts", False)
    ):
        _queue_admin_post_for_superadmin(post)
        return {
            "message": f"Post {post_id} submitted for superadmin approval",
            "post_id": post_id,
            "status": "awaiting_admin_approval",
        }

    # Direct publish is not a scheduled-time request, so the lead-time rule does not apply.
    approve_post(post_id)
    publish_post_task.delay(post_id)
    record_activity("post.publish_requested", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id,
                    details={"mode": "immediate"})

    return {
        "message": (
            f"Post {post_id} queued for immediate publishing ✅"
        ),
        "post_id": post_id,
    }


@router.patch("/posts/{post_id}/skip")
def skip_post(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if post["status"] != "scheduled":
        raise HTTPException(
            status_code=400,
            detail=f"Cannot skip post with status: {post['status']}",
        )

    update_post_status(
        post_id,
        "skipped",
    )
    record_activity("post.skipped", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id)

    return {
        "message": f"Post {post_id} skipped ✅",
    }


@router.patch("/posts/{post_id}/retry")
def retry_post(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if post["status"] not in (
        "failed",
        "expired",
    ):
        raise HTTPException(
            status_code=400,
            detail="Can only retry failed/expired posts",
        )

    _ensure_manual_publish_allowed(post)

    owner = get_user_by_id(post["user_id"])
    if owner and owner.get("role") == "admin" and not owner.get("can_self_approve_posts", False):
        _queue_admin_post_for_superadmin(post)
        return {
            "message": f"Post {post_id} submitted for superadmin approval",
            "post_id": post_id,
            "status": "awaiting_admin_approval",
        }

    approve_post(post_id)
    publish_post_task.delay(post_id)
    record_activity("post.retry_requested", "post", actor=current_user,
                    subject_user_id=post["user_id"], post_id=post_id, entity_id=post_id)

    return {
        "message": f"Post {post_id} queued for retry ✅",
    }


@router.patch("/templates/{template_id}/pause")
def pause_automation(
    template_id: int,
    current_user: dict = Depends(get_current_user),
):
    template = get_template_by_id(template_id)

    if not template:
        raise HTTPException(
            status_code=404,
            detail="Template not found",
        )

    if template["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your template",
        )

    pause_template(template_id)
    record_activity("automation.paused", "post_template", actor=current_user,
                    subject_user_id=template["user_id"], entity_id=template_id)

    return {
        "message": "Automation paused ⏸️",
    }


@router.patch("/templates/{template_id}/resume")
def resume_automation(
    template_id: int,
    current_user: dict = Depends(get_current_user),
):
    template = get_template_by_id(template_id)

    if not template:
        raise HTTPException(
            status_code=404,
            detail="Template not found",
        )

    if template["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your template",
        )

    resume_template(template_id)
    record_activity("automation.resumed", "post_template", actor=current_user,
                    subject_user_id=template["user_id"], entity_id=template_id)

    return {
        "message": "Automation resumed ▶️",
    }


@router.get("/posts/{post_id}/preview")
def preview_post(
    post_id: int,
    current_user: dict = Depends(get_current_user),
):
    post = get_post_by_id(post_id)

    if not post:
        raise HTTPException(
            status_code=404,
            detail="Post not found",
        )

    if post["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    preview = generate_post_preview(post)

    return {
        "post_id": post_id,
        "preview": preview,
    }


@router.post("/posts/{post_id}/repost")
def repost(
    post_id: int,
    req: CreatePostRequest,
    current_user: dict = Depends(get_current_user),
):
    original = get_post_by_id(post_id)

    if not original:
        raise HTTPException(
            status_code=404,
            detail="Original post not found",
        )

    if original["user_id"] != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Not your post",
        )

    if original["status"] != "posted":
        raise HTTPException(
            status_code=400,
            detail="Can only repost published posts",
        )

    user_id = current_user["user_id"]
    post_title = (
        req.title
        or original.get("title")
        or original.get("generation_title")
    )

    schedule_timezone = req.timezone
    owner = get_user_by_id(user_id)
    if not schedule_timezone:
        schedule_timezone = (owner or {}).get("timezone") or "UTC"
    try:
        start_local = parse_schedule_datetime(
            req.start_date,
            schedule_timezone,
        )
        end_local = (
            parse_schedule_datetime(req.end_date, schedule_timezone)
            if req.end_date
            else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    template = create_post_template(
        user_id=user_id,
        brand_id=original.get("brand_id"),
        content_text=req.content_text,
        generation_title=post_title,
        media_url=req.media_url,
        platforms=req.platforms,
        recurrence_type=req.recurrence_type,
        interval_days=req.interval_days,
        start_date=schedule_datetime_to_utc_naive(start_local),
        end_date=(
            schedule_datetime_to_utc_naive(end_local)
            if end_local is not None
            else None
        ),
        max_occurrences=req.max_occurrences,
        timezone=schedule_timezone,
    )

    post = create_scheduled_post(
        template["id"],
        schedule_datetime_to_utc_naive(start_local),
        reposted_from_id=post_id,
    )

    new_post_id = post["id"]
    record_activity("post.reposted", "post", actor=current_user,
                    subject_user_id=user_id, post_id=new_post_id, entity_id=new_post_id,
                    brand_id=original.get("brand_id"),
                    details={"source_post_id": post_id, "status": "awaiting_admin_approval"})

    create_approval_stage(new_post_id)

    if not owner:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    raw_token = generate_confirmation_token()
    hashed = hash_token(raw_token)

    save_admin_token(
        new_post_id,
        hashed,
    )

    update_post_status(
        new_post_id,
        "awaiting_admin_approval",
    )

    approve_url = (
        f"{BASE_URL}/approvals/"
        f"{new_post_id}/admin-approve?token={raw_token}"
    )

    reject_url = (
        f"{BASE_URL}/approvals/"
        f"{new_post_id}/admin-reject?token={raw_token}"
    )

    scheduled_str = format_schedule_for_email(
        start_local,
        "Asia/Kolkata",
        include_utc=False,
    )

    if owner.get("admin_id"):
        admin = get_user_by_id(owner["admin_id"])
        if admin:
            admin_scheduled_str = build_schedule_label(
                start_local,
            )
            logger.info(
                "Sending repost admin review mail | post_id=%s | timezone=%s | admin_timezone=%s | label=%s",
                new_post_id,
                schedule_timezone or owner.get("timezone") or "UTC",
                admin.get("timezone") or "UTC",
                admin_scheduled_str,
            )
            send_admin_approval_email(
                to_email=admin["email"],
                post_content=req.content_text,
                platforms=req.platforms,
                scheduled_at=admin_scheduled_str,
                approve_url=approve_url,
                reject_url=reject_url,
                hr_status="pending",
                user_email=owner["email"],
                post_url=f"{FRONTEND_URL}/posts/{new_post_id}/view",
                decision_ready=True,
                title=post_title,
            )

    create_notification(
        user_id=user_id,
        type="admin_approval_requested",
        title="Repost awaiting admin approval",
        message=(
            f"Your repost scheduled for {scheduled_str} "
            "has been sent to your admin for approval."
        ),
        link=f"/posts/{new_post_id}",
        post_id=new_post_id,
    )

    return {
        "message": (
            "Repost created ✅ Check your email "
            "(or the Pending Approval section) to approve it."
        ),
        "new_post_id": new_post_id,
        "reposted_from": post_id,
        "scheduled_at": utc_datetime_to_isoformat(start_local),
    }
