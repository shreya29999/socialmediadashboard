from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo


def _create_request(start_date, timezone_name="UTC"):
    from app.schemas.posts import CreatePostRequest

    return CreatePostRequest(
        content_text="A scheduled post",
        brand_id=3,
        social_account_ids=[4],
        platforms=["linkedin"],
        recurrence_type="ONE_TIME",
        interval_days=1,
        start_date=start_date,
        timezone=timezone_name,
    )


def test_utc_datetime_type_stores_naive_utc_and_reads_aware_utc():
    from app.db.models import EventsCache, ScheduledPost, UTCDateTime

    utc_type = ScheduledPost.__table__.c.scheduled_at.type
    assert isinstance(utc_type, UTCDateTime)
    assert not isinstance(EventsCache.__table__.c.event_date.type, UTCDateTime)

    local_time = datetime(
        2026,
        12,
        5,
        18,
        30,
        tzinfo=ZoneInfo("Asia/Kolkata"),
    )
    stored = utc_type.process_bind_param(local_time, None)

    assert stored == datetime(2026, 12, 5, 13, 0)
    assert utc_type.process_result_value(stored, None) == datetime(
        2026,
        12,
        5,
        13,
        0,
        tzinfo=timezone.utc,
    )


def test_schedule_email_formatting_includes_local_timezone_and_utc():
    from app.core.utils import format_schedule_for_email

    utc_time = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)
    assert format_schedule_for_email(utc_time, "Asia/Kolkata") == (
        "December 05, 2026 at 06:30 PM IST (01:00 PM UTC)"
    )

    dst_time = datetime(2026, 7, 1, 13, 0, tzinfo=timezone.utc)
    assert format_schedule_for_email(dst_time, "America/New_York") == (
        "July 01, 2026 at 09:00 AM EDT (01:00 PM UTC)"
    )

    naive_utc = datetime(2026, 12, 5, 13, 0)
    assert format_schedule_for_email(naive_utc, None) == (
        "December 05, 2026 at 01:00 PM UTC (01:00 PM UTC)"
    )
    assert format_schedule_for_email(utc_time, "invalid/timezone") == (
        "December 05, 2026 at 01:00 PM UTC (01:00 PM UTC)"
    )


def test_create_schedule_stores_utc_and_returns_explicit_offset(monkeypatch):
    from app.api.v1 import posts

    monkeypatch.setattr(posts, "get_brand_by_id", lambda **kwargs: {"id": 3})
    monkeypatch.setattr(
        posts,
        "get_brand_social_account_by_id",
        lambda **kwargs: {"id": 4, "platform": "linkedin"},
    )
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {
            "id": user_id,
            "email": "owner@example.com",
            "timezone": "UTC",
            "admin_id": None,
        },
    )
    template_data = {}
    scheduled_values = []
    monkeypatch.setattr(
        posts,
        "create_post_template",
        lambda **kwargs: template_data.update(kwargs) or {"id": 10},
    )
    monkeypatch.setattr(
        posts,
        "calc_dates",
        lambda **kwargs: [kwargs["start_date"]],
    )
    monkeypatch.setattr(
        posts,
        "create_scheduled_post",
        lambda template_id, scheduled_at: (
            scheduled_values.append(scheduled_at) or {"id": 11}
        ),
    )
    monkeypatch.setattr(posts, "create_post_targets", lambda **kwargs: None)
    monkeypatch.setattr(
        posts,
        "send_confirmation_task",
        SimpleNamespace(delay=lambda: None),
    )

    response = posts.create_post(
        _create_request("2026-12-05T18:30", "Asia/Kolkata"),
        {"user_id": 7},
    )

    expected_utc = datetime(2026, 12, 5, 13, 0)
    assert template_data["start_date"] == expected_utc
    assert scheduled_values == [expected_utc]
    assert response["upcoming_posts"][0]["scheduled_at"] == (
        "2026-12-05T13:00:00+00:00"
    )


def test_submit_and_reschedule_preserve_template_timezone_and_utc_instant(
    monkeypatch,
):
    from app.api.v1 import posts
    from app.schemas.posts import SubmitPostRequest, UpdatePostRequest

    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {
            "id": user_id,
            "timezone": "Asia/Kolkata",
            "admin_id": None,
        },
    )
    monkeypatch.setattr(
        posts,
        "get_template_by_id",
        lambda template_id: {"timezone": "UTC"},
    )
    monkeypatch.setattr(
        posts,
        "send_confirmation_task",
        SimpleNamespace(delay=lambda: None),
    )

    post_state = {
        "id": 11,
        "user_id": 7,
        "template_id": 10,
        "status": "draft",
    }
    monkeypatch.setattr(posts, "get_post_by_id", lambda post_id: post_state)
    updates = []
    template_updates = []
    monkeypatch.setattr(
        posts,
        "update_post",
        lambda post_id, **kwargs: updates.append((post_id, kwargs)),
    )
    monkeypatch.setattr(
        posts,
        "update_post_template",
        lambda template_id, **kwargs: template_updates.append(
            (template_id, kwargs)
        ),
    )

    submit_response = posts.submit_draft_for_approval(
        11,
        SubmitPostRequest(
            scheduled_at=datetime(2026, 12, 5, 18, 30),
        ),
        {"user_id": 7},
    )
    assert updates[-1][1]["scheduled_at"] == datetime(2026, 12, 5, 13, 0)
    assert template_updates[-1][1]["timezone"] == "Asia/Kolkata"
    assert submit_response["scheduled_at"] == "2026-12-05T13:00:00+00:00"

    post_state["status"] = "scheduled"
    posts.edit_post(
        11,
        UpdatePostRequest(scheduled_at="2026-12-06T18:30"),
        {"user_id": 7},
    )
    assert updates[-1][1]["scheduled_at"] == datetime(2026, 12, 6, 13, 0)
    assert template_updates[-1][1]["timezone"] == "Asia/Kolkata"


def test_repost_keeps_utc_instant_and_uses_requested_timezone(monkeypatch):
    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "posted",
        },
    )
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {
            "id": user_id,
            "email": "owner@example.com",
            "timezone": "UTC",
            "admin_id": None,
        },
    )
    template = {}
    stored = {}
    sent = []
    monkeypatch.setattr(
        posts,
        "create_post_template",
        lambda **kwargs: template.update(kwargs) or {"id": 10},
    )
    monkeypatch.setattr(
        posts,
        "create_scheduled_post",
        lambda template_id, scheduled_at, reposted_from_id=None: (
            stored.update(
                template_id=template_id,
                scheduled_at=scheduled_at,
                reposted_from_id=reposted_from_id,
            )
            or {"id": 11}
        ),
    )
    monkeypatch.setattr(posts, "create_approval_stage", lambda post_id: None)
    monkeypatch.setattr(posts, "generate_confirmation_token", lambda: "token")
    monkeypatch.setattr(posts, "hash_token", lambda token: "hashed-token")
    monkeypatch.setattr(posts, "save_confirmation_token", lambda *args: True)
    monkeypatch.setattr(posts, "update_post_status", lambda *args: None)
    monkeypatch.setattr(
        posts,
        "send_confirmation_email",
        lambda **kwargs: sent.append(kwargs) or True,
    )
    monkeypatch.setattr(posts, "create_notification", lambda **kwargs: None)

    response = posts.repost(
        5,
        _create_request("2026-12-05T18:30", "Asia/Kolkata"),
        {"user_id": 7},
    )

    assert template["timezone"] == "Asia/Kolkata"
    assert stored["scheduled_at"] == datetime(2026, 12, 5, 13, 0)
    assert response["scheduled_at"] == "2026-12-05T13:00:00+00:00"
    assert sent[0]["scheduled_at"] == (
        "December 05, 2026 at 06:30 PM IST (01:00 PM UTC)"
    )


def test_publish_now_remains_exempt_from_schedule_lead_validation(monkeypatch):
    from app.api.v1 import posts

    calls = []
    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "scheduled",
            "reposted_from_id": None,
        },
    )
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {"id": user_id, "admin_id": None},
    )
    monkeypatch.setattr(posts, "approve_post", lambda post_id: True)
    monkeypatch.setattr(
        posts.publish_post_task,
        "delay",
        lambda post_id: calls.append(post_id),
    )

    response = posts.publish_now(11, {"user_id": 7})

    assert response["message"]
    assert calls == [11]


def test_calendar_groups_by_template_timezone_and_returns_utc(monkeypatch):
    from app.api.v1 import calendar

    monkeypatch.setattr(
        calendar,
        "get_posts_for_calendar",
        lambda user_id, start_date, end_date: [
            {
                "id": 7,
                "scheduled_at": datetime(
                    2026,
                    12,
                    5,
                    19,
                    30,
                    tzinfo=timezone.utc,
                ),
                "status": "scheduled",
                "content_text": "IST boundary post",
                "platforms": ["linkedin"],
                "timezone": "Asia/Kolkata",
                "user_timezone": "UTC",
            }
        ],
    )

    response = calendar.get_calendar("2026-12", {"user_id": 7})

    assert "2026-12-06" in response["calendar"]
    post = response["calendar"]["2026-12-06"][0]
    assert post["scheduled_at"] == "2026-12-05T19:30:00+00:00"


def test_confirmation_and_admin_review_emails_use_formatted_schedule(monkeypatch):
    from app.workers import tasks

    post = {
        "id": 41,
        "user_id": 7,
        "scheduled_at": datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc),
        "timezone": "Asia/Kolkata",
        "confirmation_sent_at": None,
        "content_text": "A scheduled post",
        "platforms": ["linkedin"],
    }
    users = {
        7: {"id": 7, "email": "owner@example.com", "admin_id": 9, "timezone": "UTC"},
        9: {"id": 9, "email": "admin@example.com", "timezone": "UTC"},
    }
    sent = []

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
        lambda **kwargs: sent.append(("owner", kwargs)) or True,
    )
    monkeypatch.setattr(
        tasks,
        "send_admin_approval_email",
        lambda **kwargs: sent.append(("admin", kwargs)) or True,
    )
    monkeypatch.setattr(tasks, "create_notification", lambda **kwargs: None)

    tasks.send_confirmation_task.run()

    owner_schedule = "December 05, 2026 at 06:30 PM IST (01:00 PM UTC)"
    admin_schedule = (
        "December 05, 2026 at 01:00 PM UTC (01:00 PM UTC) · "
        f"Post timezone: {owner_schedule}"
    )
    assert [entry[1]["scheduled_at"] for entry in sent] == [
        owner_schedule,
        admin_schedule,
    ]

    from app.services import email

    delivered = []
    monkeypatch.setattr(
        email,
        "send_email",
        lambda **kwargs: delivered.append(kwargs) or True,
    )
    email.send_confirmation_email(
        to_email="owner@example.com",
        post_content="A scheduled post",
        platforms=["linkedin"],
        scheduled_at=expected,
        approve_url="https://example.com/approve",
        reject_url="https://example.com/reject",
    )
    email.send_admin_approval_email(
        to_email="admin@example.com",
        post_content="A scheduled post",
        platforms=["linkedin"],
        scheduled_at=admin_schedule,
        approve_url="https://example.com/admin-approve",
        reject_url="https://example.com/admin-reject",
        hr_status="approved",
    )

    assert len(delivered) == 2
    assert all(
        schedule in mail["subject"] and schedule in mail["html_body"]
        for schedule, mail in zip(
            (owner_schedule, admin_schedule),
            delivered,
        )
    )


def test_publish_due_claim_prevents_duplicate_queueing(monkeypatch):
    from app.workers import tasks
    from threading import Lock
    from concurrent.futures import ThreadPoolExecutor

    state = {"status": "approved"}
    queued = []
    claim_lock = Lock()

    def claim(post_id):
        with claim_lock:
            if state["status"] != "approved":
                return False
            state["status"] = "posting"
            return True

    monkeypatch.setattr(
        tasks,
        "get_posts_ready_to_publish",
        lambda: [{"id": 99}],
    )
    monkeypatch.setattr(tasks, "claim_post_for_publish", claim)
    monkeypatch.setattr(tasks, "_record_posting_start", lambda post_id: None)
    monkeypatch.setattr(
        tasks.publish_post_task,
        "delay",
        lambda post_id: queued.append(post_id),
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(tasks.publish_due_posts_task.run)
            for _ in range(2)
        ]
        for future in futures:
            future.result()

    assert queued == [99]


def test_publish_worker_accepts_a_claimed_posting_status(monkeypatch):
    from app.workers import tasks

    post = {
        "id": 99,
        "user_id": 7,
        "status": "posting",
        "platforms": ["linkedin"],
        "content_text": "Scheduled post",
        "template_id": 5,
    }
    status_updates = []
    monkeypatch.setattr(tasks, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        tasks,
        "update_post_status",
        lambda post_id, status: status_updates.append(status),
    )
    monkeypatch.setattr(
        tasks,
        "get_targets_for_post",
        lambda post_id: [
            {"id": 1, "platform": "linkedin", "social_account_id": 2}
        ],
    )
    monkeypatch.setattr(tasks, "check_and_refresh_token", lambda *args: "token")
    monkeypatch.setattr(
        tasks,
        "_publish_to_linkedin",
        lambda *args: {"success": True},
    )
    monkeypatch.setattr(tasks, "update_target_status", lambda *args: None)
    monkeypatch.setattr(
        tasks,
        "get_user_by_id",
        lambda user_id: {"email": "owner@example.com"},
    )
    monkeypatch.setattr(tasks, "send_success_email", lambda **kwargs: True)
    monkeypatch.setattr(tasks, "create_notification", lambda **kwargs: None)
    monkeypatch.setattr(tasks, "_generate_next_occurrence", lambda post: None)
    monkeypatch.setattr(tasks, "_record_posting_start", lambda post_id: None)
    monkeypatch.setattr(tasks, "_clear_posting_start", lambda post_id: None)

    tasks.publish_post_task.run(99)

    assert status_updates == ["posting", "posted"]


def test_stuck_posting_cleanup_marks_failed_and_notifies(monkeypatch):
    from app.workers import tasks

    class FakeTracker:
        def __init__(self):
            self.removed = []

        def zrangebyscore(self, key, minimum, maximum):
            return ["99"]

        def zrem(self, key, post_id):
            self.removed.append(post_id)

    notified = []
    monkeypatch.setattr(tasks, "posting_tracker", FakeTracker())
    monkeypatch.setattr(tasks, "fail_post_if_posting", lambda post_id: True)
    monkeypatch.setattr(
        tasks,
        "get_post_by_id",
        lambda post_id: {
            "user_id": 7,
            "content_text": "Stuck post",
            "platforms": ["linkedin"],
        },
    )
    monkeypatch.setattr(
        tasks,
        "get_user_by_id",
        lambda user_id: {"email": "owner@example.com"},
    )
    monkeypatch.setattr(
        tasks,
        "send_failure_email",
        lambda **kwargs: notified.append(("email", kwargs)),
    )
    monkeypatch.setattr(
        tasks,
        "create_notification",
        lambda **kwargs: notified.append(("notification", kwargs)),
    )

    tasks._cleanup_stuck_postings()

    assert [kind for kind, _ in notified] == ["email", "notification"]
    assert tasks.posting_tracker.removed == ["99"]


def test_utc_serialization_for_post_timestamps(monkeypatch):
    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "scheduled_at": datetime(2026, 12, 5, 13, 0),
            "created_at": datetime(2026, 12, 1, 10, 0),
            "approved_at": datetime(2026, 12, 4, 11, 0),
            "timezone": "Asia/Kolkata",
        },
    )

    response = posts.get_post(11, {"user_id": 7})

    assert response["scheduled_at"].endswith("+00:00")
    assert response["created_at"].endswith("+00:00")
    assert response["approved_at"].endswith("+00:00")
    assert "timezone" not in response


def test_submit_draft_accepts_a_past_schedule(monkeypatch):
    from app.api.v1 import posts
    from app.schemas.posts import SubmitPostRequest

    scheduled_at = datetime.now(timezone.utc) - timedelta(days=1)
    post = {
        "id": 11,
        "user_id": 7,
        "template_id": 10,
        "status": "draft",
    }
    updates = []
    monkeypatch.setattr(posts, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        posts,
        "get_template_by_id",
        lambda template_id: {"timezone": "UTC"},
    )
    monkeypatch.setattr(
        posts,
        "update_post",
        lambda post_id, **kwargs: updates.append(kwargs),
    )
    monkeypatch.setattr(posts, "update_post_template", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        posts,
        "send_confirmation_task",
        SimpleNamespace(delay=lambda: None),
    )

    response = posts.submit_draft_for_approval(
        11,
        SubmitPostRequest(scheduled_at=scheduled_at, timezone="UTC"),
        {"user_id": 7},
    )

    assert updates[0]["scheduled_at"] == scheduled_at.replace(tzinfo=None)
    assert response["scheduled_at"] == scheduled_at.isoformat()


def test_due_post_query_uses_utc_now_for_scheduler_comparisons(monkeypatch):
    from app.repositories import worker_repository

    now = datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    class FakeResult:
        def all(self):
            return []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            assert now in statement.compile().params.values()
            return FakeResult()

    monkeypatch.setattr(worker_repository, "datetime", FrozenDateTime)
    monkeypatch.setattr(
        worker_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    assert worker_repository.get_posts_ready_to_publish() == []


def test_claim_post_for_publish_is_a_conditional_atomic_update(monkeypatch):
    from app.repositories import worker_repository

    state = {"status": "approved"}

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            assert "approved" in statement.compile().params.values()
            if state["status"] == "approved":
                state["status"] = "posting"
                return SimpleNamespace(rowcount=1)
            return SimpleNamespace(rowcount=0)

        def commit(self):
            pass

    monkeypatch.setattr(
        worker_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )

    assert worker_repository.claim_post_for_publish(99) is True
    assert worker_repository.claim_post_for_publish(99) is False
    assert state["status"] == "posting"

