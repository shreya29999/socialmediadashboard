from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.repositories.worker_repository import is_approval_expired


UTC = timezone.utc


def test_hr_expiry_window_starts_at_confirmation_request():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    scheduled_at = now - timedelta(hours=2)
    confirmation_sent_at = now - timedelta(minutes=5)

    expired = is_approval_expired(
        "awaiting_hr_approval",
        scheduled_at,
        confirmation_sent_at,
        None,
        None,
        now,
        30,
    )

    assert expired is False


def test_hr_approval_expires_after_confirmation_grace_period():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    scheduled_at = now - timedelta(hours=2)
    confirmation_sent_at = now - timedelta(minutes=31)

    assert is_approval_expired(
        "awaiting_hr_approval",
        scheduled_at,
        confirmation_sent_at,
        None,
        None,
        now,
        30,
    )


def test_future_scheduled_time_extends_hr_approval_window():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    scheduled_at = now + timedelta(minutes=10)

    assert is_approval_expired(
        "awaiting_hr_approval",
        scheduled_at,
        now,
        None,
        None,
        scheduled_at + timedelta(minutes=30),
        30,
    ) is False
    assert is_approval_expired(
        "awaiting_hr_approval",
        scheduled_at,
        now,
        None,
        None,
        scheduled_at + timedelta(minutes=31),
        30,
    )


def test_admin_approval_window_starts_when_admin_is_requested():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    scheduled_at = now - timedelta(hours=2)
    admin_requested_at = now - timedelta(minutes=5)

    assert is_approval_expired(
        "awaiting_admin_approval",
        scheduled_at,
        None,
        None,
        admin_requested_at,
        now,
        30,
    ) is False
    assert is_approval_expired(
        "awaiting_admin_approval",
        scheduled_at,
        None,
        None,
        admin_requested_at,
        admin_requested_at + timedelta(minutes=31),
        30,
    )


def test_old_admin_rows_fall_back_to_scheduled_time():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)

    assert is_approval_expired(
        "awaiting_admin_approval",
        now - timedelta(minutes=31),
        None,
        None,
        None,
        now,
        30,
    )


@pytest.mark.parametrize("status", ["approved", "posted", "scheduled"])
def test_nonapproval_statuses_never_expire(status):
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)

    assert is_approval_expired(
        status,
        now - timedelta(days=2),
        now - timedelta(days=2),
        now - timedelta(days=2),
        now - timedelta(days=2),
        now,
        30,
    ) is False


def test_custom_grace_minutes_are_respected():
    now = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    confirmation_sent_at = now - timedelta(minutes=20)
    scheduled_at = now - timedelta(hours=1)

    args = (
        "awaiting_hr_approval",
        scheduled_at,
        confirmation_sent_at,
        None,
        None,
        now,
    )
    assert is_approval_expired(*args, grace_minutes=15)
    assert is_approval_expired(*args, grace_minutes=45) is False


def test_expiry_query_uses_stage_created_at_and_returns_posts(monkeypatch):
    from app.repositories import worker_repository

    now = datetime.now(UTC)
    expired_post = SimpleNamespace(
        id=1,
        status="awaiting_hr_approval",
        scheduled_at=now - timedelta(hours=2),
        confirmation_sent_at=now - timedelta(minutes=31),
        admin_requested_at=None,
    )
    recent_post = SimpleNamespace(
        id=2,
        status="awaiting_hr_approval",
        scheduled_at=now - timedelta(hours=2),
        confirmation_sent_at=now - timedelta(minutes=5),
        admin_requested_at=None,
    )

    class FakeResult:
        def all(self):
            return [
                (expired_post, None),
                (recent_post, now - timedelta(hours=2)),
            ]

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            assert "LEFT OUTER JOIN" in str(statement.compile()).upper()
            return FakeResult()

    monkeypatch.setattr(worker_repository, "APPROVAL_GRACE_MINUTES", 30)
    monkeypatch.setattr(
        worker_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    assert worker_repository.get_expired_awaiting_posts() == [expired_post]


def test_save_admin_token_records_request_time(monkeypatch):
    from app.repositories import worker_repository

    post = SimpleNamespace(
        superadmin_token=None,
        superadmin_token_used=True,
        admin_requested_at=None,
    )

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, post_id):
            return post

        def commit(self):
            pass

    monkeypatch.setattr(
        worker_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    assert worker_repository.save_admin_token(1, "token")
    assert post.superadmin_token == "token"
    assert post.superadmin_token_used is False
    assert post.admin_requested_at.tzinfo == UTC


def test_resubmission_clears_admin_request_time(monkeypatch):
    from app.db.models import PostTemplate, ScheduledPost
    from app.repositories import post_repository

    post = SimpleNamespace(
        id=1,
        template_id=10,
        status="awaiting_admin_approval",
        scheduled_at=datetime.now(UTC),
        confirmation_token="old-confirmation-token",
        confirmation_sent_at=datetime.now(UTC),
        admin_requested_at=datetime.now(UTC),
        token_used=True,
    )
    template = SimpleNamespace()

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, record_id):
            if model is ScheduledPost:
                return post
            if model is PostTemplate:
                return template
            raise AssertionError(f"Unexpected model: {model}")

        def commit(self):
            pass

    monkeypatch.setattr(
        post_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    post_repository.update_post(1, clear_confirmation=True)

    assert post.confirmation_token is None
    assert post.confirmation_sent_at is None
    assert post.admin_requested_at is None
    assert post.token_used is False
