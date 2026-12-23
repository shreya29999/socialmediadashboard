from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator
from app.db.base import Base
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or value.tzinfo is None or value.utcoffset() is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index(
            "uq_users_one_superadmin",
            "role",
            unique=True,
            postgresql_where=text("role = 'superadmin'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    timezone: Mapped[str] = mapped_column(String(100), default="UTC")
    role: Mapped[str] = mapped_column(String(20), default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    can_self_approve_posts: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auth_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    invite_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    personal_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    profile_image: Mapped[str | None] = mapped_column(String(500), nullable=True)
    org_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_reset_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_reset_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    password_reset_approval_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_reset_approval_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    password_reset_approval_admin_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    temporary_password_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    onboarding_otp_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onboarding_otp_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    onboarding_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    onboarding_token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    admin = relationship("User", remote_side="User.id", uselist=False)
    brand_memberships = relationship(
        "UserBrand",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class SocialAccount(Base):
    __tablename__ = "social_accounts"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "brand_id",
            "platform",
            "page_id",
            name="uq_social_accounts_user_brand_platform_page",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    brand_id: Mapped[int | None] = mapped_column(
        ForeignKey("brands.id", ondelete="CASCADE"),
        nullable=True,
    )

    platform: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    access_token: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    refresh_token: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    token_expires_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(),
        nullable=True,
    )

    page_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    account_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    account_email: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
    )


class Brand(Base):
    __tablename__ = "brands"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    name: Mapped[str] = mapped_column(
        String(150),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(150),
        unique=True,
        nullable=False,
        index=True,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    logo_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
    )

    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
        onupdate=utc_now,
    )

    memberships = relationship(
        "UserBrand",
        back_populates="brand",
        cascade="all, delete-orphan",
    )


class UserBrand(Base):
    __tablename__ = "user_brands"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    brand_id: Mapped[int] = mapped_column(
        ForeignKey("brands.id", ondelete="CASCADE"),
        nullable=False,
    )

    role: Mapped[str] = mapped_column(
        String(30),
        default="owner",
        nullable=False,
    )

    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
    )

    user = relationship(
        "User",
        back_populates="brand_memberships",
    )

    brand = relationship(
        "Brand",
        back_populates="memberships",
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "brand_id",
            name="uq_user_brand",
        ),
    )


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    __table_args__ = (
        Index("ix_activity_logs_created_at", "created_at"),
        Index("ix_activity_logs_actor_user_id", "actor_user_id"),
        Index("ix_activity_logs_subject_user_id", "subject_user_id"),
        Index("ix_activity_logs_brand_id", "brand_id"),
        Index("ix_activity_logs_post_id", "post_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    subject_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    brand_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    post_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class PostTemplate(Base):
    __tablename__ = "post_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id", ondelete="SET NULL"), nullable=True)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    generation_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    media_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    platforms: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False)
    recurrence_type: Mapped[str] = mapped_column(String(50), default="ONE_TIME")
    interval_days: Mapped[int] = mapped_column(Integer, default=1)
    start_date: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    end_date: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    max_occurrences: Mapped[int | None] = mapped_column(Integer, nullable=True)
    occurrence_count: Mapped[int] = mapped_column(Integer, default=0)
    timezone: Mapped[str] = mapped_column(String(100), default="UTC")
    status: Mapped[str] = mapped_column(String(50), default="active")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ScheduledPost(Base):
    __tablename__ = "scheduled_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("post_templates.id", ondelete="CASCADE"), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    confirmation_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    admin_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    confirmation_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    superadmin_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_used: Mapped[bool] = mapped_column(Boolean, default=False)
    superadmin_token_used: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(50), default="scheduled")
    regeneration_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_generated: Mapped[bool] = mapped_column(Boolean, default=False)
    trigger_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    trigger_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reposted_from_id: Mapped[int | None] = mapped_column(ForeignKey("scheduled_posts.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class PostTarget(Base):
    __tablename__ = "post_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    scheduled_post_id: Mapped[int] = mapped_column(ForeignKey("scheduled_posts.id", ondelete="CASCADE"), nullable=False)
    social_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    platform: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    published_url: Mapped[str | None] = mapped_column(Text, nullable=True)


class UserProfile(Base):
    __tablename__ = "user_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )

    # ⭐ Multi-select fields — use Text for unlimited length
    persona: Mapped[str | None] = mapped_column(Text, nullable=True)
    industry: Mapped[str | None] = mapped_column(Text, nullable=True)
    tone: Mapped[str | None] = mapped_column(Text, nullable=True)
    audience: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Single-value fields
    brand_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # ⭐ NEW — Logo size + position
    logo_size: Mapped[int | None] = mapped_column(
        Integer,
        default=60,
        nullable=True,
    )
    logo_position_x: Mapped[int | None] = mapped_column(
        Integer,
        default=4,
        nullable=True,
    )
    logo_position_y: Mapped[int | None] = mapped_column(
        Integer,
        default=4,
        nullable=True,
    )

    footer_enabled: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    footer_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    footer_text: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # ⭐ NEW — Footer size + position
    footer_height: Mapped[int | None] = mapped_column(
        Integer,
        default=60,
        nullable=True,
    )
    footer_width: Mapped[int | None] = mapped_column(
        Integer,
        default=100,
        nullable=True,
    )
    footer_position_x: Mapped[int | None] = mapped_column(
        Integer,
        default=0,
        nullable=True,
    )
    footer_position_y: Mapped[int | None] = mapped_column(
        Integer,
        default=0,
        nullable=True,
    )

    overlay_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    overlay_text_size: Mapped[int] = mapped_column(
        Integer,
        default=48,
        nullable=False,
    )
    overlay_position: Mapped[str] = mapped_column(
        String(50),
        default="bottom-center",
        nullable=False,
    )

    # ⭐ NEW — Overlay text color
    overlay_color: Mapped[str | None] = mapped_column(
        String(20),
        default="#ffffff",
        nullable=True,
    )

    country_code: Mapped[str | None] = mapped_column(String(5), nullable=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    posts_per_week: Mapped[int] = mapped_column(Integer, default=3)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        default=utc_now,
        onupdate=utc_now,
    )


class ProfileCategory(Base):
    __tablename__ = "profile_categories"
    __table_args__ = (
        Index(
            "uq_profile_categories_owner_type_name",
            "owner_user_id",
            "category_type",
            "normalized_name",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    owner_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category_type: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(80), nullable=False)
    parent_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("profile_categories.id", ondelete="CASCADE"), nullable=True
    )
    parent_category_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ProfileCategoryRequest(Base):
    __tablename__ = "profile_category_requests"
    __table_args__ = (
        Index("ix_profile_category_requests_admin_status", "admin_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    admin_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category_type: Mapped[str] = mapped_column(String(20), nullable=False)
    request_type: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(80), nullable=False)
    parent_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("profile_categories.id", ondelete="SET NULL"), nullable=True
    )
    parent_category_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    review_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_token_expires_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime(), nullable=True
    )
    reviewed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class EventsCache(Base):
    __tablename__ = "events_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    country_code: Mapped[str | None] = mapped_column(String(5), nullable=True)
    event_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    event_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    event_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrendsCache(Base):
    __tablename__ = "trends_cache"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    country_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(50), nullable=True)
    topic: Mapped[str | None] = mapped_column(Text, nullable=True)
    score: Mapped[float | None] = mapped_column(nullable=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class RagChatHistory(Base):
    __tablename__ = "rag_chat_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class PostApprovalStage(Base):
    __tablename__ = "post_approval_stages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    scheduled_post_id: Mapped[int] = mapped_column(ForeignKey("scheduled_posts.id", ondelete="CASCADE"), unique=True, nullable=False)
    hr_status: Mapped[str] = mapped_column(String(20), default="pending")
    hr_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    hr_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    superadmin_status: Mapped[str] = mapped_column(String(20), default="pending")
    superadmin_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    superadmin_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    admin_status: Mapped[str] = mapped_column(String(20), default="pending")
    admin_approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    admin_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    link: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("scheduled_posts.id", ondelete="SET NULL"), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AccountManagementAuditLog(Base):
    __tablename__ = "account_management_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_email: Mapped[str] = mapped_column(String(255), nullable=False)
    target_user_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    target_email: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    old_value: Mapped[str | None] = mapped_column(String(100), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
