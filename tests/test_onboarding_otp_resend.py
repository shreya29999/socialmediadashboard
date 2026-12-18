from datetime import timedelta


def test_resend_onboarding_otp_sends_new_code_and_returns_generic_response(monkeypatch):
    from app.api.v1 import auth

    user = {
        "id": 17, "email": "admin@example.com", "must_change_password": True,
        "is_active": True, "deleted_at": None,
    }
    saved = {}
    delivered = {}
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: user if email == "admin@example.com" else None)
    monkeypatch.setattr(auth.secrets, "randbelow", lambda _limit: 42)
    monkeypatch.setattr(auth, "hash_token", lambda value: f"hashed:{value}")

    def save(user_id, otp_hash, expires_at, resend_before):
        saved.update(user_id=user_id, otp_hash=otp_hash, expires_at=expires_at, resend_before=resend_before)
        return True

    monkeypatch.setattr(auth, "save_onboarding_otp_if_resend_allowed", save)
    monkeypatch.setattr(auth, "send_onboarding_otp_email", lambda email, otp: delivered.update(email=email, otp=otp) or True)

    response = auth.resend_onboarding_email_otp(auth.ResendOnboardingOTPRequest(email=" ADMIN@example.com "))

    assert response == {"message": "If the account is eligible, a new verification code has been sent."}
    assert delivered == {"email": "admin@example.com", "otp": "000042"}
    assert saved["user_id"] == 17
    assert saved["otp_hash"] == "hashed:000042"
    assert saved["expires_at"] - saved["resend_before"] == timedelta(seconds=120)


def test_resend_onboarding_otp_is_generic_for_unknown_account(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "get_user_by_email", lambda _email: None)
    monkeypatch.setattr(auth, "save_onboarding_otp_if_resend_allowed", lambda *args: (_ for _ in ()).throw(AssertionError("must not save an OTP")))
    monkeypatch.setattr(auth, "send_onboarding_otp_email", lambda *args: (_ for _ in ()).throw(AssertionError("must not send email")))

    response = auth.resend_onboarding_email_otp(auth.ResendOnboardingOTPRequest(email="missing@example.com"))

    assert response == {"message": "If the account is eligible, a new verification code has been sent."}
