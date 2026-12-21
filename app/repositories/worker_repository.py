from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import aliased

from app.core.config import APPROVAL_GRACE_MINUTES
from app.db.models import (
    PostApprovalStage,
    PostTarget,
    PostTemplate,
    ScheduledPost,
    User,
)
from app.db.session import SessionLocal
from app.infrastructure.response_cache import invalidate_user_dashboard_cache


def _invalidate_post_dashboard_cache(db, post_id: int) -> None:
    get_record = getattr(db, "get", None)
    if get_record is None:
        return
    post = get_record(ScheduledPost, post_id)
    template = get_record(PostTemplate, post.template_id) if post else None
    if template:
        invalidate_user_dashboard_cache(template.user_id)


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------

def _post_dict(post, template):
    return {
        "id": post.id,
        "template_id": post.template_id,
        "scheduled_at": post.scheduled_at,
        "confirmation_sent_at": post.confirmation_sent_at,
        "confirmation_token": post.confirmation_token,
        "superadmin_token": post.superadmin_token,
        "token_used": post.token_used,
        "superadmin_token_used": post.superadmin_token_used,
        "status": post.status,
        "regeneration_count": getattr(post, "regeneration_count", 0),
        "approved_at": post.approved_at,
        "rejection_reason": post.rejection_reason,
        "ai_generated": post.ai_generated,
        "trigger_type": post.trigger_type,
        "trigger_name": post.trigger_name,
        "reposted_from_id": post.reposted_from_id,
        "created_at": post.created_at,
        "user_id": template.user_id,
        "title": getattr(template, "generation_title", None),
        "content_text": template.content_text,
        "media_url": template.media_url,
        "platforms": template.platforms,
        "timezone": getattr(template, "timezone", None),
    }


def _target_dict(target):
    return {
        "id": target.id,
        "scheduled_post_id": target.scheduled_post_id,
        "social_account_id": target.social_account_id,
        "platform": target.platform,
        "status": target.status,
        "error_message": target.error_message,
        "posted_at": target.posted_at,
        "published_url": getattr(target, "published_url", None),
    }


# ---------------------------------------------------------------------------
# Post queries
# ---------------------------------------------------------------------------

def get_posts_due_for_confirmation():
    """
    Get scheduled posts that have not yet received
    a user approval request.
    """
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost, PostTemplate)
            .join(
                PostTemplate,
                ScheduledPost.template_id == PostTemplate.id,
            )
            .join(
                User,
                PostTemplate.user_id == User.id,
            )
            .where(
                ScheduledPost.status == "scheduled",
                PostTemplate.status == "active",
                ScheduledPost.confirmation_sent_at.is_(None),
            )
        )

        rows = db.execute(stmt).all()

        return [
            _post_dict(post, template)
            for post, template in rows
        ]


def get_expired_awaiting_posts():
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost, PostApprovalStage.created_at)
            .outerjoin(
                PostApprovalStage,
                PostApprovalStage.scheduled_post_id == ScheduledPost.id,
            )
            .where(
                ScheduledPost.status.in_(
                    ["awaiting_hr_approval", "awaiting_admin_approval"]
                )
            )
        )
        rows = db.execute(stmt).all()
        now = datetime.now(timezone.utc)
        return [
            post
            for post, stage_created_at in rows
            if is_approval_expired(
                status=post.status,
                scheduled_at=post.scheduled_at,
                confirmation_sent_at=post.confirmation_sent_at,
                stage_created_at=stage_created_at,
                admin_requested_at=post.admin_requested_at,
                now=now,
                grace_minutes=APPROVAL_GRACE_MINUTES,
            )
        ]


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_approval_expired(
    status: str,
    scheduled_at: datetime | None,
    confirmation_sent_at: datetime | None,
    stage_created_at: datetime | None,
    admin_requested_at: datetime | None,
    now: datetime,
    grace_minutes: int,
) -> bool:
    scheduled_at = _as_utc(scheduled_at)
    if status == "awaiting_hr_approval":
        start = next(
            (
                timestamp
                for timestamp in (
                    confirmation_sent_at,
                    stage_created_at,
                    scheduled_at,
                )
                if timestamp is not None
            ),
            None,
        )
    elif status == "awaiting_admin_approval":
        start = admin_requested_at or scheduled_at
    else:
        return False

    start = _as_utc(start)
    if start is None:
        return False

    window_start = max(scheduled_at, start) if scheduled_at else start
    now = _as_utc(now)
    if now is None:
        return False
    return now > window_start + timedelta(minutes=grace_minutes)


def get_post_by_id(post_id: int):
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost, PostTemplate)
            .join(
                PostTemplate,
                ScheduledPost.template_id == PostTemplate.id,
            )
            .where(ScheduledPost.id == post_id)
        )

        row = db.execute(stmt).first()

        if not row:
            return None

        post, template = row
        return _post_dict(post, template)


def get_posts_ready_to_publish():
    """
    Get posts whose scheduled time has arrived and which
    have been explicitly approved.
    """
    with SessionLocal() as db:
        now = datetime.now(timezone.utc)

        stmt = (
            select(ScheduledPost, PostTemplate)
            .join(
                PostTemplate,
                ScheduledPost.template_id == PostTemplate.id,
            )
            .where(
                PostTemplate.status == "active",
                ScheduledPost.scheduled_at <= now,
                ScheduledPost.status == "approved",
            )
        )

        rows = db.execute(stmt).all()

        return [
            _post_dict(post, template)
            for post, template in rows
        ]


def claim_post_for_publish(post_id: int) -> bool:
    with SessionLocal() as db:
        result = db.execute(
            update(ScheduledPost)
            .where(
                ScheduledPost.id == post_id,
                ScheduledPost.status == "approved",
            )
            .values(status="posting")
        )
        db.commit()
        _invalidate_post_dashboard_cache(db, post_id)
        return result.rowcount == 1


def fail_post_if_posting(post_id: int) -> bool:
    with SessionLocal() as db:
        result = db.execute(
            update(ScheduledPost)
            .where(
                ScheduledPost.id == post_id,
                ScheduledPost.status == "posting",
            )
            .values(status="failed")
        )
        db.commit()
        _invalidate_post_dashboard_cache(db, post_id)
        return result.rowcount == 1


def update_post_status(post_id: int, status: str):
    with SessionLocal() as db:
        stmt = (
            update(ScheduledPost)
            .where(ScheduledPost.id == post_id)
            .values(status=status)
        )

        db.execute(stmt)
        db.commit()
        _invalidate_post_dashboard_cache(db, post_id)


# ---------------------------------------------------------------------------
# Post targets
# ---------------------------------------------------------------------------

def get_targets_for_post(scheduled_post_id: int):
    with SessionLocal() as db:
        stmt = select(PostTarget).where(
            PostTarget.scheduled_post_id == scheduled_post_id
        )

        targets = db.execute(stmt).scalars().all()

        return [_target_dict(target) for target in targets]


def get_social_account_id_for_platform(
    post_id: int,
    platform: str,
):
    """
    Look up the social_account_id currently assigned to a given
    platform for a post. Returns None if no target exists.
    """
    with SessionLocal() as db:
        stmt = select(PostTarget).where(
            PostTarget.scheduled_post_id == post_id,
            PostTarget.platform == platform,
        )

        target = db.execute(stmt).scalars().first()

        if not target:
            return None

        return target.social_account_id


def create_post_targets(
    scheduled_post_id: int,
    targets: list[dict],
):
    """
    Create PostTarget rows.

    Each element in `targets` MUST be a dict with:
        - "platform": str
        - "social_account_id": int

    A defensive check is included so that passing the old
    `list[str]` (platforms only) fails with a clear message
    instead of `TypeError: string indices must be integers`.
    """
    if not isinstance(targets, list):
        raise ValueError(
            f"create_post_targets expected a list, got "
            f"{type(targets).__name__}: {targets!r}"
        )

    if not targets:
        raise ValueError("create_post_targets received an empty targets list")

    with SessionLocal() as db:
        for index, target_data in enumerate(targets):
            if not isinstance(target_data, dict):
                raise ValueError(
                    f"create_post_targets: targets[{index}] must be a dict "
                    f"with keys 'platform' and 'social_account_id', got "
                    f"{type(target_data).__name__}: {target_data!r}"
                )

            platform = target_data.get("platform")
            social_account_id = target_data.get("social_account_id")

            if not platform:
                raise ValueError(
                    f"create_post_targets: targets[{index}] is missing "
                    f"'platform'. Got: {target_data!r}"
                )

            if social_account_id is None:
                raise ValueError(
                    f"create_post_targets: targets[{index}] is missing "
                    f"'social_account_id'. Got: {target_data!r}"
                )

            target = PostTarget(
                scheduled_post_id=scheduled_post_id,
                social_account_id=social_account_id,
                platform=platform,
            )
            db.add(target)

        db.commit()


def update_target_status(
    target_id: int,
    status: str,
    error_message: str | None = None,
    published_url: str | None = None,
):
    with SessionLocal() as db:
        stmt = (
            update(PostTarget)
            .where(
                PostTarget.id == target_id,
            )
            .values(
                status=status,
                error_message=error_message,
                published_url=published_url,
                posted_at=(
                    datetime.now(timezone.utc)
                    if status == "posted"
                    else None
                ),
            )
        )

        db.execute(stmt)
        db.commit()


# ---------------------------------------------------------------------------
# Tokens / approval
# ---------------------------------------------------------------------------

def save_confirmation_token(post_id: int, token: str):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.confirmation_token = token
        post.token_used = False

        db.commit()
        return True


def mark_confirmation_sent(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.confirmation_sent_at = datetime.now(timezone.utc)
        db.commit()
        return True


def save_admin_token(post_id: int, token: str):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.superadmin_token = token
        post.superadmin_token_used = False
        post.admin_requested_at = datetime.now(timezone.utc)

        db.commit()
        return True


def mark_superadmin_token_used(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return False
        post.superadmin_token_used = True
        db.commit()
        return True


def get_post_by_token(token: str):
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost, PostTemplate)
            .join(
                PostTemplate,
                ScheduledPost.template_id == PostTemplate.id,
            )
            .where(
                ScheduledPost.confirmation_token == token,
                ScheduledPost.token_used.is_(False),
            )
        )

        row = db.execute(stmt).first()

        if not row:
            return None

        post, template = row
        return _post_dict(post, template)


def approve_post(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.status = "approved"
        post.approved_at = datetime.now(timezone.utc)
        post.token_used = True

        db.commit()
        _invalidate_post_dashboard_cache(db, post_id)
        return True


def reject_post(post_id: int, reason: str | None = None):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.status = "cancelled"
        post.rejection_reason = reason
        post.token_used = True

        db.commit()
        _invalidate_post_dashboard_cache(db, post_id)
        return True


def create_approval_stage(post_id: int):
    with SessionLocal() as db:
        existing = db.execute(
            select(PostApprovalStage).where(
                PostApprovalStage.scheduled_post_id == post_id
            )
        ).scalar_one_or_none()

        if existing:
            return existing.id

        stage = PostApprovalStage(
            scheduled_post_id=post_id,
            hr_status="pending",
            admin_status="pending",
        )

        db.add(stage)
        db.commit()
        db.refresh(stage)

        return stage.id


def get_approval_stage(post_id: int):
    with SessionLocal() as db:
        stage = db.execute(
            select(PostApprovalStage).where(
                PostApprovalStage.scheduled_post_id == post_id
            )
        ).scalar_one_or_none()

        if not stage:
            return None

        return {
            "id": stage.id,
            "scheduled_post_id": stage.scheduled_post_id,
            "hr_status": stage.hr_status,
            "hr_approved_at": stage.hr_approved_at,
            "hr_rejection_reason": stage.hr_rejection_reason,
            "admin_status": stage.admin_status,
            "admin_approved_at": stage.admin_approved_at,
            "admin_rejection_reason": stage.admin_rejection_reason,
            "created_at": stage.created_at,
        }


def update_hr_approval(
    post_id: int,
    status: str,
    reason: str | None = None,
):
    with SessionLocal() as db:
        stage = db.execute(
            select(PostApprovalStage).where(
                PostApprovalStage.scheduled_post_id == post_id
            )
        ).scalar_one_or_none()

        if not stage:
            return False

        stage.hr_status = status
        stage.hr_rejection_reason = reason

        if status == "approved":
            stage.hr_approved_at = datetime.now(timezone.utc)
        else:
            stage.hr_approved_at = None

        db.commit()
        return True


# ---------------------------------------------------------------------------
# Templates / recurrence
# ---------------------------------------------------------------------------

def increment_occurrence_count(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)

        if not template:
            return False

        template.occurrence_count += 1
        db.commit()

        return True


def get_template_by_id(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)

        if not template:
            return None

        return {
            "id": template.id,
            "user_id": template.user_id,
            "title": getattr(template, "generation_title", None),
            "content_text": template.content_text,
            "media_url": template.media_url,
            "platforms": template.platforms,
            "recurrence_type": template.recurrence_type,
            "interval_days": template.interval_days,
            "start_date": template.start_date,
            "end_date": template.end_date,
            "max_occurrences": template.max_occurrences,
            "occurrence_count": template.occurrence_count,
            "timezone": template.timezone,
            "status": template.status,
        }


def create_scheduled_post(
    template_id: int,
    scheduled_at,
    reposted_from_id: int | None = None,
):
    with SessionLocal() as db:
        post = ScheduledPost(
            template_id=template_id,
            scheduled_at=scheduled_at,
            reposted_from_id=reposted_from_id,
        )

        db.add(post)
        db.commit()
        db.refresh(post)

        return {
            "id": post.id,
            "template_id": post.template_id,
            "scheduled_at": post.scheduled_at,
        }
