import pytest
from fastapi import HTTPException


def test_forgot_password_sends_link_for_existing_account(monkeypatch):
    from app.api.v1 import auth

    calls = {}
    monkeypatch.setattr(auth, "FRONTEND_URL", "https://frontend.example.com/")
    user = {"id": 12, "email": "user@example.com", "role": "user"}
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: user)
    monkeypatch.setattr(auth, "generate_confirmation_token", lambda: "reset-token")
    monkeypatch.setattr(auth, "hash_token", lambda token: f"hashed-{token}")
    monkeypatch.setattr(
        auth,
        "save_password_reset_token",
        lambda *args: calls.update(saved=args),
    )
    monkeypatch.setattr(
        auth,
        "send_password_reset_email",
        lambda *args, **kwargs: calls.update(
            sent=(args, kwargs)
        ) or True,
    )

    result = auth.forgot_password(
        auth.ForgotPasswordRequest(email="USER@example.com"),
    )

    assert result["message"].startswith("If an account exists")
    assert calls["saved"][0:2] == (12, "hashed-reset-token")
    assert calls["sent"][0] == (
        "user@example.com",
        "https://frontend.example.com/reset-password?token=reset-token",
    )
    assert calls["sent"][1]["expires_minutes"] == 30


def test_forgot_password_does_not_disclose_unknown_account(monkeypatch):
    from app.api.v1 import auth

    send_attempts = []
    monkeypatch.setattr(auth, "BASE_URL", "https://api.example.com")
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: None)
    monkeypatch.setattr(
        auth,
        "send_password_reset_email",
        lambda *args, **kwargs: send_attempts.append(args),
    )

    result = auth.forgot_password(
        auth.ForgotPasswordRequest(email="unknown@example.com"),
    )

    assert result["message"].startswith("If an account exists")
    assert send_attempts == []


def test_reset_password_updates_password_and_consumes_token(monkeypatch):
    from app.api.v1 import auth

    calls = {}
    monkeypatch.setattr(auth, "hash_token", lambda token: f"hashed-{token}")
    monkeypatch.setattr(auth, "hash_password", lambda password: f"hash-{password}")
    monkeypatch.setattr(
        auth,
        "reset_user_password",
        lambda token_hash, password_hash: calls.update(
            token_hash=token_hash,
            password_hash=password_hash,
        ) or True,
    )

    result = auth.reset_password(
        auth.ResetPasswordRequest(
            token="valid-token",
            new_password="new-password",
        )
    )

    assert calls == {
        "token_hash": "hashed-valid-token",
        "password_hash": "hash-new-password",
    }
    assert result["message"] == "Password reset successfully. You can now sign in."


def test_reset_password_rejects_invalid_or_expired_token(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "reset_user_password", lambda *args: False)

    with pytest.raises(HTTPException) as exc_info:
        auth.reset_password(
            auth.ResetPasswordRequest(token="expired-token", new_password="new-password")
        )

    assert exc_info.value.status_code == 400
    assert "invalid or has expired" in exc_info.value.detail


def test_forgot_password_page_has_email_form():
    from app.api.v1 import auth

    response = auth.forgot_password_page()

    assert response.status_code == 200
    assert 'id="forgot-form"' in response.body.decode()
