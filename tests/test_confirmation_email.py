from datetime import datetime, timezone


def test_confirmation_email_formats_nested_platforms(monkeypatch):
    from app.services import email

    sent = {}

    def capture_email(to_email, subject, html_body):
        sent.update(
            to_email=to_email,
            subject=subject,
            html_body=html_body,
        )
        return True

    monkeypatch.setattr(email, "send_email", capture_email)

    result = email.send_confirmation_email(
        to_email="owner@example.com",
        post_content="A scheduled post",
        platforms=[["linkedin"]],
        scheduled_at="December 1, 2026 at 01:26 PM UTC",
        approve_url="https://example.com/approve",
        reject_url="https://example.com/reject",
    )

    assert result is True
    assert "LINKEDIN" in sent["html_body"]
    assert "['linkedin']" not in sent["html_body"]


def test_confirmation_task_retries_when_email_delivery_fails(monkeypatch):
    from app.workers import tasks

    post = {
        "id": 350,
        "user_id": 7,
        "confirmation_sent_at": None,
        "scheduled_at": datetime(2026, 12, 1, 13, 26, tzinfo=timezone.utc),
        "content_text": "A scheduled post",
        "platforms": [["linkedin"]],
    }
    status_updates = []
    sent_markers = []

    monkeypatch.setattr(tasks, "get_posts_due_for_confirmation", lambda: [post])
    monkeypatch.setattr(tasks, "get_user_by_id", lambda user_id: {"id": user_id, "email": "owner@example.com"})
    monkeypatch.setattr(tasks, "generate_confirmation_token", lambda: "token")
    monkeypatch.setattr(tasks, "hash_token", lambda token: f"hashed-{token}")
    monkeypatch.setattr(tasks, "save_confirmation_token", lambda post_id, token: True)
    monkeypatch.setattr(tasks, "create_approval_stage", lambda post_id: None)
    monkeypatch.setattr(
        tasks,
        "update_post_status",
        lambda post_id, status: status_updates.append((post_id, status)),
    )
    monkeypatch.setattr(tasks, "mark_confirmation_sent", lambda post_id: sent_markers.append(post_id))
    monkeypatch.setattr(tasks, "send_confirmation_email", lambda **kwargs: False)

    tasks.send_confirmation_task.run()

    assert status_updates == [(350, "awaiting_hr_approval"), (350, "scheduled")]
    assert sent_markers == []
