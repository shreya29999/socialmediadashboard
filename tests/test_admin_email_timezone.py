from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


UTC = timezone.utc
SCHEDULED_AT = datetime(2026, 12, 3, 9, 42, tzinfo=UTC)
IST_LABEL = "December 03, 2026 at 03:12 PM IST (09:42 AM UTC)"


def test_schedule_label_prioritizes_admin_timezone_and_includes_post_timezone():
    from app.core.utils import build_schedule_label

    assert build_schedule_label(
        SCHEDULED_AT,
        "Asia/Kolkata",
        "UTC",
        "Europe/London",
    ) == (
        "December 03, 2026 at 09:42 AM GMT (09:42 AM UTC) · "
        f"Post timezone: {IST_LABEL}"
    )
    assert build_schedule_label(
        SCHEDULED_AT,
        "Asia/Kolkata",
        "UTC",
        "UTC",
    ) == (
        "December 03, 2026 at 09:42 AM UTC (09:42 AM UTC) · "
        f"Post timezone: {IST_LABEL}"
    )
    assert build_schedule_label(
        SCHEDULED_AT,
        "Asia/Kolkata",
        "UTC",
        "Asia/Kolkata",
    ) == IST_LABEL
    assert build_schedule_label(
        SCHEDULED_AT,
        "Asia/Kolkata",
        "UTC",
        "invalid/timezone",
    ) == IST_LABEL


def test_schedule_label_falls_back_to_owner_timezone_then_utc():
    from app.core.utils import build_schedule_label

    assert build_schedule_label(
        SCHEDULED_AT,
        None,
        "Asia/Kolkata",
    ) == IST_LABEL
    assert build_schedule_label(
        SCHEDULED_AT,
        None,
        None,
    ) == "December 03, 2026 at 09:42 AM UTC (09:42 AM UTC)"
    assert build_schedule_label(
        SCHEDULED_AT,
        "invalid/timezone",
        "Asia/Kolkata",
    ) == "December 03, 2026 at 09:42 AM UTC (09:42 AM UTC)"


def test_confirmation_task_uses_post_timezone_for_admin_review(monkeypatch):
    from app.workers import tasks

    post = {
        "id": 41,
        "user_id": 7,
        "scheduled_at": SCHEDULED_AT,
        "timezone": "Asia/Kolkata",
        "confirmation_sent_at": None,
        "content_text": "Scheduled post",
        "platforms": ["linkedin"],
    }
    users = {
        7: {
            "id": 7,
            "email": "owner@example.com",
            "timezone": "UTC",
            "admin_id": 9,
        },
        9: {
            "id": 9,
            "email": "admin@example.com",
            "timezone": "Asia/Kolkata",
        },
    }
    admin_emails = []
    owner_emails = []

    monkeypatch.setattr(tasks, "FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setattr(tasks, "get_posts_due_for_confirmation", lambda: [post])
    monkeypatch.setattr(tasks, "get_user_by_id", lambda user_id: users.get(user_id))
    monkeypatch.setattr(tasks, "generate_confirmation_token", lambda: "token")
    monkeypatch.setattr(tasks, "hash_token", lambda token: "hashed-token")
    monkeypatch.setattr(tasks, "save_confirmation_token", lambda *args: True)
    monkeypatch.setattr(tasks, "create_approval_stage", lambda post_id: None)
    monkeypatch.setattr(tasks, "update_post_status", lambda *args: None)
    monkeypatch.setattr(tasks, "mark_confirmation_sent", lambda post_id: True)
    monkeypatch.setattr(
        tasks,
        "send_confirmation_email",
        lambda **kwargs: owner_emails.append(kwargs) or True,
    )
    monkeypatch.setattr(
        tasks,
        "send_admin_approval_email",
        lambda **kwargs: admin_emails.append(kwargs) or True,
    )
    monkeypatch.setattr(tasks, "create_notification", lambda **kwargs: None)

    tasks.send_confirmation_task.run()

    assert admin_emails[0]["scheduled_at"] == IST_LABEL
    assert owner_emails[0]["post_url"] == "http://localhost:5173/posts/41/edit"
    assert admin_emails[0]["post_url"] == "http://localhost:5173/posts/41"


@pytest.mark.parametrize("hr_status", ["approved", "rejected"])
def test_escalation_uses_post_timezone_for_admin_mail(monkeypatch, hr_status):
    from app.workers import tasks

    post = {
        "id": 41,
        "user_id": 7,
        "scheduled_at": SCHEDULED_AT,
        "timezone": "Asia/Kolkata",
        "content_text": "Scheduled post",
        "platforms": ["linkedin"],
    }
    users = {
        7: {
            "id": 7,
            "email": "owner@example.com",
            "timezone": "UTC",
            "admin_id": 9,
        },
        9: {
            "id": 9,
            "email": "admin@example.com",
            "timezone": "Asia/Kolkata",
        },
    }
    admin_emails = []

    monkeypatch.setattr(tasks, "FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setattr(tasks, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(tasks, "get_user_by_id", lambda user_id: users.get(user_id))
    monkeypatch.setattr(tasks, "generate_confirmation_token", lambda: "token")
    monkeypatch.setattr(tasks, "hash_token", lambda token: "hashed-token")
    monkeypatch.setattr(tasks, "save_admin_token", lambda *args: True)
    monkeypatch.setattr(tasks, "update_post_status", lambda *args: None)
    monkeypatch.setattr(
        tasks,
        "send_admin_approval_email",
        lambda **kwargs: admin_emails.append(kwargs) or True,
    )
    monkeypatch.setattr(
        tasks,
        "send_hr_decision_notify_email",
        lambda **kwargs: True,
    )
    monkeypatch.setattr(tasks, "create_notification", lambda **kwargs: None)

    tasks.escalate_to_admin(41, hr_status)

    assert admin_emails[0]["scheduled_at"] == IST_LABEL
    assert admin_emails[0]["post_url"] == "http://localhost:5173/posts/41"


def test_repost_admin_mail_uses_new_template_timezone(monkeypatch):
    from app.api.v1 import posts
    from app.schemas.posts import CreatePostRequest
    from app.services import email

    users = {
        7: {
            "id": 7,
            "email": "owner@example.com",
            "timezone": "UTC",
            "admin_id": 9,
        },
        9: {
            "id": 9,
            "email": "admin@example.com",
            "timezone": "Asia/Kolkata",
        },
    }
    admin_emails = []
    owner_emails = []
    monkeypatch.setattr(posts, "FRONTEND_URL", "http://localhost:5173")
    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "posted",
        },
    )
    monkeypatch.setattr(posts, "get_user_by_id", lambda user_id: users.get(user_id))
    monkeypatch.setattr(
        posts,
        "create_post_template",
        lambda **kwargs: {"id": 10, "timezone": kwargs["timezone"]},
    )
    monkeypatch.setattr(
        posts,
        "create_scheduled_post",
        lambda *args, **kwargs: {"id": 11},
    )
    monkeypatch.setattr(posts, "create_approval_stage", lambda post_id: None)
    monkeypatch.setattr(posts, "generate_confirmation_token", lambda: "token")
    monkeypatch.setattr(posts, "hash_token", lambda token: "hashed-token")
    monkeypatch.setattr(posts, "save_confirmation_token", lambda *args: True)
    monkeypatch.setattr(posts, "update_post_status", lambda *args: None)
    monkeypatch.setattr(
        posts,
        "send_confirmation_email",
        lambda **kwargs: owner_emails.append(kwargs) or True,
    )
    monkeypatch.setattr(posts, "create_notification", lambda **kwargs: None)
    monkeypatch.setattr(
        email,
        "send_admin_approval_email",
        lambda **kwargs: admin_emails.append(kwargs) or True,
    )

    response = posts.repost(
        5,
        CreatePostRequest(
            content_text="Repost",
            brand_id=3,
            social_account_ids=[4],
            platforms=["linkedin"],
            recurrence_type="ONE_TIME",
            interval_days=1,
            start_date="2026-12-03T15:12",
            timezone="Asia/Kolkata",
        ),
        {"user_id": 7},
    )

    assert response["new_post_id"] == 11
    assert admin_emails[0]["scheduled_at"] == IST_LABEL
    assert admin_emails[0]["post_url"] == "http://localhost:5173/posts/11"
    assert owner_emails[0]["post_url"] == "http://localhost:5173/posts/11/edit"


def test_real_admin_email_uses_local_label_in_subject_and_body(monkeypatch):
    from app.services import email

    delivered = []
    monkeypatch.setattr(
        email,
        "send_email",
        lambda **kwargs: delivered.append(kwargs) or True,
    )

    assert email.send_admin_approval_email(
        to_email="admin@example.com",
        post_content="Scheduled post",
        platforms=["linkedin"],
        scheduled_at=IST_LABEL,
        approve_url="https://example.com/approve",
        reject_url="https://example.com/reject",
        hr_status="approved",
    )

    assert len(delivered) == 1
    assert IST_LABEL in delivered[0]["subject"]
    assert IST_LABEL in delivered[0]["html_body"]
    old_utc_only_label = "December 03, 2026 at 09:42 AM UTC"
    assert old_utc_only_label not in delivered[0]["subject"]
    assert old_utc_only_label not in delivered[0]["html_body"]


def test_post_repository_get_post_includes_template_timezone(monkeypatch):
    from app.db.models import PostTemplate, ScheduledPost
    from app.repositories import post_repository

    scheduled_post = SimpleNamespace(
        id=11,
        template_id=10,
        status="posted",
        scheduled_at=SCHEDULED_AT,
        confirmation_sent_at=None,
        created_at=None,
        confirmation_token=None,
        superadmin_token=None,
        token_used=False,
        superadmin_token_used=False,
        approved_at=None,
        rejection_reason=None,
        ai_generated=False,
        trigger_type=None,
        trigger_name=None,
        reposted_from_id=None,
    )
    template = SimpleNamespace(
        user_id=7,
        content_text="Scheduled post",
        media_url=None,
        platforms=["linkedin"],
        timezone="Asia/Kolkata",
    )

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, record_id):
            if model is ScheduledPost:
                return scheduled_post
            if model is PostTemplate:
                return template
            raise AssertionError(f"Unexpected model: {model}")

    monkeypatch.setattr(
        post_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    assert post_repository.get_post_by_id(11)["timezone"] == "Asia/Kolkata"
