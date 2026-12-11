import pytest
from fastapi import HTTPException


def test_public_registration_cannot_create_first_superadmin(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "get_superadmin", lambda: None)
    request = auth.RegisterRequest(
        email="attacker@example.com",
        password="password",
        role="superadmin",
    )

    with pytest.raises(HTTPException) as exc_info:
        auth.register(request)

    assert exc_info.value.status_code == 403
    assert "bootstrap" in exc_info.value.detail


def test_public_registration_reports_existing_superadmin(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "get_superadmin", lambda: {"id": 1})
    request = auth.RegisterRequest(
        email="another@example.com",
        password="password",
        role="superadmin",
    )

    with pytest.raises(HTTPException) as exc_info:
        auth.register(request)

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "SuperAdmin already exists"
