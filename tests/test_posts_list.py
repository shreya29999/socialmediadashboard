from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


def test_unfiltered_posts_list_includes_all_statuses(monkeypatch):
    from app.api.v1 import posts

    all_posts = [
        {
            "id": 1,
            "status": "draft",
            "scheduled_at": None,
            "created_at": datetime(2026, 11, 30, 9, 15, 0),
        },
        {
            "id": 2,
            "status": "posted",
            "scheduled_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "created_at": datetime(2026, 11, 29, 13, 30, 0, tzinfo=timezone.utc),
        },
        {
            "id": 3,
            "status": "legacy_status",
            "scheduled_at": None,
            "created_at": datetime(2026, 11, 28, 8, 0, 0),
        },
    ]
    calls = []

    monkeypatch.setattr(posts, "get_actor_user", lambda current_user: None)
    monkeypatch.setattr(
        posts,
        "get_posts_by_status",
        lambda user_id, status=None: calls.append((user_id, status)) or all_posts,
    )

    response = posts.list_posts(status=None, current_user={"user_id": 7})

    assert calls == [(7, None)]
    assert response["total"] == 3
    assert all({"id", "status", "scheduled_at"} <= post.keys() for post in response["posts"])
    assert [post["created_at"] for post in response["posts"]] == [
        "2026-11-30T09:15:00+00:00",
        "2026-11-29T13:30:00+00:00",
        "2026-11-28T08:00:00+00:00",
    ]


def test_published_filter_uses_posted_status(monkeypatch):
    from app.api.v1 import posts

    calls = []
    monkeypatch.setattr(posts, "get_actor_user", lambda current_user: None)
    monkeypatch.setattr(
        posts,
        "get_posts_by_status",
        lambda user_id, status=None: calls.append((user_id, status)) or [],
    )

    response = posts.list_posts(status="published", current_user={"user_id": 7})

    assert calls == [(7, "posted")]
    assert response == {"posts": [], "total": 0}


def test_unfiltered_admin_posts_list_uses_admin_scope(monkeypatch):
    from app.api.v1 import posts

    calls = []
    monkeypatch.setattr(
        posts,
        "get_actor_user",
        lambda current_user: {"id": 12, "role": "admin"},
    )
    monkeypatch.setattr(
        posts,
        "get_posts_by_status_for_admin",
        lambda admin_id, status=None: calls.append((admin_id, status)) or [],
    )

    response = posts.list_posts(status=None, current_user={"user_id": 7})

    assert calls == [(12, None)]
    assert response == {"posts": [], "total": 0}


@pytest.mark.parametrize(
    ("is_admin", "expected_user_id"),
    [(False, 7), (True, 12)],
)
def test_posts_list_returns_persisted_creation_timestamp(
    monkeypatch,
    is_admin,
    expected_user_id,
):
    from app.api.v1 import posts
    from app.repositories import post_repository

    created_at = datetime(2026, 11, 30, 9, 15, 0)
    scheduled_post = SimpleNamespace(
        id=1,
        template_id=2,
        status="scheduled",
        scheduled_at=datetime(2026, 12, 15, 10, 0, 0),
        created_at=created_at,
        ai_generated=False,
        trigger_type=None,
        trigger_name=None,
        reposted_from_id=None,
    )
    template = SimpleNamespace(
        user_id=expected_user_id,
        content_text="Post content",
        media_url=None,
        platforms=["linkedin"],
    )

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            return SimpleNamespace(
                scalars=lambda: SimpleNamespace(all=lambda: [scheduled_post])
            )

        def get(self, model, template_id):
            return template

    monkeypatch.setattr(
        post_repository,
        "SessionLocal",
        lambda: FakeSession(),
    )
    monkeypatch.setattr(
        posts,
        "get_actor_user",
        lambda current_user: (
            {"id": 12, "role": "admin"} if is_admin else None
        ),
    )

    response = posts.list_posts(
        status=None,
        current_user={"user_id": 7},
    )

    assert response["posts"][0]["created_at"] == "2026-11-30T09:15:00+00:00"
    assert response["posts"][0]["scheduled_at"] == "2026-12-15T10:00:00+00:00"
    assert response["posts"][0]["user_id"] == expected_user_id


def test_get_post_allows_assigned_admin_to_view_team_post(monkeypatch):
    from app.api.v1 import posts

    post = {
        "id": 41,
        "user_id": 7,
        "status": "awaiting_admin_approval",
        "timezone": "Asia/Kolkata",
    }
    monkeypatch.setattr(posts, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        posts,
        "can_access_resource",
        lambda resource_user_id, current_user: (
            resource_user_id == 7 and current_user["user_id"] == 12
        ),
    )

    response = posts.get_post(41, {"user_id": 12})

    assert response["id"] == 41
    assert "timezone" not in response


def test_get_post_keeps_unassigned_user_access_denied(monkeypatch):
    from fastapi import HTTPException

    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {"id": 41, "user_id": 7},
    )
    monkeypatch.setattr(posts, "can_access_resource", lambda *args: False)

    with pytest.raises(HTTPException) as error:
        posts.get_post(41, {"user_id": 99})

    assert error.value.status_code == 403
