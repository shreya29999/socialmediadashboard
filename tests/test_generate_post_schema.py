from app.schemas.posts import GeneratePostRequest


def test_generate_post_request_allows_omitted_schedule():
    request = GeneratePostRequest(
        title="Machine learning",
        platforms=["linkedin"],
    )

    assert request.scheduled_at is None
    assert request.creative_direction is None
    assert request.regeneration_feedback is None


def test_generate_post_request_allows_regeneration_with_only_post_id():
    request = GeneratePostRequest(post_id=63)

    assert request.title is None
    assert request.platforms is None


def test_admin_generates_ai_post_for_their_own_profile(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.api.v1 import posts

    queued = {}
    monkeypatch.setattr(
        posts.generate_post_task,
        "delay",
        lambda **kwargs: queued.update(kwargs) or SimpleNamespace(id="task-admin"),
    )

    response = asyncio.run(
        posts.generate_ai_post(
            GeneratePostRequest(
                title="A new campaign",
                platforms=["linkedin"],
            ),
            current_user={"user_id": 12, "role": "admin"},
        )
    )

    assert queued["user_id"] == 12
    assert response["task_id"] == "task-admin"


def test_regeneration_uses_saved_title_and_platforms(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "draft",
            "regeneration_count": 0,
            "generation_title": "Original campaign title",
            "platforms": ["linkedin"],
        },
    )
    queued = {}

    def fake_delay(**kwargs):
        queued.update(kwargs)
        return SimpleNamespace(id="task-1")

    monkeypatch.setattr(posts.generate_post_task, "delay", fake_delay)

    asyncio.run(
        posts.generate_ai_post(
            GeneratePostRequest(
                post_id=63,
                title="An edited caption, not the original title",
                platforms=["instagram"],
                creative_direction="Make AI approachable for curious professionals.",
            ),
            current_user={"user_id": 7},
        )
    )

    assert queued["title"] == "Original campaign title"
    assert queued["platforms"] == ["linkedin"]
    assert queued["existing_post_id"] == 63
    assert queued["creative_direction"] == (
        "Make AI approachable for curious professionals."
    )
    assert queued["regeneration_feedback"] is None


def test_second_regeneration_requires_nonempty_feedback(monkeypatch):
    import asyncio

    import pytest
    from fastapi import HTTPException

    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "draft",
            "regeneration_count": 1,
            "generation_title": "Original campaign title",
            "platforms": ["linkedin"],
        },
    )
    monkeypatch.setattr(
        posts.generate_post_task,
        "delay",
        lambda **kwargs: pytest.fail("A feedback-free regeneration was queued"),
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            posts.generate_ai_post(
                GeneratePostRequest(post_id=63, regeneration_feedback="  "),
                current_user={"user_id": 7},
            )
        )

    assert error.value.status_code == 422
    assert "feedback" in error.value.detail.lower()


def test_second_regeneration_passes_trimmed_feedback_to_generation_task(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "draft",
            "regeneration_count": 1,
            "generation_title": "Original campaign title",
            "platforms": ["linkedin"],
        },
    )
    queued = {}
    monkeypatch.setattr(
        posts.generate_post_task,
        "delay",
        lambda **kwargs: queued.update(kwargs) or SimpleNamespace(id="task-2"),
    )

    asyncio.run(
        posts.generate_ai_post(
            GeneratePostRequest(
                post_id=63,
                regeneration_feedback="  Make the opening more specific.  ",
            ),
            current_user={"user_id": 7},
        )
    )

    assert queued["regeneration_feedback"] == "Make the opening more specific."
    assert queued["title"] == "Original campaign title"
    assert queued["platforms"] == ["linkedin"]


def test_regeneration_explains_when_legacy_draft_has_no_saved_title(monkeypatch):
    import asyncio

    import pytest
    from fastapi import HTTPException

    from app.api.v1 import posts

    monkeypatch.setattr(
        posts,
        "get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 7,
            "status": "draft",
            "generation_title": None,
            "platforms": ["linkedin"],
        },
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            posts.generate_ai_post(
                GeneratePostRequest(post_id=63),
                current_user={"user_id": 7},
            )
        )

    assert error.value.status_code == 400
    assert "original generation title" in error.value.detail.lower()
