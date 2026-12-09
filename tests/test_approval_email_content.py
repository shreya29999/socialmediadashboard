def _capture_sent_email(monkeypatch):
    from app.services import email

    sent = {}
    monkeypatch.setattr(
        email,
        "send_email",
        lambda to_email, subject, html_body: sent.update(
            to_email=to_email,
            subject=subject,
            html_body=html_body,
        )
        or True,
    )
    return email, sent


def test_hr_approval_email_uses_post_title_and_compact_dashboard_link(monkeypatch):
    email, sent = _capture_sent_email(monkeypatch)

    email.send_confirmation_email(
        to_email="owner@example.com",
        title="Spring campaign",
        post_content="Long post copy that should stay in the dashboard",
        platforms=["instagram"],
        scheduled_at="December 10 at 10:00 AM UTC",
        approve_url="https://example.com/approve",
        reject_url="https://example.com/reject",
        post_url="https://example.com/posts/42",
    )

    assert sent["subject"] == "Spring campaign"
    assert "Spring campaign" in sent["html_body"]
    assert "Long post copy" not in sent["html_body"]
    assert "December 10 at 10:00 AM UTC" in sent["html_body"]
    assert "https://example.com/posts/42" in sent["html_body"]
    assert "https://example.com/approve" in sent["html_body"]
    assert "https://example.com/reject" in sent["html_body"]


def test_admin_approval_email_uses_title_and_preserves_review_state(monkeypatch):
    email, sent = _capture_sent_email(monkeypatch)

    email.send_admin_approval_email(
        to_email="admin@example.com",
        title="Spring campaign",
        post_content="Long post copy that should stay in the dashboard",
        platforms=["linkedin"],
        scheduled_at="December 10 at 10:00 AM UTC",
        approve_url="",
        reject_url="",
        hr_status="pending",
        user_email="owner@example.com",
        post_url="https://example.com/posts/42",
        decision_ready=False,
    )

    assert sent["subject"] == "Spring campaign"
    assert "Long post copy" not in sent["html_body"]
    assert "Waiting for User review" in sent["html_body"]
    assert "https://example.com/posts/42" in sent["html_body"]


def test_hr_decision_email_uses_title_and_post_link(monkeypatch):
    email, sent = _capture_sent_email(monkeypatch)

    email.send_hr_decision_notify_email(
        to_email="owner@example.com",
        title="Spring campaign",
        post_content="Long post copy that should stay in the dashboard",
        hr_status="rejected",
        reason="Please adjust the wording.",
        post_url="https://example.com/posts/42",
    )

    assert sent["subject"] == "Spring campaign"
    assert "Long post copy" not in sent["html_body"]
    assert "Please adjust the wording." in sent["html_body"]
    assert "https://example.com/posts/42" in sent["html_body"]
