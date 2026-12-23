from sqlalchemy import func, select

from app.db.models import ActivityLog
from app.db.session import SessionLocal


def list_activity(*, page=1, limit=50, actor_user_id=None, subject_user_id=None,
                  brand_id=None, post_id=None, action=None, entity_type=None,
                  date_from=None, date_to=None):
    with SessionLocal() as db:
        query = select(ActivityLog)
        if actor_user_id is not None:
            query = query.where(ActivityLog.actor_user_id == actor_user_id)
        if subject_user_id is not None:
            query = query.where(ActivityLog.subject_user_id == subject_user_id)
        if brand_id is not None:
            query = query.where(ActivityLog.brand_id == brand_id)
        if post_id is not None:
            query = query.where(ActivityLog.post_id == post_id)
        if action:
            query = query.where(ActivityLog.action == action)
        if entity_type:
            query = query.where(ActivityLog.entity_type == entity_type)
        if date_from:
            query = query.where(ActivityLog.created_at >= date_from)
        if date_to:
            query = query.where(ActivityLog.created_at <= date_to)
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = db.scalars(query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
                          .offset((page - 1) * limit).limit(limit)).all()
        return [{
            "id": row.id,
            "actor_user_id": row.actor_user_id,
            "actor_email": row.actor_email,
            "actor_role": row.actor_role,
            "subject_user_id": row.subject_user_id,
            "subject_email": row.subject_email,
            "brand_id": row.brand_id,
            "brand_name": row.brand_name,
            "post_id": row.post_id,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "details": row.details,
            "ip_address": row.ip_address,
            "created_at": row.created_at.isoformat(),
        } for row in rows], total
