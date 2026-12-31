"""Best-effort writes for the durable security and product activity trail."""

from app.core.logging import logger
from app.core.request_context import request_ip_address
from app.db.models import ActivityLog
from app.db.session import SessionLocal


def record_activity(
    action: str,
    entity_type: str,
    *,
    actor: dict | None = None,
    actor_email: str | None = None,
    actor_role: str | None = None,
    subject_user_id: int | None = None,
    subject_email: str | None = None,
    brand_id: int | None = None,
    brand_name: str | None = None,
    post_id: int | None = None,
    entity_id: int | str | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> None:
    """Persist event snapshots; never include credentials or full post content."""
    ip_address = ip_address or request_ip_address.get()
    actor_user_id = (actor or {}).get("user_id", (actor or {}).get("id"))
    actor_email = actor_email or (actor or {}).get("email")
    actor_role = actor_role or (actor or {}).get("role")
    try:
        with SessionLocal() as db:
            if actor_user_id and (not actor_email or not actor_role):
                from app.db.models import User
                user = db.get(User, actor_user_id)
                if user:
                    actor_email = actor_email or user.email
                    actor_role = actor_role or user.role
            db.add(ActivityLog(
                actor_user_id=actor_user_id,
                actor_email=actor_email,
                actor_role=actor_role,
                subject_user_id=subject_user_id,
                subject_email=subject_email,
                brand_id=brand_id,
                brand_name=brand_name,
                post_id=post_id,
                action=action,
                entity_type=entity_type,
                entity_id=str(entity_id) if entity_id is not None else None,
                details=details or {},
                ip_address=ip_address,
            ))
            db.commit()
    except Exception:
        logger.exception("Could not write activity log event %s", action)
