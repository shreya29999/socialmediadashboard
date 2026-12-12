from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import User, UserProfile
from app.db.session import SessionLocal


def create_user(
    email: str,
    password_hash: str,
    role: str = "user",
    admin_id: int | None = None,
    invite_code: str | None = None,
    org_name: str | None = None,
    address: str | None = None,
    timezone: str = "UTC",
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
            admin_id=admin_id,
            invite_code=invite_code,
            timezone=timezone,
            org_name=org_name,
            address=address,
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
            "admin_id": user.admin_id,
            "invite_code": user.invite_code,
            "timezone": user.timezone,
            "org_name": user.org_name,
            "address": user.address,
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
            "invite_code": user.invite_code,
            "last_login_at": user.last_login_at,
            "created_at": user.created_at,
            "org_name": user.org_name,
            "address": user.address,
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
            "invite_code": user.invite_code,
            "last_login_at": user.last_login_at,
            "created_at": user.created_at,
        }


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
