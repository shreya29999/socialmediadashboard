from celery.signals import worker_process_init
from app.workers.celery_app import celery_app
import os
import asyncio
from datetime import datetime, timezone
import time
import redis
from app.services.post_service import PostService
from app.ai.event_fetcher import run_recommendation_pipeline_sync
from app.repositories.worker_repository import (
    get_posts_due_for_confirmation,
    get_expired_awaiting_posts,
    get_post_by_id,
    get_targets_for_post,
    update_post_status,
    update_target_status,
    create_post_targets,
    mark_confirmation_sent,
    get_post_by_token,
    approve_post,
    reject_post,
    increment_occurrence_count,
    get_template_by_id,
    create_scheduled_post,
    create_approval_stage,
    update_hr_approval,
    save_admin_token,
    get_approval_stage,
    get_posts_ready_to_publish,
    claim_post_for_publish,
    fail_post_if_posting,
)
from app.repositories.social_account_repository import get_social_account
from app.repositories.notification_repository import create_notification
from app.repositories.post_repository import (
    create_ai_generated_post,
    has_ai_generated_post_for_trigger_today,
    mark_template_completed,
)
from app.repositories.social_account_repository import get_social_account_by_id
from app.repositories.user_repository import get_user_by_id, get_users_with_complete_profiles
from app.services.email import (
    send_success_email,
    send_admin_post_published_email,
    send_failure_email,
    send_expired_email,
    send_admin_approval_email,
    send_hr_decision_notify_email,
)
from app.services.superadmin_approval import email_superadmin_post_approval
from app.services.activity_log import record_activity
from app.core.utils import (
    generate_confirmation_token,
    hash_token,
    build_schedule_label,
    format_schedule_for_email,
    schedule_datetime_from_utc,
    schedule_datetime_to_utc_naive,
    calculate_single_next_date,
    check_and_refresh_token,
)
from app.infrastructure.redis import get_redis_client
from app.core.logging import logger
from app.core.config import FRONTEND_URL

BASE_URL = os.getenv("BASE_URL")
POSTING_STARTED_KEY = "social-dashboard:posting-started"
POSTING_STUCK_TIMEOUT_SECONDS = 15 * 60
posting_tracker = get_redis_client()


def _record_posting_start(post_id: int) -> None:
    try:
        posting_tracker.zadd(
            POSTING_STARTED_KEY,
            {str(post_id): time.time()},
        )
    except redis.RedisError:
        logger.exception("Could not track publishing start for post %s", post_id)


def _clear_posting_start(post_id: int) -> None:
    try:
        posting_tracker.zrem(POSTING_STARTED_KEY, str(post_id))
    except redis.RedisError:
        logger.exception("Could not clear publishing tracker for post %s", post_id)


def _cleanup_stuck_postings() -> None:
    cutoff = time.time() - POSTING_STUCK_TIMEOUT_SECONDS
    try:
        stuck_post_ids = posting_tracker.zrangebyscore(
            POSTING_STARTED_KEY,
            "-inf",
            cutoff,
        )
    except redis.RedisError:
        logger.exception("Could not check for stuck publishing tasks")
        return

    for raw_post_id in stuck_post_ids:
        try:
            post_id = int(raw_post_id)
        except (TypeError, ValueError):
            logger.error("Invalid post ID in publishing tracker: %r", raw_post_id)
            try:
                posting_tracker.zrem(POSTING_STARTED_KEY, raw_post_id)
            except redis.RedisError:
                logger.exception("Could not clear invalid publishing tracker entry")
            continue

        try:
            if fail_post_if_posting(post_id):
                logger.warning(
                    "Post %s was marked failed after remaining in posting "
                    "status for more than 15 minutes",
                    post_id,
                )
                post = get_post_by_id(post_id)
                if post:
                    owner = get_user_by_id(post["user_id"])
                    if owner:
                        reason = (
                            "Publishing remained in progress for more than "
                            "15 minutes. Please retry from the dashboard."
                        )
                        send_failure_email(
                            to_email=owner["email"],
                            post_content=post["content_text"],
                            failed_platforms=post["platforms"] or [],
                            error=reason,
                        )
                        create_notification(
                            user_id=post["user_id"],
                            type="post_failed",
                            title="Post publishing timed out",
                            message=reason,
                            link=f"/posts/{post_id}",
                            post_id=post_id,
                        )
            _clear_posting_start(post_id)
        except Exception:
            logger.exception("Failed to clean up stuck post %s", post_id)


@worker_process_init.connect
def init_worker(**kwargs):
    logger.info("Celery worker initialized")


@celery_app.task(
    bind=True,
    name="tasks.generate_post_task",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def generate_post_task(
    self,
    user_id: int,
    title: str,
    platforms: list[str],
    generate_image: bool = True,
    scheduled_at: str | None = None,
    existing_post_id: int | None = None,
    creative_direction: str | None = None,
    regeneration_feedback: str | None = None,
    brand_id: int | None = None,
):
    logger.info(
        "Starting async post generation | user_id=%s | title=%s | "
        "platforms=%s | creative_direction_provided=%s | "
        "regeneration_feedback_provided=%s",
        user_id,
        title,
        platforms,
        bool(creative_direction),
        bool(regeneration_feedback and regeneration_feedback.strip()),
    )

    try:
        parsed_scheduled_at = None

        if scheduled_at:
            parsed_scheduled_at = datetime.fromisoformat(scheduled_at)

        result = asyncio.run(
            PostService.generate_and_store(
                user_id=user_id,
                title=title,
                creative_direction=creative_direction,
                regeneration_feedback=regeneration_feedback,
                platforms=platforms,
                generate_image=generate_image,
                scheduled_at=parsed_scheduled_at,
                existing_post_id=existing_post_id,
                brand_id=brand_id,
            )
        )

        if result.get("post_id"):
            record_activity("post.ai_generated", "post", actor={"user_id": user_id},
                            subject_user_id=user_id, brand_id=brand_id,
                            post_id=result["post_id"], entity_id=result["post_id"],
                            details={"status": result.get("status", "draft"),
                                     "platforms": platforms or []})

        logger.info(
            "Async post generation completed | user_id=%s | post_id=%s",
            user_id,
            result.get("post_id"),
        )

        return result

    except Exception:
        logger.exception(
            "Async post generation failed | user_id=%s | title=%s",
            user_id,
            title,
        )
        raise


@celery_app.task(name="tasks.send_confirmation_task")
def send_confirmation_task():
    logger.info("Checking for scheduled posts requiring admin approval")
    posts = get_posts_due_for_confirmation()
    if not posts:
        return
    for post in posts:
        try:
            if post["confirmation_sent_at"]:
                continue
            owner = get_user_by_id(post["user_id"])
            # Superadmins retain direct approval. Admins can bypass review only
            # when the superadmin has explicitly granted that permission.
            if owner and (owner.get("role") == "superadmin" or (
                owner.get("role") == "admin" and owner.get("can_self_approve_posts", False)
            )):
                approve_post(post["id"])
                continue
            if owner and owner.get("role") == "admin":
                create_approval_stage(post["id"])
                update_post_status(post["id"], "awaiting_admin_approval")
                mark_confirmation_sent(post["id"])
                if not email_superadmin_post_approval(post["id"]):
                    logger.error("Could not email superadmin approval request for post %s", post["id"])
                logger.info("Admin post %s is awaiting superadmin approval", post["id"])
                continue
            raw_token = generate_confirmation_token()
            hashed = hash_token(raw_token)
            if not save_admin_token(post["id"], hashed):
                raise RuntimeError(f"Could not save admin approval token for post {post['id']}")
            create_approval_stage(post["id"])
            update_post_status(post["id"], "awaiting_admin_approval")
            scheduled_at = format_schedule_for_email(
                post["scheduled_at"],
                owner.get("timezone") or "UTC",
                include_utc=False,
            )
            admin = get_user_by_id(owner["admin_id"]) if owner.get("admin_id") else None
            if not admin:
                logger.error("No assigned admin found for post %s; leaving it scheduled", post["id"])
                update_post_status(post["id"], "scheduled")
                continue
            approve_url = f"{BASE_URL}/approvals/{post['id']}/admin-approve?token={raw_token}"
            reject_url = f"{BASE_URL}/approvals/{post['id']}/admin-reject?token={raw_token}"
            admin_scheduled_at = build_schedule_label(post["scheduled_at"])
            email_sent = send_admin_approval_email(
                to_email=admin["email"],
                post_content=post["content_text"],
                platforms=post["platforms"],
                scheduled_at=admin_scheduled_at,
                approve_url=approve_url,
                reject_url=reject_url,
                hr_status="pending",
                user_email=owner["email"],
                post_url=f"{FRONTEND_URL}/posts/{post['id']}/view",
                decision_ready=True,
                title=post.get("title"),
            )
            if not email_sent:
                update_post_status(post["id"], "scheduled")
                logger.error("Admin approval email delivery failed for post %s", post["id"])
                continue
            if not mark_confirmation_sent(post["id"]):
                raise RuntimeError(f"Could not mark approval request sent for post {post['id']}")
            create_notification(
                user_id=admin["id"],
                type="admin_approval_requested",
                title="Post awaiting your approval",
                message=f"A post from {owner['email']} is scheduled for {scheduled_at} and needs your approval.",
                link="/admin/pending",
                post_id=post["id"],
            )
            logger.info("Admin approval requested for post %s", post["id"])
        except Exception:
            logger.exception("Failed to request admin approval for post %s", post["id"])


def escalate_to_admin(post_id: int, hr_status: str, hr_reason: str = None):
    try:
        post = get_post_by_id(post_id)
        if not post:
            raise RuntimeError(f"Post {post_id} not found after User decision")
        user = get_user_by_id(post["user_id"])
        if not user:
            raise RuntimeError(f"User for post {post_id} not found after User decision")

        if not user.get("admin_id"):
            if hr_status == "approved":
                if not approve_post(post_id):
                    raise RuntimeError(f"Could not approve post {post_id}")
                logger.info(
                    "Post %s approved without an assigned admin; waiting for scheduled publishing",
                    post_id,
                )
            else:
                if not reject_post(post_id, hr_reason):
                    raise RuntimeError(f"Could not reject post {post_id}")
                logger.info("Post %s rejected (no admin on account) — cancelled", post_id)
            return

        admin = get_user_by_id(user["admin_id"])
        if not admin:
            raise RuntimeError(
                f"Admin {user['admin_id']} not found after User decision for post {post_id}"
            )

        raw_token = generate_confirmation_token()
        hashed = hash_token(raw_token)
        if not save_admin_token(post_id, hashed):
            raise RuntimeError(f"Could not save admin approval token for post {post_id}")

        update_post_status(post_id, "awaiting_admin_approval")
        scheduled_at = build_schedule_label(
            post["scheduled_at"],
        )
        logger.info(
            "Sending admin approval mail | post_id=%s | timezone=%s | admin_timezone=%s | label=%s",
            post_id,
            post.get("timezone") or user.get("timezone") or "UTC",
            admin.get("timezone") or "UTC",
            scheduled_at,
        )
        approve_url = f"{BASE_URL}/approvals/{post_id}/admin-approve?token={raw_token}"
        reject_url = f"{BASE_URL}/approvals/{post_id}/admin-reject?token={raw_token}"

        email_sent = send_admin_approval_email(
            to_email=admin["email"],
            post_content=post["content_text"],
            platforms=post["platforms"],
            scheduled_at=scheduled_at,
            approve_url=approve_url,
            reject_url=reject_url,
            hr_status=hr_status,
            hr_reason=hr_reason,
            user_email=user["email"],
            brand_name="",
            post_url=f"{FRONTEND_URL}/posts/{post_id}/view",
            title=post.get("title") or post.get("generation_title"),
        )
        if not email_sent:
            raise RuntimeError(f"Admin approval email delivery failed for post {post_id}")

        create_notification(
            user_id=admin["id"],
            type="admin_approval_requested",
            title="Post awaiting your approval",
            message=f"A post from {user['email']} needs your final review (User: {hr_status}).",
            link="/admin/pending",
            post_id=post_id,
        )
        send_hr_decision_notify_email(
            to_email=user["email"],
            post_content=post["content_text"],
            hr_status=hr_status,
            reason=hr_reason,
            title=post.get("title") or post.get("generation_title"),
            post_url=f"{FRONTEND_URL}/posts/{post_id}/view",
        )
        create_notification(
            user_id=user["id"],
            type="hr_decision",
            title="User reviewed your post" if hr_status == "approved" else "User rejected your post",
            message=(
                "User approved your post — it's now with your Admin for final review."
                if hr_status == "approved"
                else f"User rejected your post{f': {hr_reason}' if hr_reason else ''}. It has been escalated to your Admin."
            ),
            link=f"/posts/{post_id}",
            post_id=post_id,
        )
        logger.info("Post %s escalated to admin %s (User: %s)", post_id, admin["id"], hr_status)
    except Exception:
        logger.exception(
            "Failed to process post %s after User %s decision",
            post_id,
            hr_status,
        )
        raise


@celery_app.task(name="tasks.expiry_checker_task")
def expiry_checker_task():
    logger.info("Checking for expired posts")
    _cleanup_stuck_postings()
    posts = get_expired_awaiting_posts()
    if not posts:
        logger.info("No expired posts found")
        return
    for post in posts:
        try:
            post_id = post.id if hasattr(post, "id") else post["id"]
            update_post_status(post_id, "expired")
            full_post = get_post_by_id(post_id)
            user = get_user_by_id(full_post["user_id"])
            scheduled_at_value = (
                post.scheduled_at if hasattr(post, "scheduled_at") else post["scheduled_at"]
            )
            scheduled_at = format_schedule_for_email(
                scheduled_at_value,
                full_post.get("timezone") or user.get("timezone") or "UTC",
            )
            send_expired_email(
                to_email=user["email"],
                post_content=full_post["content_text"],
                scheduled_at=scheduled_at,
            )
            create_notification(
                user_id=full_post["user_id"],
                type="post_expired",
                title="Post expired without approval",
                message=f"Your post scheduled for {scheduled_at} was not approved in time and has been cancelled.",
                link=f"/posts/{post_id}",
                post_id=post_id,
            )
            logger.warning("Post %s marked as expired", post_id)
        except Exception:
            logger.exception("Failed to process expired post %s", post)


@celery_app.task(name="tasks.publish_due_posts_task")
def publish_due_posts_task():
    logger.info("Checking for posts due for publishing")
    posts = get_posts_ready_to_publish()
    if not posts:
        return
    for post in posts:
        try:
            post_id = post["id"]
            if not claim_post_for_publish(post_id):
                logger.info("Post %s was already claimed for publishing", post_id)
                continue
            _record_posting_start(post_id)
            publish_post_task.delay(post_id)
            logger.info("Post %s queued for publishing (scheduled_at reached)", post["id"])
        except Exception:
            logger.exception("Failed to queue due post %s", post["id"])


@celery_app.task(
    name="tasks.publish_post_task",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
)
def publish_post_task(self, post_id: int):
    logger.info("Publishing post %s...", post_id)

    _record_posting_start(post_id)
    try:
        post = get_post_by_id(post_id)

        if not post:
            logger.warning("Post %s not found", post_id)
            return

        if post["status"] == "posted":
            logger.info("Post %s already published", post_id)
            return

        update_post_status(post_id, "posting")

        # ---------------------------------------------------------
        # Normalize platforms
        # ---------------------------------------------------------

        platforms = post.get("platforms") or []

        if len(platforms) == 1 and isinstance(platforms[0], list):
            platforms = platforms[0]

        platforms = [p for p in platforms if isinstance(p, str)]

        if not platforms:
            raise Exception("No valid platforms found for post")

        logger.info("Normalized platforms for post %s: %s", post_id, platforms)

        # ---------------------------------------------------------
        # Create targets
        # ---------------------------------------------------------

        existing_targets = get_targets_for_post(post_id)

        if not existing_targets:
            target_payloads = []

            for platform in platforms:
                account = get_social_account(
                    user_id=post["user_id"],
                    platform=platform,
                )

                if not account:
                    logger.warning(
                        "Skipping platform %s — no social account connected for user %s",
                        platform,
                        post["user_id"],
                    )
                    continue

                target_payloads.append(
                    {
                        "platform": platform,
                        "social_account_id": account["id"],
                    }
                )

            if not target_payloads:
                raise Exception(
                    f"No social accounts connected for platforms: {platforms}"
                )

            create_post_targets(post_id, target_payloads)
            existing_targets = get_targets_for_post(post_id)

        success_platforms = []
        failed_platforms = []
        published_urls = {}

        logger.info("Platforms to publish: %s", platforms)

        # ---------------------------------------------------------
        # Publish to each platform
        # ---------------------------------------------------------

        for platform in platforms:
            logger.info("Attempting publish for %s", platform)

            target = None  # <-- IMPORTANT: initialise before try

            try:
                target = next(
                    (
                        t
                        for t in existing_targets
                        if t["platform"] == platform
                    ),
                    None,
                )

                if not target:
                    raise Exception(f"No target found for {platform}")

                account_id = target.get("social_account_id")

                if not account_id:
                    raise Exception(f"No social account assigned to {platform}")

                logger.info("Using social account %s for %s", account_id, platform)

                access_token = check_and_refresh_token(
                    post["user_id"],
                    platform,
                    account_id,
                )

                if not access_token:
                    raise Exception(f"No valid token for {platform}")

                if platform == "facebook":
                    result = _publish_to_facebook(post, access_token, account_id)
                elif platform == "instagram":
                    result = _publish_to_instagram(post, access_token, account_id)
                elif platform == "linkedin":
                    result = _publish_to_linkedin(post, access_token, account_id)
                else:
                    raise Exception(f"Unknown platform: {platform}")

                if result["success"]:
                    if result.get("published_url"):
                        published_urls[platform] = result["published_url"]
                    update_target_status(
                        target["id"],
                        "posted",
                        published_url=result.get("published_url"),
                    )
                    success_platforms.append(platform)
                    logger.info("Posted to %s using account %s", platform, account_id)
                else:
                    raise Exception(
                        result.get("error", "Unknown publishing error")
                    )

            except Exception as platform_error:
                if target is not None:
                    update_target_status(
                        target["id"],
                        "failed",
                        str(platform_error),
                    )

                failed_platforms.append(platform)
                logger.error(
                    "Failed to post to %s: %s",
                    platform,
                    platform_error,
                )

        # ---------------------------------------------------------
        # Final post status
        # ---------------------------------------------------------

        user = get_user_by_id(post["user_id"])
        utc_timezone_names = {"UTC", "ETC/UTC", "GMT", "ETC/GMT", "UCT", "Z"}
        published_timezone = next(
            (
                candidate
                for candidate in (user.get("timezone"), post.get("timezone"))
                if candidate and candidate.strip().upper() not in utc_timezone_names
            ),
            "Asia/Kolkata",
        )
        published_at = format_schedule_for_email(
            datetime.now(timezone.utc),
            published_timezone,
            include_utc=False,
        )

        if success_platforms and not failed_platforms:
            update_post_status(post_id, "posted")
            record_activity("post.published", "post", subject_user_id=post["user_id"],
                            brand_id=post.get("brand_id"), brand_name=post.get("brand_name"),
                            post_id=post_id, entity_id=post_id,
                            details={"platforms": success_platforms, "status": "posted"})
            send_success_email(
                to_email=user["email"],
                post_content=post["content_text"],
                platforms=success_platforms,
                published_at=published_at,
                published_urls=published_urls,
            )
            admin = get_user_by_id(user.get("admin_id")) if user.get("admin_id") else None
            if admin and admin.get("email"):
                send_admin_post_published_email(
                    to_email=admin["email"],
                    user_email=user.get("email", ""),
                    post_content=post["content_text"],
                    platforms=success_platforms,
                    published_at=published_at,
                    published_urls=published_urls,
                )
            create_notification(
                user_id=post["user_id"],
                type="post_published",
                title="Your post is live!",
                message=f"Published on {', '.join(success_platforms)} at {published_at}.",
                link=f"/posts/{post_id}",
                post_id=post_id,
            )
            logger.info(
                "Post %s published successfully on: %s",
                post_id,
                success_platforms,
            )

        elif success_platforms and failed_platforms:
            update_post_status(post_id, "posted")
            record_activity("post.partially_published", "post", subject_user_id=post["user_id"],
                            brand_id=post.get("brand_id"), brand_name=post.get("brand_name"),
                            post_id=post_id, entity_id=post_id,
                            details={"published_platforms": success_platforms,
                                     "failed_platforms": failed_platforms, "status": "posted"})
            send_success_email(
                to_email=user["email"],
                post_content=post["content_text"],
                platforms=success_platforms,
                published_at=published_at,
                published_urls=published_urls,
            )
            admin = get_user_by_id(user.get("admin_id")) if user.get("admin_id") else None
            if admin and admin.get("email"):
                send_admin_post_published_email(
                    to_email=admin["email"],
                    user_email=user.get("email", ""),
                    post_content=post["content_text"],
                    platforms=success_platforms,
                    published_at=published_at,
                    published_urls=published_urls,
                )
            create_notification(
                user_id=post["user_id"],
                type="post_published",
                title="Your post is live (partially)",
                message=(
                    f"Published on {', '.join(success_platforms)}, "
                    f"but failed on {', '.join(failed_platforms)}."
                ),
                link=f"/posts/{post_id}",
                post_id=post_id,
            )
            logger.warning(
                "Post %s partially published. Success: %s, Failed: %s",
                post_id,
                success_platforms,
                failed_platforms,
            )

        else:
            update_post_status(post_id, "failed")
            record_activity("post.publish_failed", "post", subject_user_id=post["user_id"],
                            brand_id=post.get("brand_id"), brand_name=post.get("brand_name"),
                            post_id=post_id, entity_id=post_id,
                            details={"failed_platforms": failed_platforms, "status": "failed"})
            send_failure_email(
                to_email=user["email"],
                post_content=post["content_text"],
                failed_platforms=failed_platforms,
                error="All platforms failed to publish",
            )
            create_notification(
                user_id=post["user_id"],
                type="post_failed",
                title="Post publishing failed",
                message=(
                    f"Failed to publish on {', '.join(failed_platforms)}. "
                    f"Please check your connected accounts."
                ),
                link=f"/posts/{post_id}",
                post_id=post_id,
            )
            logger.error(
                "Post %s failed on all platforms: %s",
                post_id,
                failed_platforms,
            )

        _generate_next_occurrence(post)

    except Exception as e:
        logger.exception("publish_post_task failed for post %s", post_id)
        update_post_status(post_id, "failed")
        raise self.retry(exc=e)
    finally:
        _clear_posting_start(post_id)


# ---------------------------------------------------------------------------
# Facebook
# ---------------------------------------------------------------------------

def _publish_to_facebook(
    post: dict,
    access_token: str,
    account_id: int,
) -> dict:
    import httpx

    account = get_social_account_by_id(
        account_id=account_id,
        user_id=post["user_id"],
    )

    if not account:
        return {"success": False, "error": "Facebook account not connected"}

    page_id = account["page_id"]
    media_url = post.get("media_url")
    is_video = _is_video_url(media_url)

    for attempt in range(3):
        try:
            if media_url and is_video:
                logger.info("Facebook: posting video")
                response = httpx.post(
                    f"https://graph.facebook.com/v18.0/{page_id}/videos",
                    data={
                        "file_url": media_url,
                        "description": post["content_text"],
                        "access_token": access_token,
                    },
                    timeout=60.0,
                )
            elif media_url:
                logger.info("Facebook: posting image")
                response = httpx.post(
                    f"https://graph.facebook.com/v18.0/{page_id}/photos",
                    data={
                        "url": media_url,
                        "caption": post["content_text"],
                        "access_token": access_token,
                    },
                    timeout=30.0,
                )
            else:
                logger.info("Facebook: posting text only")
                response = httpx.post(
                    f"https://graph.facebook.com/v18.0/{page_id}/feed",
                    data={
                        "message": post["content_text"],
                        "access_token": access_token,
                    },
                    timeout=30.0,
                )

            data = response.json()
            if "id" in data:
                # Photo publishing returns the photo id in `id` and the
                # published feed post id in `post_id`. Prefer the latter so
                # the saved link opens the actual post in Facebook.
                published_id = data.get("post_id") or data["id"]
                published_url = f"https://www.facebook.com/{published_id}"
                logger.info(
                    "Facebook post published | post_id=%s | published_url=%s",
                    published_id,
                    published_url,
                )
                return {
                    "success": True,
                    "post_id": published_id,
                    "published_url": published_url,
                }

            logger.error("Facebook publish failed: %s", data)
            return {
                "success": False,
                "error": data.get("error", {}).get("message", "Unknown Facebook error"),
            }

        except httpx.TimeoutException:
            logger.warning("Facebook timeout attempt %s/3", attempt + 1)
            if attempt < 2:
                time.sleep(2 ** attempt)
            else:
                return {"success": False, "error": "Facebook API timed out after 3 attempts"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    return {"success": False, "error": "Facebook: max retries exceeded"}


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------

def _publish_to_instagram(
    post: dict,
    access_token: str,
    account_id: int,
) -> dict:
    import httpx

    account = get_social_account_by_id(
        account_id=account_id,
        user_id=post["user_id"],
    )

    if not account:
        return {"success": False, "error": "Instagram account not connected"}

    ig_user_id = account["page_id"]
    media_url = post.get("media_url")
    is_video = _is_video_url(media_url)

    if not media_url:
        return {"success": False, "error": "Instagram requires an image or video URL"}

    for attempt in range(3):
        try:
            if is_video:
                logger.info("Instagram attempt %s/3 - creating video container...", attempt + 1)
                container_data = {
                    "caption": post["content_text"],
                    "video_url": media_url,
                    "media_type": "REELS",
                    "share_to_feed": "true",
                    "access_token": access_token,
                }
            else:
                logger.info("Instagram attempt %s/3 - creating image container...", attempt + 1)
                container_data = {
                    "caption": post["content_text"],
                    "image_url": media_url,
                    "media_type": "IMAGE",
                    "access_token": access_token,
                }

            container_response = httpx.post(
                f"https://graph.facebook.com/v18.0/{ig_user_id}/media",
                data=container_data,
                timeout=60.0,
            )
            container = container_response.json()
            logger.debug(
                "Instagram container response: %s %s",
                container_response.status_code,
                container,
            )

            if "id" not in container:
                return {
                    "success": False,
                    "error": container.get("error", {}).get("message", "Container creation failed"),
                }

            creation_id = container["id"]

            if is_video:
                logger.info("Instagram: waiting for video processing...")
                for poll_attempt in range(15):
                    time.sleep(5)
                    status_resp = httpx.get(
                        f"https://graph.facebook.com/v18.0/{creation_id}",
                        params={
                            "fields": "status_code",
                            "access_token": access_token,
                        },
                        timeout=15.0,
                    )
                    status_data = status_resp.json()
                    status_code = status_data.get("status_code")
                    logger.debug(
                        "Instagram video status: %s (poll %s/15)",
                        status_code,
                        poll_attempt + 1,
                    )
                    if status_code == "FINISHED":
                        break
                    elif status_code == "ERROR":
                        return {"success": False, "error": "Instagram video processing failed"}
                    elif status_code == "EXPIRED":
                        return {"success": False, "error": "Instagram video container expired"}
                else:
                    return {"success": False, "error": "Instagram video processing timed out"}

            publish_response = httpx.post(
                f"https://graph.facebook.com/v18.0/{ig_user_id}/media_publish",
                data={
                    "creation_id": creation_id,
                    "access_token": access_token,
                },
                timeout=30.0,
            )
            publish_data = publish_response.json()
            logger.debug(
                "Instagram publish response: %s %s",
                publish_response.status_code,
                publish_data,
            )
            if "id" in publish_data:
                return {"success": True, "post_id": publish_data["id"]}
            return {
                "success": False,
                "error": publish_data.get("error", {}).get("message", "Instagram publish failed"),
            }
        except httpx.TimeoutException:
            logger.warning("Instagram timeout attempt %s/3", attempt + 1)
            if attempt < 2:
                time.sleep(2 ** attempt)
            else:
                return {"success": False, "error": "Instagram API timed out after 3 attempts"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    return {"success": False, "error": "Instagram: max retries exceeded"}


# ---------------------------------------------------------------------------
# LinkedIn
# ---------------------------------------------------------------------------

def _upload_linkedin_image(image_url: str, access_token: str, owner: str) -> dict:
    import httpx

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Linkedin-Version": "202609",
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }

    try:
        init = httpx.post(
            "https://api.linkedin.com/rest/images?action=initializeUpload",
            json={"initializeUploadRequest": {"owner": owner}},
            headers=headers,
            timeout=30.0,
        )
        try:
            init_data = init.json()
        except ValueError:
            init_data = {"message": init.text}

        if init.status_code not in (200, 201):
            logger.error(
                "LinkedIn image init failed | status=%s | response=%s",
                init.status_code,
                init_data,
            )
            return {
                "success": False,
                "error": init_data.get("message", "LinkedIn image initialization failed"),
            }

        value = init_data.get("value", {})
        upload_url = value.get("uploadUrl")
        image_urn = value.get("image")

        if not upload_url or not image_urn:
            logger.error("LinkedIn image init incomplete: %s", init_data)
            return {"success": False, "error": "LinkedIn did not return image upload details"}

        img = httpx.get(image_url, timeout=60.0)
        if img.status_code != 200:
            return {
                "success": False,
                "error": f"Failed to download image (HTTP {img.status_code})",
            }

        put = httpx.put(
            upload_url,
            content=img.content,
            headers={"Content-Type": img.headers.get("content-type", "image/jpeg")},
            timeout=120.0,
        )
        if put.status_code not in (200, 201, 202):
            logger.error(
                "LinkedIn image upload failed | status=%s | response=%s",
                put.status_code,
                put.text,
            )
            return {"success": False, "error": "LinkedIn image upload failed"}

        logger.info("LinkedIn image uploaded | image=%s", image_urn)
        return {"success": True, "asset": image_urn}

    except httpx.TimeoutException:
        return {"success": False, "error": "LinkedIn image upload timed out"}
    except Exception as exc:
        logger.exception("LinkedIn image upload failed")
        return {"success": False, "error": str(exc)}


def _upload_linkedin_video(video_url: str, access_token: str, owner: str) -> dict:
    import httpx

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
    }
    register_payload = {
        "registerUploadRequest": {
            "owner": owner,
            "recipes": ["urn:li:digitalmediaRecipe:feedshare-video"],
            "serviceRelationships": [
                {
                    "identifier": "urn:li:userGeneratedContent",
                    "relationshipType": "OWNER",
                }
            ],
            "supportedUploadMechanism": ["SYNCHRONOUS_UPLOAD"],
        }
    }
    reg_response = httpx.post(
        "https://api.linkedin.com/v2/assets?action=registerUpload",
        json=register_payload,
        headers=headers,
        timeout=30.0,
    )
    reg_data = reg_response.json()
    asset = reg_data.get("value", {}).get("asset")
    upload_url = reg_data.get("value", {}).get("uploadMechanism", {}).get(
        "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest", {}
    ).get("uploadUrl")
    if not asset or not upload_url:
        logger.error("LinkedIn video registration failed: %s", reg_data)
        return {"success": False, "error": "LinkedIn video asset registration failed"}

    video_response = httpx.get(video_url, timeout=60.0)
    if video_response.status_code != 200:
        return {"success": False, "error": "Failed to fetch video for LinkedIn upload"}

    put_response = httpx.put(
        upload_url,
        content=video_response.content,
        headers={"Content-Type": "video/mp4"},
        timeout=120.0,
    )
    if put_response.status_code not in (200, 201, 202):
        logger.error("LinkedIn video upload failed: %s", put_response.status_code)
        return {"success": False, "error": "LinkedIn video upload failed"}

    return {"success": True, "asset": asset}


def _publish_to_linkedin(post: dict, access_token: str, account_id: int) -> dict:
    import httpx

    account = get_social_account_by_id(
        account_id=account_id,
        user_id=post["user_id"],
    )

    if not account:
        return {"success": False, "error": "LinkedIn account not connected"}

    user_urn = account["page_id"]
    media_url = post.get("media_url")
    is_video = _is_video_url(media_url)

    linkedin_version = "202609"

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Linkedin-Version": linkedin_version,
        "X-Restli-Protocol-Version": "2.0.0",
    }

    # VIDEO ---------------------------------------------------
    if media_url and is_video:
        logger.info("LinkedIn: uploading video...")
        upload_result = _upload_linkedin_video(media_url, access_token, user_urn)
        if not upload_result["success"]:
            return upload_result

        logger.warning(
            "LinkedIn video publishing still uses the legacy video upload flow."
        )

        specific_content = {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": post["content_text"]},
                "shareMediaCategory": "VIDEO",
                "media": [
                    {
                        "status": "READY",
                        "media": upload_result["asset"],
                        "title": {"text": "Video"},
                        "description": {"text": post["content_text"]},
                    }
                ],
            }
        }

        legacy_payload = {
            "author": user_urn,
            "lifecycleState": "PUBLISHED",
            "specificContent": specific_content,
            "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
        }

        try:
            response = httpx.post(
                "https://api.linkedin.com/v2/ugcPosts",
                json=legacy_payload,
                headers=headers,
                timeout=30.0,
            )
            if response.status_code == 201:
                post_id = response.headers.get("x-restli-id")
                return {
                    "success": True,
                    "post_id": post_id,
                    "published_url": (
                        f"https://www.linkedin.com/feed/update/{post_id}"
                        if post_id else None
                    ),
                }

            logger.error(
                "LinkedIn video post failed | status=%s | response=%s",
                response.status_code,
                response.text,
            )
            try:
                error_data = response.json()
            except Exception:
                error_data = {}
            return {
                "success": False,
                "error": error_data.get("message", "LinkedIn video post failed"),
            }
        except httpx.TimeoutException:
            return {"success": False, "error": "LinkedIn video API timed out"}
        except Exception as exc:
            logger.exception("LinkedIn video publishing failed")
            return {"success": False, "error": str(exc)}

    # IMAGE ---------------------------------------------------
    if media_url:
        logger.info("LinkedIn: uploading image using Images API...")
        upload_result = _upload_linkedin_image(media_url, access_token, user_urn)
        if not upload_result["success"]:
            return upload_result

        image_urn = upload_result["asset"]
        logger.info("LinkedIn image uploaded | image_urn=%s", image_urn)

        payload = {
            "author": user_urn,
            "commentary": post["content_text"],
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "content": {
                "media": {
                    "altText": post["content_text"][:4000],
                    "id": image_urn,
                }
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }

    # TEXT ONLY -----------------------------------------------
    else:
        logger.info("LinkedIn: posting text using Posts API...")
        payload = {
            "author": user_urn,
            "commentary": post["content_text"],
            "visibility": "PUBLIC",
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }

    try:
        response = httpx.post(
            "https://api.linkedin.com/rest/posts",
            json=payload,
            headers=headers,
            timeout=30.0,
        )

        logger.info("LinkedIn Posts API response | status=%s", response.status_code)

        if response.status_code == 201:
            post_id = response.headers.get("x-restli-id")
            logger.info("LinkedIn post published successfully | post_id=%s", post_id)
            return {
                "success": True,
                "post_id": post_id,
                "published_url": (
                    f"https://www.linkedin.com/feed/update/{post_id}"
                    if post_id else None
                ),
            }

        logger.error(
            "LinkedIn Posts API failed | status=%s | response=%s",
            response.status_code,
            response.text,
        )

        try:
            error_data = response.json()
        except Exception:
            error_data = {}

        return {
            "success": False,
            "error": error_data.get("message", "LinkedIn post creation failed"),
        }
    except httpx.TimeoutException:
        logger.error("LinkedIn Posts API timed out")
        return {"success": False, "error": "LinkedIn Posts API timed out"}
    except Exception as exc:
        logger.exception("LinkedIn post publishing failed")
        return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Next occurrence
# ---------------------------------------------------------------------------

def _generate_next_occurrence(post: dict):
    try:
        template = get_template_by_id(post["template_id"])
        if not template:
            return
        if template["recurrence_type"] == "ONE_TIME":
            logger.info("One time post, no next occurrence")
            return
        if template["status"] != "active":
            logger.info("Template %s is %s, skipping", template["id"], template["status"])
            return
        timezone_name = template.get("timezone") or "UTC"
        last_date_local = schedule_datetime_from_utc(
            post["scheduled_at"],
            timezone_name,
        )
        end_date_local = (
            schedule_datetime_from_utc(template["end_date"], timezone_name)
            if template.get("end_date")
            else None
        )
        next_date_local = calculate_single_next_date(
            recurrence_type=template["recurrence_type"],
            last_date=last_date_local,
            interval_days=template["interval_days"],
            end_date=end_date_local,
            max_occurrences=template["max_occurrences"],
            occurrence_count=template["occurrence_count"],
        )
        if not next_date_local:
            logger.info("Template %s has completed all occurrences", template["id"])
            mark_template_completed(template["id"])
            return
        next_date = schedule_datetime_to_utc_naive(next_date_local)
        new_post = create_scheduled_post(template["id"], next_date)
        increment_occurrence_count(template["id"])
        send_confirmation_task.delay()
        logger.info("Next occurrence created: %s (post id: %s)", next_date, new_post["id"])
    except Exception:
        logger.exception("Failed to generate next occurrence")


# ---------------------------------------------------------------------------
# AI posts
# ---------------------------------------------------------------------------

@celery_app.task(name="tasks.generate_ai_posts_task")
def generate_ai_posts_task(user_id: int):
    logger.info("Running AI post generation for user %s...", user_id)
    try:
        posts = run_recommendation_pipeline_sync(user_id)
        if not posts:
            logger.warning("No posts generated for user %s", user_id)
            return
        user = get_user_by_id(user_id)
        if not user:
            logger.error("User %s not found", user_id)
            return
        created_count = 0
        for post_data in posts:
            try:
                if has_ai_generated_post_for_trigger_today(
                    user_id,
                    post_data.get("trigger_name"),
                ):
                    logger.info("Duplicate skipped: %s", post_data.get("trigger_name"))
                    continue
                post = create_ai_generated_post(
                    user_id=user_id,
                    content_text=post_data["content_text"],
                    media_url=post_data.get("media_url"),
                    platforms=post_data["platforms"],
                    scheduled_at=post_data["scheduled_at"],
                    trigger_type=post_data.get("trigger_type"),
                    trigger_name=post_data.get("trigger_name"),
                    generation_title=(
                        post_data.get("generation_title")
                        or post_data.get("trigger_name")
                    ),
                )
                if not post:
                    continue
                record_activity("post.ai_generated", "post", actor={"user_id": user_id},
                                subject_user_id=user_id, post_id=post["id"], entity_id=post["id"],
                                details={"status": post.get("status", "scheduled"),
                                         "trigger_type": post_data.get("trigger_type"),
                                         "platforms": post_data.get("platforms", [])})
                created_count += 1
                logger.info(
                    "AI post created (id: %s) | %s: %s | platforms: %s",
                    post["id"],
                    post_data["trigger_type"],
                    post_data["trigger_name"],
                    post_data["platforms"],
                )
            except Exception:
                logger.exception("Failed to save AI post for user %s", user_id)
                continue
        logger.info("AI generation done for user %s — %s posts queued", user_id, created_count)
    except Exception:
        logger.exception("generate_ai_posts_task failed for user %s", user_id)


@celery_app.task(name="tasks.generate_ai_posts_for_all_users")
def generate_ai_posts_for_all_users():
    users = get_users_with_complete_profiles()
    if not users:
        logger.warning("No users with completed profiles found")
        return
    logger.info("Triggering AI generation for %s users...", len(users))
    for user in users:
        generate_ai_posts_task.delay(user["user_id"])
        logger.info("Queued AI generation for user %s", user["user_id"])


def _is_video_url(url: str) -> bool:
    if not url:
        return False
    video_extensions = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v")
    url_lower = url.lower().split("?")[0]
    return any(url_lower.endswith(ext) for ext in video_extensions)
