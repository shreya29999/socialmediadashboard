from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def test_hr_dashboard_approval_reuses_existing_escalation_flow(monkeypatch):
    from app.api.v1 import approvals

    calls = []
    post = {"id": 31, "user_id": 7, "status": "awaiting_hr_approval"}
    monkeypatch.setattr(approvals, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        approvals,
        "mark_token_used",
        lambda post_id: calls.append(("invalidate_email_token", post_id)),
    )
    monkeypatch.setattr(
        approvals,
        "update_hr_approval",
        lambda post_id, status, reason=None: calls.append(
            ("hr_decision", post_id, status, reason)
        ),
    )
    monkeypatch.setattr(
        approvals,
        "escalate_to_admin",
        lambda post_id, status, reason=None: calls.append(
            ("escalate", post_id, status, reason)
        ),
    )

    response = approvals.hr_approve_dashboard(
        31,
        current_user={"user_id": 7},
    )

    assert response["post_id"] == 31
    assert calls == [
        ("invalidate_email_token", 31),
        ("hr_decision", 31, "approved", None),
        ("escalate", 31, "approved", None),
    ]


def test_hr_dashboard_rejection_requires_reason_and_owns_post(monkeypatch):
    from app.api.v1 import approvals
    from app.schemas.auth import DashboardRejectRequest

    post = {"id": 31, "user_id": 7, "status": "awaiting_hr_approval"}
    monkeypatch.setattr(approvals, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(approvals, "mark_token_used", lambda post_id: True)
    decisions = []
    monkeypatch.setattr(
        approvals,
        "update_hr_approval",
        lambda post_id, status, reason=None: decisions.append((status, reason)),
    )
    monkeypatch.setattr(
        approvals,
        "escalate_to_admin",
        lambda post_id, status, reason=None: decisions.append((status, reason)),
    )

    response = approvals.hr_reject_dashboard(
        31,
        DashboardRejectRequest(reason="  Needs a factual correction.  "),
        current_user={"user_id": 7},
    )

    assert response["reason"] == "Needs a factual correction."
    assert decisions == [
        ("rejected", "Needs a factual correction."),
        ("rejected", "Needs a factual correction."),
    ]

    with pytest.raises(HTTPException) as unauthorized:
        approvals.hr_reject_dashboard(
            31,
            DashboardRejectRequest(reason="Not suitable."),
            current_user={"user_id": 8},
        )
    assert unauthorized.value.status_code == 403

    with pytest.raises(HTTPException) as blank_reason:
        approvals.hr_reject_dashboard(
            31,
            DashboardRejectRequest(reason=" "),
            current_user={"user_id": 7},
        )
    assert blank_reason.value.status_code == 422


def test_hr_pending_returns_authenticated_users_approval_queue(monkeypatch):
    from app.api.v1 import approvals

    pending = [{"id": 31, "ai_generated": True, "media_url": "image.jpg"}]
    calls = []
    monkeypatch.setattr(
        approvals,
        "get_posts_awaiting_hr_approval",
        lambda user_id: calls.append(user_id) or pending,
    )

    response = approvals.hr_get_pending({"user_id": 7})

    assert calls == [7]
    assert response == {"pending": pending, "count": 1}


def test_admin_pending_queue_includes_posts_waiting_for_hr_and_admin(monkeypatch):
    from app.api.v1 import admin

    pending = [
        {
            "id": 31,
            "status": "awaiting_hr_approval",
            "can_admin_decide": False,
            "ai_generated": True,
            "hr_rejection_reason": None,
        },
        {
            "id": 32,
            "status": "awaiting_admin_approval",
            "can_admin_decide": True,
            "ai_generated": False,
            "media_url": "upload.jpg",
        },
    ]
    monkeypatch.setattr(admin, "get_actor_user", lambda user: {"id": 9, "role": "admin"})
    monkeypatch.setattr(
        admin,
        "get_posts_awaiting_admin_approval",
        lambda admin_id: pending,
    )

    response = admin.admin_get_pending({"user_id": 9})

    assert response == {"pending": pending, "count": 2}


def test_approval_repository_lists_both_submission_sources_for_each_stage(
    monkeypatch,
):
    from app.repositories import approval_repository

    waiting_for_hr = SimpleNamespace(
        id=31,
        template_id=41,
        status="awaiting_hr_approval",
        scheduled_at=None,
        ai_generated=True,
        trigger_type="event",
        trigger_name="Launch",
    )
    waiting_for_admin = SimpleNamespace(
        id=32,
        template_id=42,
        status="awaiting_admin_approval",
        scheduled_at=None,
        ai_generated=False,
        trigger_type=None,
        trigger_name=None,
    )

    class FakeResult:
        def all(self):
            return [
                (waiting_for_hr, "AI caption", "generated.jpg", ["linkedin"], 7,
                 "owner@example.com", "Brand", "persona", "pending", None, "pending",
                 "AI launch"),
                (waiting_for_admin, "Uploaded caption", "upload.jpg", ["facebook"], 7,
                 "owner@example.com", "Brand", "persona", "approved", None, "pending",
                 "Uploaded campaign"),
            ]

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            params = statement.compile().params.values()
            status_values = [
                value
                for param in params
                for value in (param if isinstance(param, (list, tuple)) else [param])
            ]
            assert "awaiting_hr_approval" in status_values
            assert "awaiting_admin_approval" in status_values
            return FakeResult()

    monkeypatch.setattr(approval_repository, "SessionLocal", FakeSession)

    posts = approval_repository.get_posts_awaiting_admin_approval(admin_id=9)

    assert [post["can_admin_decide"] for post in posts] == [False, True]
    assert posts[0]["ai_generated"] is True
    assert posts[0]["title"] == "AI launch"
    assert posts[0]["media_url"] == "generated.jpg"
    assert posts[1]["ai_generated"] is False
    assert posts[1]["title"] == "Uploaded campaign"
    assert posts[1]["media_url"] == "upload.jpg"


def test_hr_approval_repository_scopes_queue_to_user_and_includes_generated_content(
    monkeypatch,
):
    from app.repositories import approval_repository

    scheduled_post = SimpleNamespace(
        id=31,
        template_id=41,
        status="awaiting_hr_approval",
        scheduled_at=None,
        ai_generated=True,
        trigger_type="event",
        trigger_name="Launch",
    )

    class FakeResult:
        def all(self):
            return [
                (
                    scheduled_post,
                    "Generated caption",
                    "generated.jpg",
                    ["linkedin"],
                    "pending",
                    "AI launch",
                )
            ]

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            params = list(statement.compile().params.values())
            assert 7 in params
            assert "awaiting_hr_approval" in params
            return FakeResult()

    monkeypatch.setattr(approval_repository, "SessionLocal", FakeSession)

    posts = approval_repository.get_posts_awaiting_hr_approval(user_id=7)

    assert posts[0]["user_id"] == 7
    assert posts[0]["ai_generated"] is True
    assert posts[0]["title"] == "AI launch"
    assert posts[0]["media_url"] == "generated.jpg"


def test_admin_dashboard_rejection_uses_required_reason(monkeypatch):
    from app.api.v1 import admin
    from app.schemas.auth import DashboardRejectRequest

    post = {"id": 32, "user_id": 7, "status": "awaiting_admin_approval"}
    rejected = []
    monkeypatch.setattr(admin, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(admin, "require_owning_admin", lambda post, user: None)
    monkeypatch.setattr(
        admin,
        "admin_final_reject",
        lambda post_id, reason: rejected.append((post_id, reason)),
    )

    response = admin.admin_reject_dashboard(
        32,
        DashboardRejectRequest(reason="  Missing approval. "),
        current_user={"user_id": 9},
    )

    assert rejected == [(32, "Missing approval.")]
    assert response["reason"] == "Missing approval."
