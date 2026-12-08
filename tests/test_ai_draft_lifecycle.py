from datetime import datetime, timezone


def test_ai_generated_repository_record_is_an_unscheduled_draft(monkeypatch):
    from app.db.models import PostTemplate, ScheduledPost
    from app.repositories import post_repository

    class FakeSession:
        def __init__(self):
            self.added = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def add(self, record):
            self.added.append(record)

        def flush(self):
            for record in self.added:
                if isinstance(record, PostTemplate):
                    record.id = 41

        def commit(self):
            pass

        def refresh(self, record):
            if isinstance(record, ScheduledPost):
                record.id = 52

    session = FakeSession()
    monkeypatch.setattr(post_repository, "SessionLocal", lambda: session)

    created = post_repository.create_ai_generated_post(
        user_id=7,
        content_text="AI-generated caption",
        media_url=None,
        platforms=["linkedin"],
        scheduled_at=datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc),
        trigger_type="event",
        trigger_name="Launch",
        generation_title="Launch campaign",
    )

    saved_post = next(record for record in session.added if isinstance(record, ScheduledPost))
    saved_template = next(record for record in session.added if isinstance(record, PostTemplate))
    assert created["id"] == 52
    assert saved_template.generation_title == "Launch campaign"
    assert saved_post.status == "draft"
    assert saved_post.scheduled_at is None


def test_explicit_draft_submission_schedules_hr_approval(monkeypatch):
    from app.api.v1 import posts
    from app.schemas.posts import SubmitPostRequest

    scheduled_at = datetime(2026, 12, 5, 18, 0)
    calls = {}

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "template_id": 9,
            "user_id": 7,
            "status": "draft",
        },
    )
    monkeypatch.setattr(
        posts,
        "get_template_by_id",
        lambda template_id: {"id": template_id, "timezone": "UTC"},
    )
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {"id": user_id, "timezone": "Asia/Kolkata"},
    )
    monkeypatch.setattr(
        posts,
        "update_post",
        lambda post_id, **kwargs: calls.update(post_id=post_id, **kwargs),
    )
    monkeypatch.setattr(
        posts,
        "update_post_template",
        lambda template_id, **kwargs: calls.update(
            template_id=template_id,
            template=kwargs,
        ),
    )
    monkeypatch.setattr(
        posts.send_confirmation_task,
        "delay",
        lambda: calls.update(confirmation_queued=True),
    )

    response = posts.submit_draft_for_approval(
        post_id=52,
        req=SubmitPostRequest(scheduled_at=scheduled_at),
        current_user={"user_id": 7},
    )

    assert calls["status"] == "scheduled"
    assert calls["scheduled_at"] == datetime(2026, 12, 5, 12, 30)
    assert calls["template"] == {"timezone": "Asia/Kolkata"}
    assert calls["confirmation_queued"] is True
    assert response["status"] == "scheduled"
