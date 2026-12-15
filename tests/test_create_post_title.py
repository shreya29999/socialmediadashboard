from datetime import datetime, timezone


def test_create_post_stores_and_returns_optional_title(monkeypatch):
    from app.api.v1 import posts
    from app.schemas.posts import CreatePostRequest

    template_data = {}
    monkeypatch.setattr(
        posts,
        "get_brand_by_id",
        lambda user_id, brand_id: {"id": brand_id},
    )
    monkeypatch.setattr(
        posts,
        "get_brand_social_account_by_id",
        lambda account_id, user_id, brand_id: {
            "id": account_id,
            "platform": "facebook",
        },
    )
    monkeypatch.setattr(
        posts,
        "create_post_template",
        lambda **kwargs: template_data.update(kwargs) or {"id": 25},
    )
    monkeypatch.setattr(
        posts,
        "calc_dates",
        lambda **kwargs: [
            datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
        ],
    )
    monkeypatch.setattr(
        posts,
        "create_scheduled_post",
        lambda template_id, scheduled_at: {"id": 31},
    )
    monkeypatch.setattr(posts, "create_post_targets", lambda **kwargs: None)
    monkeypatch.setattr(posts.send_confirmation_task, "delay", lambda: None)

    request = CreatePostRequest(
        title="December launch",
        content_text="A new product is here",
        brand_id=3,
        social_account_ids=[8],
        platforms=["facebook"],
        start_date="2026-12-10T10:00:00",
        timezone="UTC",
    )
    response = posts.create_post(
        request,
        current_user={"user_id": 7},
    )

    assert template_data["generation_title"] == "December launch"
    assert template_data["brand_id"] == 3
    assert response["title"] == "December launch"
    assert response["template_id"] == 25
