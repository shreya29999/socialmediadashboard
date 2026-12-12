from datetime import datetime
from types import SimpleNamespace


def test_get_post_by_id_returns_dict(monkeypatch):
    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, post_id):
            model_name = getattr(model, "__name__", "")

            if model_name == "ScheduledPost":
                return SimpleNamespace(
                    id=12,
                    template_id=5,
                    status="scheduled",
                    scheduled_at=datetime(2026, 1, 1, 12, 0, 0),
                    confirmation_sent_at=None,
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
                    regeneration_count=2,
                )

            if model_name == "PostTemplate":
                return SimpleNamespace(
                    id=5,
                    user_id=2,
                    content_text="Hello world",
                    media_url="https://example.com/image.png",
                    platforms=["facebook"],
                    timezone="Asia/Kolkata",
                )

            return None

    monkeypatch.setattr(
        "app.repositories.post_repository.SessionLocal",
        lambda: FakeSession(),
    )

    from app.repositories.post_repository import get_post_by_id

    post = get_post_by_id(12)

    assert post is not None
    assert post["id"] == 12
    assert post["template_id"] == 5
    assert post["user_id"] == 2
    assert post["status"] == "scheduled"
    assert post["content_text"] == "Hello world"
    assert post["media_url"] == "https://example.com/image.png"
    assert post["platforms"] == ["facebook"]
    assert post["timezone"] == "Asia/Kolkata"
    assert post["regeneration_count"] == 2


def test_update_post_increments_regeneration_count(monkeypatch):
    from app.repositories import post_repository

    scheduled_post = SimpleNamespace(
        id=12,
        template_id=5,
        status="draft",
        scheduled_at=None,
        regeneration_count=1,
    )
    template = SimpleNamespace(
        id=5,
        content_text="Previous draft",
        generation_title="Campaign",
        media_url=None,
        platforms=["linkedin"],
    )

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, item_id):
            return scheduled_post if item_id == 12 else template

        def commit(self):
            pass

    monkeypatch.setattr(post_repository, "SessionLocal", lambda: FakeSession())

    updated = post_repository.update_post(
        12,
        content_text="Improved draft",
        increment_regeneration_count=True,
    )

    assert scheduled_post.regeneration_count == 2
    assert template.content_text == "Improved draft"
    assert updated["regeneration_count"] == 2


def test_admin_post_listing_includes_posts_from_admin_profile(monkeypatch):
    from app.repositories import post_repository

    captured = {}

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            captured["sql"] = str(
                statement.compile(compile_kwargs={"literal_binds": True})
            )
            return SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [])
            )

    monkeypatch.setattr(post_repository, "SessionLocal", lambda: FakeSession())

    assert post_repository.get_posts_by_status_for_admin(12) == []
    assert "users.id = 12" in captured["sql"]
    assert "users.admin_id = 12" in captured["sql"]