from datetime import datetime, timezone


def test_unfiltered_posts_list_includes_all_statuses(monkeypatch):
    from app.api.v1 import posts

    all_posts = [
        {"id": 1, "status": "draft", "scheduled_at": None},
        {
            "id": 2,
            "status": "posted",
            "scheduled_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        },
        {"id": 3, "status": "legacy_status", "scheduled_at": None},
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
    assert response == {"posts": all_posts, "total": 3}
    assert all({"id", "status", "scheduled_at"} <= post.keys() for post in response["posts"])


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
