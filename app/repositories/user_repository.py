from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.db.models import (
    AccountManagementAuditLog,
    Brand,
    PostTemplate,
    ScheduledPost,
    SocialAccount,
    User,
    UserBrand,
    UserProfile,
)
from app.db.session import SessionLocal


def _managed_account_relationships(db: Session, users: list[User]):
    """Load admin identities and all brand memberships for a group of accounts."""
    admin_ids = {user.admin_id for user in users if user.admin_id is not None}
    admin_by_id = {}
    if admin_ids:
        admins = db.execute(
            select(User.id, User.personal_name, User.org_name, User.email).where(
                User.id.in_(admin_ids), User.role == "admin"
            )
        ).all()
        admin_by_id = {
            row.id: {
                "id": row.id,
                "name": row.personal_name or row.org_name,
                "personal_name": row.personal_name,
                "org_name": row.org_name,
                "email": row.email,
            }
            for row in admins
        }

    user_ids = [user.id for user in users]
    brands_by_user = {user_id: [] for user_id in user_ids}
    if user_ids:
        memberships = db.execute(
            select(UserBrand.user_id, Brand.id, Brand.name)
            .join(Brand, Brand.id == UserBrand.brand_id)
            .where(UserBrand.user_id.in_(user_ids))
            .order_by(UserBrand.user_id, Brand.id)
        ).all()
        for row in memberships:
            brands_by_user[row.user_id].append({"id": row.id, "name": row.name})

    return admin_by_id, brands_by_user


def create_user(
    email: str,
    password_hash: str,
    role: str = "user",
    admin_id: int | None = None,
    invite_code: str | None = None,
    personal_name: str | None = None,
    org_name: str | None = None,
    address: str | None = None,
    timezone: str = "UTC",
    must_change_password: bool = False,
    temporary_password_expires_at: datetime | None = None,
    can_self_approve_posts: bool = False,
):
    with SessionLocal() as db:
        if role == "superadmin":
            existing = db.execute(
                select(User).where(User.role == "superadmin")
            ).first()
            if existing:
                raise ValueError("SuperAdmin already exists")

        user = User(
            email=email.strip().lower(),
            password_hash=password_hash,
            role=role,
            can_self_approve_posts=can_self_approve_posts if role == "admin" else False,
            admin_id=admin_id,
            invite_code=invite_code,
            timezone=timezone,
            personal_name=personal_name,
            org_name=org_name,
            address=address,
            must_change_password=must_change_password,
            temporary_password_expires_at=temporary_password_expires_at,
        )

        db.add(user)
        db.flush()

        profile = UserProfile(
            user_id=user.id,
        )

        db.add(profile)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if role == "superadmin":
                raise ValueError("SuperAdmin already exists") from exc
            raise

        db.refresh(user)
        db.refresh(profile)

        return {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "can_self_approve_posts": user.can_self_approve_posts,
            "admin_id": user.admin_id,
            "invite_code": user.invite_code,
            "timezone": user.timezone,
            "personal_name": user.personal_name,
            "profile_image": user.profile_image,
            "org_name": user.org_name,
            "address": user.address,
            "is_active": user.is_active,
            "auth_version": user.auth_version,
            "deleted_at": user.deleted_at,
            "must_change_password": user.must_change_password,
            "temporary_password_expires_at": user.temporary_password_expires_at,
        }


def get_user_by_email(email: str):
    with SessionLocal() as db:
        user = db.execute(
            select(User).where(User.email == email.strip().lower())
        ).scalar_one_or_none()
        if not user:
            return None
        return {
            "id": user.id,
            "email": user.email,
            "password_hash": user.password_hash,
            "timezone": user.timezone,
            "role": user.role,
            "admin_id": user.admin_id,
            "can_self_approve_posts": user.can_self_approve_posts,
            "invite_code": user.invite_code,
            "last_login_at": user.last_login_at,
            "created_at": user.created_at,
            "personal_name": user.personal_name,
            "profile_image": user.profile_image,
            "org_name": user.org_name,
            "address": user.address,
            "is_active": user.is_active,
            "auth_version": user.auth_version,
            "deleted_at": user.deleted_at,
            "must_change_password": user.must_change_password,
            "temporary_password_expires_at": user.temporary_password_expires_at,
        }


def get_user_by_id(user_id: int):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user:
            return None
        return {
            "id": user.id,
            "email": user.email,
            "timezone": user.timezone,
            "role": user.role,
            "admin_id": user.admin_id,
            "can_self_approve_posts": user.can_self_approve_posts,
            "invite_code": user.invite_code,
            "last_login_at": user.last_login_at,
            "created_at": user.created_at,
            "is_active": user.is_active,
            "auth_version": user.auth_version,
            "deleted_at": user.deleted_at,
            "org_name": user.org_name,
            "personal_name": user.personal_name,
            "profile_image": user.profile_image,
            "must_change_password": user.must_change_password,
        }



def replace_profile_image(user_id: int, profile_image: str) -> str | None:
    """Set an account's profile image and return its previous URL after commit."""
    with SessionLocal() as db:
        try:
            user = db.get(User, user_id)
            if not user:
                raise LookupError("Authenticated user no longer exists")
            previous_url = user.profile_image
            user.profile_image = profile_image
            db.commit()
            return previous_url
        except Exception:
            db.rollback()
            raise

def _add_account_audit(db, actor: User, target: User, action: str,
                       old_value: str | None, new_value: str | None):
    db.add(AccountManagementAuditLog(
        actor_user_id=actor.id,
        actor_email=actor.email,
        target_user_id=target.id,
        target_email=target.email,
        action=action,
        old_value=old_value,
        new_value=new_value,
    ))


def _managed_account(db, target_user_id: int):
    target = db.execute(
        select(User).where(User.id == target_user_id).with_for_update()
    ).scalar_one_or_none()
    return target if target and target.deleted_at is None and target.role in {"user", "admin"} else None


def set_account_active(actor_user_id: int, target_user_id: int, is_active: bool):
    with SessionLocal() as db:
        actor = db.get(User, actor_user_id)
        target = _managed_account(db, target_user_id)
        if not actor or actor.role != "superadmin" or actor.deleted_at is not None or not actor.is_active or not target:
            return None
        previous = target.is_active
        if previous == is_active:
            return {"id": target.id, "email": target.email, "role": target.role, "is_active": target.is_active}
        if previous != is_active:
            target.is_active = is_active
            target.auth_version += 1
            _add_account_audit(
                db, actor, target,
                f"{target.role.upper()}_{'ACTIVATED' if is_active else 'DEACTIVATED'}",
                "active" if previous else "inactive",
                "active" if is_active else "inactive",
            )
            db.commit()
        return {"id": target.id, "email": target.email, "role": target.role,
                "is_active": target.is_active}


def set_account_role(actor_user_id: int, target_user_id: int, role: str):
    if role not in {"user", "admin"}:
        return None
    with SessionLocal() as db:
        actor = db.get(User, actor_user_id)
        target = _managed_account(db, target_user_id)
        if not actor or actor.role != "superadmin" or actor.deleted_at is not None or not actor.is_active or not target:
            return None
        previous = target.role
        if previous == role:
            return {"id": target.id, "email": target.email, "role": target.role, "is_active": target.is_active}
        if not ((previous, role) in {("user", "admin"), ("admin", "user")}):
            return None
        if previous == "admin":
            return {"error": "users_need_reassignment"}
        if role == "admin":
            target.admin_id = None
        elif previous == "admin":
            db.execute(update(User).where(User.admin_id == target.id).values(admin_id=None))
        target.role = role
        target.auth_version += 1
        action = "USER_UPGRADED_TO_ADMIN" if role == "admin" else "ADMIN_DOWNGRADED_TO_USER"
        _add_account_audit(db, actor, target, action, previous, role)
        db.commit()
        return {"id": target.id, "email": target.email, "role": target.role,
                "is_active": target.is_active}


def delete_managed_account(actor_user_id: int, target_user_id: int):
    with SessionLocal() as db:
        actor = db.get(User, actor_user_id)
        target = _managed_account(db, target_user_id)
        if not actor or actor.role != "superadmin" or actor.deleted_at is not None or not actor.is_active or not target:
            return None
        result = {"id": target.id, "email": target.email, "role": target.role}
        if target.id == actor.id:
            return None
        # Preserve assigned accounts while removing the admin they reference.
        db.execute(update(User).where(User.admin_id == target.id).values(admin_id=None))
        _add_account_audit(db, actor, target, f"{target.role.upper()}_DELETED", target.role, None)
        db.delete(target)
        db.commit()
        return result


def get_user_reassignment_options(target_user_id: int):
    """Return a user and active admins within that user's current organization."""
    with SessionLocal() as db:
        target = db.get(User, target_user_id)
        if not target or target.deleted_at is not None or target.role != "user":
            return None
        current_admin = db.get(User, target.admin_id) if target.admin_id else None
        organization = current_admin.org_name if current_admin else target.org_name
        admins = db.execute(
            select(User).where(
                User.role == "admin", User.is_active.is_(True),
                User.deleted_at.is_(None), User.org_name == organization,
            ).order_by(User.org_name, User.email)
        ).scalars().all() if organization is not None else []
        return {
            "user": {"id": target.id, "email": target.email, "role": target.role,
                     "is_active": target.is_active, "org_name": target.org_name},
            "current_admin": ({"id": current_admin.id, "email": current_admin.email,
                               "org_name": current_admin.org_name, "is_active": current_admin.is_active}
                              if current_admin else None),
            "eligible_admins": [{"id": admin.id, "email": admin.email,
                                 "personal_name": admin.personal_name, "org_name": admin.org_name,
                                 "is_active": admin.is_active} for admin in admins
                                if admin.id != target.admin_id],
        }


def reassign_user(actor_user_id: int, target_user_id: int, new_admin_id: int):
    """Atomically change only the user's admin ownership and audit the transfer."""
    with SessionLocal() as db:
        try:
            actor = db.execute(select(User).where(User.id == actor_user_id).with_for_update()).scalar_one_or_none()
            target = db.execute(select(User).where(User.id == target_user_id).with_for_update()).scalar_one_or_none()
            destination = db.execute(select(User).where(User.id == new_admin_id).with_for_update()).scalar_one_or_none()
            if not actor or actor.role != "superadmin" or actor.deleted_at is not None or not actor.is_active:
                return {"error": "unauthorized"}
            if not target or target.deleted_at is not None or target.role != "user":
                return {"error": "user_not_found"}
            if not destination or destination.deleted_at is not None or destination.role != "admin":
                return {"error": "admin_not_found"}
            if not destination.is_active:
                return {"error": "admin_inactive"}
            if target.admin_id == destination.id:
                return {"error": "same_admin"}
            source = db.get(User, target.admin_id) if target.admin_id else None
            organization = source.org_name if source and source.role == "admin" else target.org_name
            if organization is None or destination.org_name != organization:
                return {"error": "organization_mismatch"}
            previous_admin_id = target.admin_id
            previous_admin = ({"id": source.id, "name": source.personal_name,
                               "email": source.email} if source else None)
            user_email = target.email
            user_name = target.personal_name
            target.admin_id = destination.id
            action = "USER_TEMPORARY_ASSIGNMENT_COMPLETED" if source and source.role == "superadmin" else "USER_REASSIGNED_MANUAL"
            _add_account_audit(db, actor, target, action, str(previous_admin_id) if previous_admin_id is not None else None, str(destination.id))
            db.commit()
            return {"user_id": target.id, "user_email": user_email, "user_name": user_name,
                    "previous_admin_id": previous_admin_id, "previous_admin": previous_admin,
                    "new_admin_id": destination.id,
                    "new_admin": {"id": destination.id,
                                  "name": destination.personal_name,
                                  "email": destination.email}}
        except Exception:
            db.rollback()
            raise


def recommend_admin_for_downgrade(source_admin_id: int):
    """Return eligible same-organization admins ordered by current user count."""
    with SessionLocal() as db:
        source = db.get(User, source_admin_id)
        if not source or source.role != "admin" or source.deleted_at is not None:
            return None
        result = []
        for admin in db.execute(select(User).where(
            User.role == "admin", User.is_active.is_(True), User.deleted_at.is_(None),
            User.id != source_admin_id, User.org_name == source.org_name
        ).order_by(User.id)).scalars():
            count = db.scalar(select(func.count(User.id)).where(
                User.admin_id == admin.id, User.deleted_at.is_(None), User.role == "user"
            )) or 0
            result.append({"id": admin.id, "name": admin.personal_name or admin.org_name,
                           "assigned_user_count": count})
        result.sort(key=lambda item: (item["assigned_user_count"], item["id"]))
        return {"source_admin_id": source_admin_id, "eligible_admins": result,
                "recommended_admin": result[0] if result else None}


def list_temporary_assignments():
    with SessionLocal() as db:
        superadmin = db.execute(select(User).where(User.role == "superadmin", User.deleted_at.is_(None))).scalar_one_or_none()
        if not superadmin:
            return []
        users = db.execute(select(User).where(User.admin_id == superadmin.id, User.role == "user",
            User.deleted_at.is_(None)).order_by(User.id)).scalars().all()
        return [{"id": user.id, "email": user.email, "role": user.role,
                 "temporary_admin_id": superadmin.id} for user in users]


def get_user_assignment_history(user_id: int):
    with SessionLocal() as db:
        if not db.get(User, user_id):
            return None
        rows = db.execute(select(AccountManagementAuditLog).where(
            AccountManagementAuditLog.target_user_id == user_id,
            AccountManagementAuditLog.action.in_(("USER_REASSIGNED", "USER_REASSIGNED_MANUAL",
                "USER_REASSIGNED_AUTOMATIC", "USER_REASSIGNED_TEMPORARY",
                "USER_TEMPORARY_ASSIGNMENT_COMPLETED"))
        ).order_by(AccountManagementAuditLog.created_at, AccountManagementAuditLog.id)).scalars().all()
        return [{"user_id": row.target_user_id, "previous_admin_id": row.old_value,
                 "new_admin_id": row.new_value, "method": row.action,
                 "performed_by": row.actor_user_id, "performed_at": row.created_at}
                for row in rows]


def downgrade_admin_with_reassignment(actor_id: int, source_id: int, strategy: str,
                                      assignments: dict[int, int] | None = None,
                                      approved_admin_id: int | None = None,
                                      successor_admin_id: int | None = None):
    """Reassign every managed user and downgrade the source in one transaction."""
    with SessionLocal() as db:
        try:
            actor = db.execute(select(User).where(User.id == actor_id).with_for_update()).scalar_one_or_none()
            source = db.execute(select(User).where(User.id == source_id).with_for_update()).scalar_one_or_none()
            if not actor or actor.role != "superadmin" or not actor.is_active or actor.deleted_at is not None:
                return {"error": "unauthorized"}
            if not source or source.role != "admin" or source.deleted_at is not None:
                return {"error": "admin_not_found"}
            users = db.execute(select(User).where(User.admin_id == source_id, User.role == "user",
                User.deleted_at.is_(None)).with_for_update()).scalars().all()
            if strategy == "automatic":
                candidates = []
                for admin in db.execute(select(User).where(User.role == "admin", User.id != source_id,
                    User.is_active.is_(True), User.deleted_at.is_(None), User.org_name == source.org_name)
                    .order_by(User.id).with_for_update()).scalars():
                    count = db.scalar(select(func.count(User.id)).where(User.admin_id == admin.id,
                        User.deleted_at.is_(None), User.role == "user")) or 0
                    candidates.append((count, admin.id))
                if not candidates:
                    return {"error": "no_eligible_admin"}
                recommended = min(candidates)[1]
                if approved_admin_id != recommended:
                    return {"error": "stale_recommendation", "recommended_admin_id": recommended}
                mapping = {user.id: recommended for user in users}
            elif strategy == "manual":
                mapping = assignments or {}
                if set(mapping) != {user.id for user in users}:
                    return {"error": "incomplete_assignments"}
            elif strategy == "temporary":
                mapping = {user.id: actor_id for user in users}
            else:
                return {"error": "invalid_strategy"}
            destinations = {}
            if strategy == "automatic":
                successor_admin_id = approved_admin_id
            elif strategy == "temporary":
                successor_admin_id = actor_id
            if successor_admin_id is None:
                return {"error": "successor_required"}
            mapping[source_id] = successor_admin_id
            for dest_id in set(mapping.values()):
                if dest_id == source_id:
                    return {"error": "invalid_destination"}
                dest = db.execute(select(User).where(User.id == dest_id).with_for_update()).scalar_one_or_none()
                if not dest or dest.deleted_at is not None or not dest.is_active or dest.role not in {"admin", "superadmin"}:
                    return {"error": "invalid_destination"}
                if dest.role == "admin" and dest.org_name != source.org_name:
                    return {"error": "organization_mismatch"}
                if dest.role == "superadmin" and strategy != "temporary":
                    return {"error": "invalid_destination"}
                destinations[dest_id] = dest
            reassigned_users = []
            for user in users:
                destination = destinations[mapping[user.id]]
                previous_id = user.admin_id
                previous_admin = source
                reassigned_users.append({
                    "user_id": user.id, "user_email": user.email,
                    "user_name": user.personal_name,
                    "previous_admin_id": previous_id,
                    "previous_admin": {"id": previous_admin.id,
                                       "name": previous_admin.personal_name,
                                       "email": previous_admin.email},
                    "new_admin_id": destination.id,
                    "new_admin": {"id": destination.id,
                                  "name": destination.personal_name,
                                  "email": destination.email},
                })
                user.admin_id = destination.id
                method = "TEMPORARY" if destination.role == "superadmin" else strategy.upper()
                _add_account_audit(db, actor, user, "USER_REASSIGNED_" + method,
                                   str(previous_id), str(destination.id))
            source.admin_id = successor_admin_id
            source.role = "user"
            source.can_self_approve_posts = False
            source.auth_version += 1
            _add_account_audit(db, actor, source, "ADMIN_DOWNGRADED", "admin", "user")
            db.commit()
            return {"source_admin_id": source_id, "role": "user", "reassigned_count": len(users),
                    "strategy": strategy, "reassigned_users": reassigned_users}
        except Exception:
            db.rollback()
            raise


def list_managed_accounts(page: int = 1, limit: int = 10, role: str | None = None,
                          status: str | None = None, search: str | None = None):
    with SessionLocal() as db:
        filters = [User.role.in_(("user", "admin")), User.deleted_at.is_(None)]
        if role:
            filters.append(User.role == role)
        if status:
            filters.append(User.is_active.is_(status == "ACTIVE"))
        if search:
            term = f"%{search.strip()}%"
            filters.append(or_(User.email.ilike(term), User.org_name.ilike(term), UserProfile.brand_name.ilike(term)))
        total = db.scalar(
            select(func.count(func.distinct(User.id)))
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(*filters)
        ) or 0
        rows = db.execute(
            select(
                User,
                UserProfile.persona,
                UserProfile.industry,
                UserProfile.brand_name,
                select(func.count(PostTemplate.id))
                .where(PostTemplate.user_id == User.id)
                .scalar_subquery().label("total_templates"),
                select(func.count(ScheduledPost.id))
                .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
                .where(PostTemplate.user_id == User.id)
                .scalar_subquery().label("total_posts"),
            )
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .where(*filters)
            .order_by(User.created_at.desc(), User.id)
            .offset((page - 1) * limit)
            .limit(limit)
        ).all()
        result = []
        admins_by_id, brands_by_user = _managed_account_relationships(
            db, [row[0] for row in rows]
        )
        for user, persona, industry, brand_name, template_count, post_count in rows:
            platforms = db.execute(
                select(SocialAccount.platform).where(SocialAccount.user_id == user.id)
            ).scalars().all()
            result.append({
                "id": user.id, "email": user.email, "role": user.role,
                "is_active": user.is_active, "admin_id": user.admin_id,
                "can_self_approve_posts": user.can_self_approve_posts,
                "org_name": user.org_name, "address": user.address,
                "personal_name": user.personal_name,
                "profile_image": user.profile_image,
                "name": user.org_name or brand_name, "last_login_at": user.last_login_at,
                "created_at": user.created_at, "persona": persona,
                "industry": industry, "brand_name": brand_name,
                "admin": admins_by_id.get(user.admin_id),
                "brands": brands_by_user.get(user.id, []),
                "connected_platforms": platforms,
                "total_templates": template_count or 0, "total_posts": post_count or 0,
            })
        return result, total


def get_managed_account(user_id: int):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user or user.deleted_at is not None or user.role not in {"user", "admin"}:
            return None
        profile = db.execute(
            select(UserProfile).where(UserProfile.user_id == user_id)
        ).scalar_one_or_none()
        platforms = db.execute(
            select(SocialAccount.platform).where(SocialAccount.user_id == user_id)
        ).scalars().all()
        total_templates = db.scalar(
            select(func.count(PostTemplate.id)).where(PostTemplate.user_id == user_id)
        ) or 0
        total_posts = db.scalar(
            select(func.count(ScheduledPost.id))
            .join(PostTemplate, ScheduledPost.template_id == PostTemplate.id)
            .where(PostTemplate.user_id == user_id)
        ) or 0
        admins_by_id, brands_by_user = _managed_account_relationships(db, [user])
        return {"id": user.id, "email": user.email, "role": user.role,
                "is_active": user.is_active, "admin_id": user.admin_id,
                "can_self_approve_posts": user.can_self_approve_posts,
                "org_name": user.org_name, "address": user.address,
                "personal_name": user.personal_name,
                "profile_image": user.profile_image,
                "created_at": user.created_at, "last_login_at": user.last_login_at,
                "persona": profile.persona if profile else None,
                "industry": profile.industry if profile else None,
                "brand_name": profile.brand_name if profile else None,
                "admin": admins_by_id.get(user.admin_id),
                "brands": brands_by_user.get(user.id, []),
                "connected_platforms": platforms, "total_templates": total_templates,
                "total_posts": total_posts}


def get_user_profile(user_id: int):
    with SessionLocal() as db:
        profile = db.execute(
            select(UserProfile).where(UserProfile.user_id == user_id)
        ).scalar_one_or_none()
        if not profile:
            # Older accounts (including admins created before profiles were
            # provisioned automatically) may not have a profile row. Post
            # generation still needs the profile-shaped settings dict, so
            # create the same empty profile used for new accounts.
            if not db.get(User, user_id):
                return None

            profile = UserProfile(user_id=user_id)
            db.add(profile)
            try:
                db.commit()
            except IntegrityError:
                # Another request may have created it after our initial read.
                db.rollback()
                profile = db.execute(
                    select(UserProfile).where(UserProfile.user_id == user_id)
                ).scalar_one_or_none()
                if not profile:
                    raise
            else:
                db.refresh(profile)
        return {
            "id": profile.id,
            "user_id": profile.user_id,
            "persona": profile.persona,
            "industry": profile.industry,
            "brand_name": profile.brand_name,
            "logo_url": profile.logo_url,

            # ⭐ NEW — Logo size + position
            "logo_size": profile.logo_size
            if profile.logo_size is not None
            else 60,
            "logo_position_x": profile.logo_position_x
            if profile.logo_position_x is not None
            else 4,
            "logo_position_y": profile.logo_position_y
            if profile.logo_position_y is not None
            else 4,

            "footer_enabled": profile.footer_enabled,
            "footer_text": profile.footer_text,
            "footer_url": profile.footer_url,

            # ⭐ NEW — Footer size + position
            "footer_height": profile.footer_height
            if profile.footer_height is not None
            else 60,
            "footer_width": profile.footer_width
            if profile.footer_width is not None
            else 100,
            "footer_position_x": profile.footer_position_x or 0,
            "footer_position_y": profile.footer_position_y or 0,

            "overlay_text": profile.overlay_text,
            "overlay_position": profile.overlay_position,
            "overlay_text_size": profile.overlay_text_size,

            # ⭐ NEW — Overlay text color
            "overlay_color": profile.overlay_color or "#ffffff",

            "tone": profile.tone,
            "audience": profile.audience,
            "country_code": profile.country_code,
            "language": profile.language,
            "posts_per_week": profile.posts_per_week,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }


def get_users_with_complete_profiles():
    with SessionLocal() as db:
        user_ids = db.execute(
            select(UserProfile.user_id).where(
                UserProfile.persona.is_not(None),
                UserProfile.industry.is_not(None),
                UserProfile.brand_name.is_not(None),
                UserProfile.tone.is_not(None),
                UserProfile.country_code.is_not(None),
            )
        ).scalars().all()
        return [{"user_id": user_id} for user_id in user_ids]


def update_last_login(user_id: int):
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if not user:
            return None
        user.last_login_at = datetime.now(timezone.utc)
        db.commit()
        return {"id": user.id, "last_login_at": user.last_login_at}


def get_admins():
    with SessionLocal() as db:
        admins = db.execute(
            select(User).where(User.role == "admin")
        ).scalars().all()

        return [
            {
                "id": admin.id,
                "email": admin.email,
                "role": admin.role,
                "admin_id": admin.admin_id,
                "invite_code": admin.invite_code,
                "org_name": admin.org_name,
                "personal_name": admin.personal_name,
                "address": admin.address,
            }
            for admin in admins
        ]


def save_user_profile(
    user_id: int,
    persona: str | None,
    industry: str | None,
    brand_name: str | None,
    logo_url: str | None,
    tone: str | None,
    audience: str | None,
    country_code: str | None,
    language: str | None,
    posts_per_week: int,

    # ⭐ NEW — Logo size + position
    logo_size: int | None = None,
    logo_position_x: int | None = None,
    logo_position_y: int | None = None,

    # ⭐ NEW — Footer size + position
    footer_height: int | None = None,
    footer_width: int | None = None,
    footer_position_x: int | None = None,
    footer_position_y: int | None = None,

    # ⭐ NEW — Overlay color
    overlay_color: str | None = None,
):
    with SessionLocal() as db:
        profile = db.execute(
            select(UserProfile).where(
                UserProfile.user_id == user_id
            )
        ).scalar_one_or_none()

        if profile:
            profile.persona = persona
            profile.industry = industry
            profile.brand_name = brand_name
            profile.logo_url = logo_url
            profile.tone = tone
            profile.audience = audience
            profile.country_code = country_code
            profile.language = language
            profile.posts_per_week = posts_per_week

            # ⭐ NEW — update if provided
            if logo_size is not None:
                profile.logo_size = logo_size
            if logo_position_x is not None:
                profile.logo_position_x = logo_position_x
            if logo_position_y is not None:
                profile.logo_position_y = logo_position_y

            if footer_height is not None:
                profile.footer_height = footer_height
            if footer_width is not None:
                profile.footer_width = footer_width
            if footer_position_x is not None:
                profile.footer_position_x = footer_position_x
            if footer_position_y is not None:
                profile.footer_position_y = footer_position_y

            if overlay_color is not None:
                profile.overlay_color = overlay_color

        else:
            profile = UserProfile(
                user_id=user_id,
                persona=persona,
                industry=industry,
                brand_name=brand_name,
                logo_url=logo_url,
                tone=tone,
                audience=audience,
                country_code=country_code,
                language=language,
                posts_per_week=posts_per_week,

                # ⭐ NEW
                logo_size=logo_size if logo_size is not None else 60,
                logo_position_x=logo_position_x
                if logo_position_x is not None
                else 4,
                logo_position_y=logo_position_y
                if logo_position_y is not None
                else 4,

                footer_height=footer_height
                if footer_height is not None
                else 60,
                footer_width=footer_width
                if footer_width is not None
                else 100,
                footer_position_x=footer_position_x or 0,
                footer_position_y=footer_position_y or 0,

                overlay_color=overlay_color or "#ffffff",
            )
            db.add(profile)

        db.commit()
        db.refresh(profile)

        return {
            "id": profile.id,
            "user_id": profile.user_id,
            "persona": profile.persona,
            "industry": profile.industry,
            "brand_name": profile.brand_name,
            "logo_url": profile.logo_url,

            # ⭐ NEW
            "logo_size": profile.logo_size,
            "logo_position_x": profile.logo_position_x,
            "logo_position_y": profile.logo_position_y,

            "footer_enabled": profile.footer_enabled,
            "footer_text": profile.footer_text,
            "footer_url": profile.footer_url,

            # ⭐ NEW
            "footer_height": profile.footer_height,
            "footer_width": profile.footer_width,
            "footer_position_x": profile.footer_position_x,
            "footer_position_y": profile.footer_position_y,

            "tone": profile.tone,
            "audience": profile.audience,
            "country_code": profile.country_code,
            "language": profile.language,
            "posts_per_week": profile.posts_per_week,
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }


def update_user_logo(user_id: int, logo_url: str):
    with SessionLocal() as db:
        profile = db.execute(
            select(UserProfile).where(
                UserProfile.user_id == user_id
            )
        ).scalar_one_or_none()

        if not profile:
            return None

        profile.logo_url = logo_url

        db.commit()
        db.refresh(profile)

        return {
            "id": profile.id,
            "user_id": profile.user_id,
            "logo_url": profile.logo_url,
        }


def update_user_footer(user_id: int, footer_url: str):
    with SessionLocal() as db:
        profile = db.execute(
            select(UserProfile).where(
                UserProfile.user_id == user_id
            )
        ).scalar_one_or_none()

        if not profile:
            return None

        profile.footer_url = footer_url
        profile.footer_enabled = True

        db.commit()
        db.refresh(profile)

        return {
            "id": profile.id,
            "user_id": profile.user_id,
            "footer_enabled": profile.footer_enabled,
            "footer_url": profile.footer_url,
        }


def update_user_overlay(
    user_id: int,
    overlay_text: str | None,
    overlay_position: str,
    overlay_text_size: int,
    overlay_color: str | None = None,        # ⭐ NEW
):
    with SessionLocal() as db:
        profile = db.execute(
            select(UserProfile).where(
                UserProfile.user_id == user_id
            )
        ).scalar_one_or_none()

        if not profile:
            return None

        profile.overlay_text = overlay_text
        profile.overlay_position = overlay_position
        profile.overlay_text_size = overlay_text_size

        # ⭐ NEW — update color if provided
        if overlay_color is not None:
            profile.overlay_color = overlay_color

        db.commit()
        db.refresh(profile)

        return {
            "id": profile.id,
            "user_id": profile.user_id,
            "overlay_text": profile.overlay_text,
            "overlay_position": profile.overlay_position,
            "overlay_text_size": profile.overlay_text_size,
            "overlay_color": profile.overlay_color,        # ⭐ NEW
        }


def get_superadmin():
    with SessionLocal() as db:
        user = db.execute(
            select(User).where(User.role == "superadmin")
        ).scalar_one_or_none()

        if not user:
            return None

        return {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "admin_id": user.admin_id,
            "invite_code": user.invite_code,
            "org_name": user.org_name,
            "personal_name": user.personal_name,
            "profile_image": user.profile_image,
            "address": user.address,
            "created_at": user.created_at,
        }


def save_password_reset_token(
    user_id: int,
    token_hash: str,
    expires_at: datetime,
) -> None:
    with SessionLocal() as db:
        db.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                password_reset_token_hash=token_hash,
                password_reset_expires_at=expires_at,
            )
        )
        db.commit()


def save_password_reset_approval_request(
    user_id: int,
    admin_id: int,
    token_hash: str,
    expires_at: datetime,
) -> None:
    with SessionLocal() as db:
        db.execute(
            update(User)
            .where(User.id == user_id)
            .values(
                password_reset_token_hash=None,
                password_reset_expires_at=None,
                password_reset_approval_token_hash=token_hash,
                password_reset_approval_expires_at=expires_at,
                password_reset_approval_admin_id=admin_id,
            )
        )
        db.commit()


def approve_password_reset_request(
    approval_token_hash: str,
    reset_token_hash: str,
    reset_expires_at: datetime,
) -> str | None:
    now = datetime.now(timezone.utc)
    superadmin = aliased(User)
    with SessionLocal() as db:
        result = db.execute(
            update(User)
            .where(
                User.password_reset_approval_token_hash == approval_token_hash,
                User.password_reset_approval_expires_at > now,
                or_(
                    and_(
                        User.role == "user",
                        User.password_reset_approval_admin_id == User.admin_id,
                    ),
                    and_(
                        User.role == "admin",
                        User.password_reset_approval_admin_id
                        == select(superadmin.id)
                        .where(superadmin.role == "superadmin")
                        .scalar_subquery(),
                    ),
                ),
            )
            .values(
                password_reset_approval_token_hash=None,
                password_reset_approval_expires_at=None,
                password_reset_approval_admin_id=None,
                password_reset_token_hash=reset_token_hash,
                password_reset_expires_at=reset_expires_at,
            )
            .returning(User.email)
        )
        email = result.scalar_one_or_none()
        db.commit()
        return email


def approve_temporary_password_request(
    approval_token_hash: str,
    password_hash: str,
    temporary_password_expires_at: datetime,
) -> str | None:
    """Consume an approver's request and replace the account with a fresh temporary password."""
    now = datetime.now(timezone.utc)
    superadmin = aliased(User)
    with SessionLocal() as db:
        result = db.execute(
            update(User)
            .where(
                User.password_reset_approval_token_hash == approval_token_hash,
                User.password_reset_approval_expires_at > now,
                or_(
                    and_(User.role == "user", User.password_reset_approval_admin_id == User.admin_id),
                    and_(
                        User.role == "admin",
                        User.password_reset_approval_admin_id
                        == select(superadmin.id).where(superadmin.role == "superadmin").scalar_subquery(),
                    ),
                ),
            )
            .values(
                password_hash=password_hash,
                must_change_password=True,
                temporary_password_expires_at=temporary_password_expires_at,
                onboarding_otp_hash=None,
                onboarding_otp_expires_at=None,
                onboarding_token_hash=None,
                onboarding_token_expires_at=None,
                password_reset_approval_token_hash=None,
                password_reset_approval_expires_at=None,
                password_reset_approval_admin_id=None,
                password_reset_token_hash=None,
                password_reset_expires_at=None,
                auth_version=User.auth_version + 1,
            )
            .returning(User.email)
        )
        email = result.scalar_one_or_none()
        db.commit()
        return email


def reject_password_reset_request(approval_token_hash: str) -> bool:
    now = datetime.now(timezone.utc)
    superadmin = aliased(User)
    with SessionLocal() as db:
        result = db.execute(
            update(User)
            .where(
                User.password_reset_approval_token_hash == approval_token_hash,
                User.password_reset_approval_expires_at > now,
                or_(
                    and_(
                        User.role == "user",
                        User.password_reset_approval_admin_id == User.admin_id,
                    ),
                    and_(
                        User.role == "admin",
                        User.password_reset_approval_admin_id
                        == select(superadmin.id)
                        .where(superadmin.role == "superadmin")
                        .scalar_subquery(),
                    ),
                ),
            )
            .values(
                password_reset_approval_token_hash=None,
                password_reset_approval_expires_at=None,
                password_reset_approval_admin_id=None,
            )
            .returning(User.id)
        )
        rejected = result.scalar_one_or_none() is not None
        db.commit()
        return rejected


def reset_user_password(token_hash: str, password_hash: str) -> bool:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        result = db.execute(
            update(User)
            .where(
                User.password_reset_token_hash == token_hash,
                User.password_reset_expires_at > now,
            )
            .values(
                password_hash=password_hash,
                password_reset_token_hash=None,
                password_reset_expires_at=None,
            )
            .returning(User.id)
        )
        updated_user_id = result.scalar_one_or_none()
        db.commit()
        return updated_user_id is not None


def get_password_reset_target(token_hash: str) -> dict | None:
    with SessionLocal() as db:
        user = db.execute(select(User).where(
            User.password_reset_token_hash == token_hash,
            User.password_reset_expires_at > datetime.now(timezone.utc),
        )).scalar_one_or_none()
        return {"id": user.id, "email": user.email, "role": user.role} if user else None


def save_onboarding_otp(user_id: int, otp_hash: str, expires_at: datetime) -> bool:
    with SessionLocal() as db:
        result = db.execute(update(User).where(User.id == user_id).values(
            onboarding_otp_hash=otp_hash, onboarding_otp_expires_at=expires_at,
            onboarding_token_hash=None, onboarding_token_expires_at=None,
        ))
        db.commit()
        return result.rowcount == 1


def save_onboarding_otp_if_resend_allowed(
    user_id: int, otp_hash: str, expires_at: datetime, resend_before: datetime,
) -> bool:
    """Replace an onboarding code only when its 120-second resend cooldown has elapsed."""
    with SessionLocal() as db:
        result = db.execute(update(User).where(
            User.id == user_id,
            User.must_change_password.is_(True),
            User.onboarding_otp_hash.is_not(None),
            User.onboarding_otp_expires_at <= resend_before,
        ).values(
            onboarding_otp_hash=otp_hash,
            onboarding_otp_expires_at=expires_at,
            onboarding_token_hash=None,
            onboarding_token_expires_at=None,
        ))
        db.commit()
        return result.rowcount == 1


def verify_onboarding_otp(user_id: int, otp_hash: str, token_hash: str, expires_at: datetime) -> bool:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        result = db.execute(update(User).where(
            User.id == user_id, User.must_change_password.is_(True),
            User.onboarding_otp_hash == otp_hash, User.onboarding_otp_expires_at > now,
        ).values(onboarding_otp_hash=None, onboarding_otp_expires_at=None,
                 onboarding_token_hash=token_hash, onboarding_token_expires_at=expires_at))
        db.commit()
        return result.rowcount == 1


def complete_onboarding_by_token(token_hash: str, password_hash: str) -> bool:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        result = db.execute(update(User).where(
            User.must_change_password.is_(True), User.onboarding_token_hash == token_hash,
            User.onboarding_token_expires_at > now,
        ).values(password_hash=password_hash, must_change_password=False,
                 temporary_password_expires_at=None,
                 onboarding_token_hash=None, onboarding_token_expires_at=None,
                 auth_version=User.auth_version + 1))
        db.commit()
        return result.rowcount == 1
