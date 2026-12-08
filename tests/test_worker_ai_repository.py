from datetime import datetime, timezone


def test_generate_ai_posts_task_uses_repository_for_duplicate_and_creation(monkeypatch):
    from app.workers import tasks

    calls = {}
    post_data = {
        "content_text": "A useful update",
        "media_url": None,
        "platforms": ["linkedin"],
        "scheduled_at": datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc),
        "trigger_type": "event",
        "trigger_name": "Launch day",
    }

    monkeypatch.setattr(
        tasks,
        "run_recommendation_pipeline_sync",
        lambda user_id: [post_data],
    )
    monkeypatch.setattr(tasks, "get_user_by_id", lambda user_id: {"id": user_id})
    monkeypatch.setattr(
        tasks,
        "has_ai_generated_post_for_trigger_today",
        lambda user_id, trigger_name: calls.setdefault("duplicate_check", (user_id, trigger_name)) and False,
    )

    def create_post(**kwargs):
        calls["create"] = kwargs
        return {"id": 91}

    monkeypatch.setattr(tasks, "create_ai_generated_post", create_post)

    tasks.generate_ai_posts_task.run(user_id=4)

    assert calls["duplicate_check"] == (4, "Launch day")
    assert calls["create"]["user_id"] == 4
    assert calls["create"]["content_text"] == "A useful update"


def test_generate_post_task_does_not_submit_generated_draft(monkeypatch, caplog):
    from app.workers import tasks

    caplog.set_level("INFO")
    calls = {}
    confirmation_calls = []

    async def generate_and_store(**kwargs):
        calls.update(kwargs)
        return {
            "post_id": 91,
            "status": "draft",
            "scheduled_at": None,
        }

    monkeypatch.setattr(
        tasks.PostService,
        "generate_and_store",
        staticmethod(generate_and_store),
    )
    monkeypatch.setattr(
        tasks.send_confirmation_task,
        "delay",
        lambda: confirmation_calls.append("confirmation"),
    )

    result = tasks.generate_post_task.run(
        user_id=4,
        title="Launch update",
        platforms=["linkedin"],
        creative_direction="Make it approachable and human.",
        regeneration_feedback="Make the opening more direct.",
        generate_image=False,
    )

    assert result["status"] == "draft"
    assert result["scheduled_at"] is None
    assert calls["creative_direction"] == "Make it approachable and human."
    assert calls["regeneration_feedback"] == "Make the opening more direct."
    assert confirmation_calls == []
    assert any(
        "creative_direction_provided=True" in record.message
        for record in caplog.records
    )