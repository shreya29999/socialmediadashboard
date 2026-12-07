from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def _configure_workflow(monkeypatch, admin_id=9):
    from app.api.v1 import approvals
    from app.workers import tasks

    state = {
        "id": 350,
        "user_id": 7,
        "status": "scheduled",
        "scheduled_at": datetime(2026, 12, 1, 13, 26, tzinfo=timezone.utc),
        "timezone": "Asia/Kolkata",
        "confirmation_sent_at": None,
        "confirmation_token": None,
        "token_used": False,
        "superadmin_token": None,
        "superadmin_token_used": False,
        "approved_at": None,
        "rejection_reason": None,
        "content_text": "A scheduled post",
        "platforms": ["linkedin"],
        "hr_status": "pending",
        "hr_reason": None,
        "admin_status": "pending",
    }
    emails = []
    notifications = []
    publish_calls = []
    confirmation_tokens = iter(("hr-token", "admin-token"))

    def post_data(post_id):
        if post_id != state["id"]:
            return None
        result = dict(state)
        result["admin_token"] = state["superadmin_token"]
        result["admin_token_used"] = state["superadmin_token_used"]
        return result

    def get_user(user_id):
        if user_id == state["user_id"]:
            return {
                "id": user_id,
                "email": "owner@example.com",
                "admin_id": admin_id,
            }
        if admin_id is not None and user_id == admin_id:
            return {"id": admin_id, "email": "admin@example.com"}
        return None

    monkeypatch.setattr(tasks, "get_posts_due_for_confirmation", lambda: [post_data(350)])
    monkeypatch.setattr(tasks, "claim_post_for_publish", lambda post_id: True)
    monkeypatch.setattr(tasks, "_record_posting_start", lambda post_id: None)
    monkeypatch.setattr(tasks, "_clear_posting_start", lambda post_id: None)
    monkeypatch.setattr(tasks, "get_post_by_id", post_data)
    monkeypatch.setattr(approvals, "get_post_by_id", post_data)
    monkeypatch.setattr(tasks, "get_user_by_id", get_user)
    monkeypatch.setattr(tasks, "generate_confirmation_token", lambda: next(confirmation_tokens))
    monkeypatch.setattr(tasks, "hash_token", lambda token: f"hashed-{token}")
    monkeypatch.setattr(
        tasks,
        "save_confirmation_token",
        lambda post_id, token: state.update(
            confirmation_token=token,
            token_used=False,
        )
        is None,
    )
    monkeypatch.setattr(tasks, "create_approval_stage", lambda post_id: None)

    def update_status(post_id, status):
        state["status"] = status

    monkeypatch.setattr(tasks, "update_post_status", update_status)
    monkeypatch.setattr(
        tasks,
        "mark_confirmation_sent",
        lambda post_id: state.update(
            confirmation_sent_at=datetime.now(timezone.utc)
        )
        is None,
    )

    def send_confirmation_email(**kwargs):
        emails.append(("user_confirmation", kwargs))
        return True

    def send_admin_email(**kwargs):
        emails.append(("admin_review", kwargs))
        return True

    monkeypatch.setattr(tasks, "send_confirmation_email", send_confirmation_email)
    monkeypatch.setattr(tasks, "send_admin_approval_email", send_admin_email)
    monkeypatch.setattr(
        tasks,
        "send_hr_decision_notify_email",
        lambda **kwargs: emails.append(("hr_decision", kwargs)) or True,
    )
    monkeypatch.setattr(
        tasks,
        "create_notification",
        lambda **kwargs: notifications.append(kwargs),
    )
    monkeypatch.setattr(
        tasks,
        "save_admin_token",
        lambda post_id, token: state.update(
            superadmin_token=token,
            superadmin_token_used=False,
        )
        is None,
    )
    monkeypatch.setattr(
        tasks,
        "approve_post",
        lambda post_id: state.update(
            status="approved",
            approved_at=datetime.now(timezone.utc),
        )
        is None,
    )
    monkeypatch.setattr(
        tasks,
        "reject_post",
        lambda post_id, reason: state.update(
            status="cancelled",
            rejection_reason=reason,
        )
        is None,
    )
    monkeypatch.setattr(
        tasks.publish_post_task,
        "delay",
        lambda post_id: publish_calls.append(post_id),
    )
    monkeypatch.setattr(
        tasks,
        "get_posts_due_for_confirmation",
        lambda: [post_data(state["id"])]
        if state["status"] == "scheduled" and state["confirmation_sent_at"] is None
        else [],
    )
    monkeypatch.setattr(
        approvals,
        "verify_confirmation_token",
        lambda token, hashed: hashed == f"hashed-{token}",
    )

    def mark_token_used(post_id):
        state["token_used"] = True
        return True

    monkeypatch.setattr(approvals, "mark_token_used", mark_token_used)

    def update_hr_approval(post_id, status, reason=None):
        state["hr_status"] = status
        state["hr_reason"] = reason
        return True

    monkeypatch.setattr(approvals, "update_hr_approval", update_hr_approval)

    return state, emails, notifications, publish_calls


def _install_due_posts_query(monkeypatch, state):
    from app.repositories import worker_repository

    post = SimpleNamespace(
        id=state["id"],
        template_id=45,
        scheduled_at=state["scheduled_at"].replace(tzinfo=None),
        confirmation_sent_at=state["confirmation_sent_at"],
        confirmation_token=state["confirmation_token"],
        superadmin_token=state["superadmin_token"],
        token_used=state["token_used"],
        superadmin_token_used=state["superadmin_token_used"],
        status=state["status"],
        approved_at=state["approved_at"],
        rejection_reason=state["rejection_reason"],
        ai_generated=False,
        trigger_type=None,
        trigger_name=None,
        reposted_from_id=None,
        created_at=datetime(2026, 1, 1),
    )
    template = SimpleNamespace(
        user_id=state["user_id"],
        content_text=state["content_text"],
        media_url=None,
        platforms=state["platforms"],
        status="active",
    )

    class FakeResult:
        def all(self):
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if state["status"] == "approved" and post.scheduled_at <= now:
                return [(post, template)]
            return []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            params = statement.compile().params
            assert "approved" in params.values()
            return FakeResult()

    monkeypatch.setattr(worker_repository, "SessionLocal", FakeSession)


def test_hr_approval_escalates_to_admin_and_admin_approval_releases_due_post(
    monkeypatch,
):
    from app.api.v1 import approvals
    from app.db.models import PostTemplate, ScheduledPost
    from app.repositories import approval_repository, worker_repository
    from app.workers import tasks

    state, emails, _, publish_calls = _configure_workflow(monkeypatch)
    tasks.send_confirmation_task.run()

    assert state["status"] == "awaiting_hr_approval"
    assert [kind for kind, _ in emails[:2]] == [
        "user_confirmation",
        "admin_review",
    ]
    assert emails[1][1]["decision_ready"] is False
    assert emails[1][1]["approve_url"] == ""
    assert emails[1][1]["reject_url"] == ""

    response = approvals.hr_approve(state["id"], token="hr-token")

    assert response["message"] == (
        "HR approved. Post is now waiting for admin final approval."
    )
    assert response["scheduled_at"] == "2026-12-01T13:26:00+00:00"
    assert state["status"] == "awaiting_admin_approval"
    assert state["hr_status"] == "approved"
    assert state["superadmin_token"] == "hashed-admin-token"
    final_admin_email = next(
        kwargs
        for kind, kwargs in reversed(emails)
        if kind == "admin_review" and kwargs.get("decision_ready", True)
    )
    assert final_admin_email["to_email"] == "admin@example.com"
    assert "token=admin-token" in final_admin_email["approve_url"]
    assert "token=admin-token" in final_admin_email["reject_url"]
    assert final_admin_email["scheduled_at"] == (
        "December 01, 2026 at 06:56 PM IST (01:26 PM UTC)"
    )
    assert publish_calls == []

    with pytest.raises(HTTPException) as reused_token:
        approvals.hr_approve(state["id"], token="hr-token")
    assert reused_token.value.detail == "Token already used"

    _install_due_posts_query(monkeypatch, state)
    assert worker_repository.get_posts_ready_to_publish() == []
    tasks.publish_due_posts_task.run()
    assert publish_calls == []

    approval_post = SimpleNamespace(
        status="awaiting_admin_approval",
        approved_at=None,
    )
    approval_stage = SimpleNamespace(
        admin_status="pending",
        admin_approved_at=None,
    )

    class StageResult:
        def scalar_one_or_none(self):
            return approval_stage

    class ApprovalSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            return StageResult()

        def get(self, model, post_id):
            assert model is ScheduledPost
            return approval_post

        def commit(self):
            pass

    monkeypatch.setattr(approval_repository, "SessionLocal", ApprovalSession)

    admin_response = approvals.admin_approve_email(
        state["id"],
        token="admin-token",
    )

    assert admin_response["post_id"] == state["id"]
    assert approval_post.status == "approved"
    assert approval_stage.admin_status == "approved"
    state["status"] = approval_post.status

    _install_due_posts_query(monkeypatch, state)
    due_posts = worker_repository.get_posts_ready_to_publish()
    assert [post["id"] for post in due_posts] == [state["id"]]
    tasks.publish_due_posts_task.run()
    assert publish_calls == [state["id"]]


def test_hr_approval_without_admin_waits_for_schedule_without_immediate_publish(
    monkeypatch,
):
    from app.api.v1 import approvals
    from app.workers import tasks

    state, _, _, publish_calls = _configure_workflow(monkeypatch, admin_id=None)
    tasks.send_confirmation_task.run()

    approvals.hr_approve(state["id"], token="hr-token")

    assert state["status"] == "approved"
    assert publish_calls == []


def test_hr_rejection_with_admin_is_escalated_for_final_decision(monkeypatch):
    from app.api.v1 import approvals
    from app.schemas.auth import RejectRequest
    from app.workers import tasks

    state, emails, _, _ = _configure_workflow(monkeypatch)
    tasks.send_confirmation_task.run()

    approvals.hr_reject(
        state["id"],
        RejectRequest(token="hr-token", reason="Please revise the wording."),
    )

    assert state["status"] == "awaiting_admin_approval"
    assert state["hr_status"] == "rejected"
    assert state["hr_reason"] == "Please revise the wording."
    final_admin_email = next(
        kwargs
        for kind, kwargs in reversed(emails)
        if kind == "admin_review" and kwargs.get("decision_ready", True)
    )
    assert final_admin_email["hr_status"] == "rejected"
    assert final_admin_email["hr_reason"] == "Please revise the wording."


def test_admin_managed_posts_cannot_bypass_approval_with_manual_publish_or_retry(
    monkeypatch,
):
    from app.api.v1 import posts

    post = {
        "id": 350,
        "user_id": 7,
        "status": "scheduled",
        "reposted_from_id": None,
    }
    monkeypatch.setattr(posts, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {"id": user_id, "admin_id": 9},
    )
    monkeypatch.setattr(posts, "approve_post", lambda post_id: pytest.fail("bypassed approval"))
    monkeypatch.setattr(
        posts.publish_post_task,
        "delay",
        lambda post_id: pytest.fail("bypassed approval"),
    )

    with pytest.raises(HTTPException) as publish_error:
        posts.publish_now(post["id"], current_user={"user_id": 7})
    assert publish_error.value.status_code == 400

    post["status"] = "failed"
    with pytest.raises(HTTPException) as retry_error:
        posts.retry_post(post["id"], current_user={"user_id": 7})
    assert retry_error.value.status_code == 400


def test_instant_publish_of_admin_managed_draft_submits_for_approval(monkeypatch):
    from app.api.v1 import posts

    post = {
        "id": 350,
        "user_id": 7,
        "template_id": 45,
        "status": "draft",
        "reposted_from_id": None,
        "timezone": None,
    }
    updates = []
    template_updates = []
    confirmation_tasks = []
    monkeypatch.setattr(posts, "get_post_by_id", lambda post_id: post)
    monkeypatch.setattr(
        posts,
        "get_user_by_id",
        lambda user_id: {
            "id": user_id,
            "admin_id": 9,
            "timezone": "Asia/Kolkata",
        },
    )
    monkeypatch.setattr(
        posts,
        "update_post",
        lambda post_id, **kwargs: updates.append((post_id, kwargs)),
    )
    monkeypatch.setattr(
        posts,
        "update_post_template",
        lambda template_id, **kwargs: template_updates.append(
            (template_id, kwargs)
        ),
    )
    monkeypatch.setattr(
        posts.send_confirmation_task,
        "delay",
        lambda: confirmation_tasks.append(True),
    )

    response = posts.publish_now(post["id"], current_user={"user_id": 7})

    assert response["message"] == "Post 350 submitted for approval"
    assert response["status"] == "scheduled"
    assert updates[0][0] == post["id"]
    assert updates[0][1]["status"] == "scheduled"
    assert updates[0][1]["clear_confirmation"] is True
    submitted_at = datetime.fromisoformat(response["scheduled_at"])
    assert abs(
        (datetime.now(timezone.utc) - submitted_at).total_seconds()
    ) < 5
    assert template_updates == [(45, {"timezone": "Asia/Kolkata"})]
    assert confirmation_tasks == [True]


def test_post_repository_exposes_admin_token_names_used_by_approval_routes(
    monkeypatch,
):
    from app.db.models import PostTemplate, ScheduledPost
    from app.repositories import post_repository

    post = SimpleNamespace(
        id=350,
        template_id=45,
        status="awaiting_admin_approval",
        scheduled_at=datetime(2026, 12, 1, 13, 26),
        confirmation_sent_at=datetime(2026, 12, 1, 12),
        confirmation_token="hr-hash",
        superadmin_token="admin-hash",
        token_used=True,
        superadmin_token_used=False,
        approved_at=None,
        rejection_reason=None,
        ai_generated=False,
        trigger_type=None,
        trigger_name=None,
        reposted_from_id=None,
    )
    template = SimpleNamespace(
        user_id=7,
        content_text="A scheduled post",
        media_url=None,
        platforms=["linkedin"],
        timezone="Asia/Kolkata",
    )

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, model, record_id):
            if model is ScheduledPost:
                return post
            assert model is PostTemplate
            return template

    monkeypatch.setattr(post_repository, "SessionLocal", FakeSession)

    saved_post = post_repository.get_post_by_id(post.id)

    assert saved_post["admin_token"] == "admin-hash"
    assert saved_post["admin_token_used"] is False
    assert saved_post["timezone"] == "Asia/Kolkata"


def test_admin_final_rejection_cancels_post(monkeypatch):
    from app.repositories import approval_repository

    post = SimpleNamespace(
        status="awaiting_admin_approval",
        rejection_reason=None,
    )
    stage = SimpleNamespace(
        admin_status="pending",
        admin_rejection_reason=None,
    )

    class StageResult:
        def scalar_one_or_none(self):
            return stage

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            return StageResult()

        def get(self, model, post_id):
            return post

        def commit(self):
            pass

    monkeypatch.setattr(approval_repository, "SessionLocal", FakeSession)
    result = approval_repository.admin_final_reject(350, "Not approved.")

    assert result["status"] == "cancelled"
    assert post.status == "cancelled"
    assert post.rejection_reason == "Not approved."
    assert stage.admin_status == "rejected"
