from datetime import datetime, timezone

from sqlalchemy import Date, cast, delete, func, or_, select

from app.db.models import (
    Brand,
    PostApprovalStage,
    PostTarget,
    PostTemplate,
    ScheduledPost,
    SocialAccount,
    User,
    UserProfile,
)
from app.db.session import SessionLocal


def create_post_template(
    user_id: int,
    content_text: str,
    media_url: str | None,
    platforms: list[str],
    recurrence_type: str,
    interval_days: int,
    start_date: datetime,
    end_date: datetime | None = None,
    max_occurrences: int | None = None,
    timezone: str = "UTC",
    generation_title: str | None = None,
):
    with SessionLocal() as db:
        template = PostTemplate(
            user_id=user_id,
            content_text=content_text,
            generation_title=generation_title,
            media_url=media_url,
            platforms=list(platforms or []),
            recurrence_type=recurrence_type,
            interval_days=interval_days,
            start_date=start_date,
            end_date=end_date,
            max_occurrences=max_occurrences,
            timezone=timezone,
        )
        db.add(template)
        db.commit()
        db.refresh(template)
        return {
            "id": template.id,
            "user_id": template.user_id,
            "content_text": template.content_text,
            "generation_title": template.generation_title,
            "media_url": template.media_url,
            "platforms": template.platforms,
            "recurrence_type": template.recurrence_type,
            "interval_days": template.interval_days,
            "start_date": template.start_date,
            "end_date": template.end_date,
            "max_occurrences": template.max_occurrences,
            "timezone": template.timezone,
            "status": template.status,
        }


def get_template_by_id(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if not template:
            return None
        return {
            "id": template.id,
            "user_id": template.user_id,
            "content_text": template.content_text,
            "generation_title": template.generation_title,
            "media_url": template.media_url,
            "platforms": template.platforms,
            "recurrence_type": template.recurrence_type,
            "interval_days": template.interval_days,
            "start_date": template.start_date,
            "end_date": template.end_date,
            "max_occurrences": template.max_occurrences,
            "timezone": template.timezone,
            "status": template.status,
            "created_at": template.created_at,
        }


def pause_template(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if template:
            template.status = "paused"
            db.commit()
        return {"id": template_id, "status": "paused"} if template else None


def resume_template(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if template:
            template.status = "active"
            db.commit()
        return {"id": template_id, "status": "active"} if template else None


def increment_occurrence_count(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if not template:
            return None
        template.occurrence_count = (template.occurrence_count or 0) + 1
        db.commit()
        return {"id": template.id, "occurrence_count": template.occurrence_count}


def mark_template_completed(template_id: int):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if not template:
            return None
        template.status = "completed"
        db.commit()
        return {"id": template.id, "status": template.status}


def has_ai_generated_post_for_trigger_today(user_id: int, trigger_name: str | None):
    with SessionLocal() as db:
        post_id = db.execute(
            select(ScheduledPost.id)
            .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
            .where(
                ScheduledPost.trigger_name == trigger_name,
                ScheduledPost.ai_generated.is_(True),
                cast(ScheduledPost.created_at, Date) == func.current_date(),
                PostTemplate.user_id == user_id,
            )
            .limit(1)
        ).scalar_one_or_none()
        return post_id is not None


def create_ai_generated_post(
    user_id: int,
    content_text: str,
    media_url: str | None,
    platforms: list[str],
    scheduled_at: datetime | None,
    trigger_type: str | None,
    trigger_name: str | None,
    generation_title: str | None = None,
):
    with SessionLocal() as db:
        template_start_date = scheduled_at or datetime.now(timezone.utc)
        template = PostTemplate(
            user_id=user_id,
            content_text=content_text,
            generation_title=generation_title,
            media_url=media_url,
            platforms=list(platforms or []),
            recurrence_type="ONE_TIME",
            interval_days=1,
            start_date=template_start_date,
            timezone="UTC",
        )
        db.add(template)
        db.flush()

        post = ScheduledPost(
            template_id=template.id,
            scheduled_at=None,
            status="draft",
            ai_generated=True,
            trigger_type=trigger_type,
            trigger_name=trigger_name,
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        return {"id": post.id, "template_id": template.id}


def save_confirmation_token(post_id: int, token: str):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None
        post.confirmation_token = token
        post.confirmation_sent_at = datetime.now(timezone.utc)
        post.token_used = False
        db.commit()
        return {
            "id": post.id,
            "confirmation_token": post.confirmation_token,
            "confirmation_sent_at": post.confirmation_sent_at,
            "token_used": post.token_used,
        }


def approve_post(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None
        post.status = "approved"
        post.approved_at = datetime.now(timezone.utc)
        post.token_used = True
        db.commit()
        return {"id": post.id, "status": post.status, "approved_at": post.approved_at}


def create_scheduled_post(
    template_id: int,
    scheduled_at: datetime | None,
    reposted_from_id: int | None = None,
    status: str = "scheduled",
):
    with SessionLocal() as db:
        post = ScheduledPost(
            template_id=template_id,
            scheduled_at=scheduled_at,
            status=status,
            reposted_from_id=reposted_from_id,
        )
        db.add(post)
        db.commit()
        db.refresh(post)
        return {
            "id": post.id,
            "template_id": post.template_id,
            "scheduled_at": post.scheduled_at,
            "status": post.status,
            "regeneration_count": getattr(post, "regeneration_count", 0),
            "reposted_from_id": post.reposted_from_id,
            "ai_generated": post.ai_generated,
            "trigger_type": post.trigger_type,
            "trigger_name": post.trigger_name,
        }


def get_post_by_id(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None
        template = db.get(PostTemplate, post.template_id)
        if not template:
            return None
        return {
            "id": post.id,
            "template_id": post.template_id,
            "user_id": template.user_id,
            "status": post.status,
            "regeneration_count": getattr(post, "regeneration_count", 0),
            "scheduled_at": post.scheduled_at,
            "confirmation_sent_at": post.confirmation_sent_at,
            "created_at": getattr(post, "created_at", None),
            "confirmation_token": post.confirmation_token,
            "superadmin_token": post.superadmin_token,
            "admin_token": post.superadmin_token,
            "token_used": post.token_used,
            "superadmin_token_used": post.superadmin_token_used,
            "admin_token_used": post.superadmin_token_used,
            "approved_at": post.approved_at,
            "rejection_reason": post.rejection_reason,
            "ai_generated": post.ai_generated,
            "trigger_type": post.trigger_type,
            "trigger_name": post.trigger_name,
            "reposted_from_id": post.reposted_from_id,
            "content_text": template.content_text,
            "title": getattr(template, "generation_title", None),
            "generation_title": getattr(template, "generation_title", None),
            "media_url": template.media_url,
            "platforms": template.platforms,
            "timezone": template.timezone,
        }


def update_post_template(template_id: int, **kwargs):
    with SessionLocal() as db:
        template = db.get(PostTemplate, template_id)
        if not template:
            return None

        if "content_text" in kwargs and kwargs["content_text"] is not None:
            template.content_text = kwargs["content_text"]
        if "media_url" in kwargs and kwargs["media_url"] is not None:
            template.media_url = kwargs["media_url"]
        if "platforms" in kwargs and kwargs["platforms"] is not None:
            template.platforms = list(kwargs["platforms"])
        if "timezone" in kwargs and kwargs["timezone"] is not None:
            template.timezone = kwargs["timezone"]

        db.commit()
        return {
            "id": template.id,
            "content_text": template.content_text,
            "generation_title": template.generation_title,
            "media_url": template.media_url,
            "platforms": template.platforms,
        }


def update_post(post_id: int, **kwargs):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None

        if kwargs.pop("increment_regeneration_count", False):
            post.regeneration_count = getattr(post, "regeneration_count", 0) + 1

        if "scheduled_at" in kwargs and kwargs["scheduled_at"] is not None:
            post.scheduled_at = kwargs["scheduled_at"]
        if "status" in kwargs and kwargs["status"] is not None:
            post.status = kwargs["status"]
        if kwargs.get("clear_confirmation"):
            post.confirmation_token = None
            post.confirmation_sent_at = None
            post.admin_requested_at = None
            post.token_used = False

        template = db.get(PostTemplate, post.template_id)
        if template:
            if "content_text" in kwargs and kwargs["content_text"] is not None:
                template.content_text = kwargs["content_text"]
            if "generation_title" in kwargs and kwargs["generation_title"] is not None:
                template.generation_title = kwargs["generation_title"]
            if "media_url" in kwargs and kwargs["media_url"] is not None:
                template.media_url = kwargs["media_url"]
            if "platforms" in kwargs and kwargs["platforms"] is not None:
                template.platforms = list(kwargs["platforms"])

        db.commit()
        return {
            "id": post.id,
            "template_id": post.template_id,
            "status": post.status,
            "regeneration_count": getattr(post, "regeneration_count", 0),
            "scheduled_at": post.scheduled_at,
        }


def delete_post(post_id: int):
    with SessionLocal() as db:
        db.execute(delete(PostTarget).where(PostTarget.scheduled_post_id == post_id))
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None
        db.delete(post)
        db.commit()
        return {"id": post_id, "deleted": True}


def get_posts_by_status(user_id: int, status: str | None = None):
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost)
            .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
            .where(PostTemplate.user_id == user_id)
        )
        if status is not None:
            stmt = stmt.where(ScheduledPost.status == status)
        rows = db.execute(stmt.order_by(ScheduledPost.scheduled_at.asc())).scalars().all()

        result = []
        for post in rows:
            template = db.get(PostTemplate, post.template_id)
            result.append({
                "id": post.id,
                "template_id": post.template_id,
                "user_id": template.user_id,
                "status": post.status,
                "scheduled_at": post.scheduled_at,
                "created_at": post.created_at,
                "regeneration_count": getattr(post, "regeneration_count", 0),
                "title": getattr(template, "generation_title", None),
                "content_text": template.content_text,
                "media_url": template.media_url,
                "platforms": template.platforms,
                "ai_generated": post.ai_generated,
                "trigger_type": post.trigger_type,
                "trigger_name": post.trigger_name,
                "reposted_from_id": post.reposted_from_id,
            })
        return result


def get_posts_by_status_for_admin(admin_id: int, status: str | None = None):
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost)
            .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
            .join(User, PostTemplate.user_id == User.id)
            .where(or_(User.id == admin_id, User.admin_id == admin_id))
        )
        if status is not None:
            stmt = stmt.where(ScheduledPost.status == status)
        rows = db.execute(stmt.order_by(ScheduledPost.scheduled_at.asc())).scalars().all()

        result = []
        for post in rows:
            template = db.get(PostTemplate, post.template_id)
            result.append({
                "id": post.id,
                "template_id": post.template_id,
                "user_id": template.user_id,
                "status": post.status,
                "scheduled_at": post.scheduled_at,
                "created_at": post.created_at,
                "regeneration_count": getattr(post, "regeneration_count", 0),
                "title": getattr(template, "generation_title", None),
                "content_text": template.content_text,
                "media_url": template.media_url,
                "platforms": template.platforms,
                "ai_generated": post.ai_generated,
                "trigger_type": post.trigger_type,
                "trigger_name": post.trigger_name,
                "reposted_from_id": post.reposted_from_id,
            })
        return result


def get_all_posts_for_superadmin(status_filter: str | None = None):
    with SessionLocal() as db:
        stmt = (
            select(ScheduledPost)
            .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
            .join(User, PostTemplate.user_id == User.id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .outerjoin(PostApprovalStage, PostApprovalStage.scheduled_post_id == ScheduledPost.id)
            .where(ScheduledPost.status != "scheduled")
        )
        if status_filter:
            stmt = stmt.where(ScheduledPost.status == status_filter)
        stmt = stmt.order_by(ScheduledPost.created_at.desc())

        rows = db.execute(stmt).scalars().all()
        if not rows:
            return []

        post_ids = [post.id for post in rows]
        templates_by_id = {
            template.id: template
            for template in db.execute(
                select(PostTemplate).where(
                    PostTemplate.id.in_({post.template_id for post in rows})
                )
            ).scalars().all()
        }
        users_by_id = {
            user.id: user
            for user in db.execute(
                select(User).where(
                    User.id.in_({template.user_id for template in templates_by_id.values()})
                )
            ).scalars().all()
        }

        brands_by_post = {post_id: [] for post_id in post_ids}
        brand_rows = db.execute(
            select(PostTarget.scheduled_post_id, Brand.id, Brand.name)
            .join(SocialAccount, PostTarget.social_account_id == SocialAccount.id)
            .join(Brand, SocialAccount.brand_id == Brand.id)
            .where(PostTarget.scheduled_post_id.in_(post_ids))
            .order_by(PostTarget.scheduled_post_id, Brand.id)
        ).all()
        for row in brand_rows:
            brands = brands_by_post[row.scheduled_post_id]
            if not any(brand["id"] == row.id for brand in brands):
                brands.append({"id": row.id, "name": row.name})

        admin_ids = {
            user.admin_id
            for user in users_by_id.values()
            if user.admin_id is not None
        }
        admins_by_id = {}
        if admin_ids:
            admin_rows = db.execute(
                select(User.id, User.org_name, User.email).where(
                    User.id.in_(admin_ids), User.role == "admin"
                )
            ).all()
            admins_by_id = {
                row.id: {"id": row.id, "name": row.org_name, "email": row.email}
                for row in admin_rows
            }

        result = []
        for post in rows:
            template = templates_by_id[post.template_id]
            user = users_by_id.get(template.user_id)
            brands = brands_by_post.get(post.id, [])
            result.append({
                "id": post.id,
                "template_id": post.template_id,
                "user_id": template.user_id,
                "status": post.status,
                "scheduled_at": post.scheduled_at,
                "created_at": post.created_at,
                "regeneration_count": getattr(post, "regeneration_count", 0),
                "title": getattr(template, "generation_title", None),
                "content_text": template.content_text,
                "media_url": template.media_url,
                "platforms": template.platforms,
                "user_email": user.email if user else None,
                "admin": admins_by_id.get(user.admin_id) if user else None,
                "brands": brands,
                "brand_name": brands[0]["name"] if brands else None,
                "persona": None,
                "ai_generated": post.ai_generated,
                "trigger_type": post.trigger_type,
                "trigger_name": post.trigger_name,
                "reposted_from_id": post.reposted_from_id,
            })
        return result


def update_post_status(post_id: int, status: str):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)
        if not post:
            return None
        post.status = status
        db.commit()
        return {"id": post.id, "status": post.status}


def mark_token_used(post_id: int):
    with SessionLocal() as db:
        post = db.get(ScheduledPost, post_id)

        if not post:
            return False

        post.token_used = True
        db.commit()

        return True
