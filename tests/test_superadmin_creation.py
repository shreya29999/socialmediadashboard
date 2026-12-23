import pytest
from fastapi import HTTPException


def test_public_registration_bootstraps_first_superadmin(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "get_superadmin", lambda: None)
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: None)
    monkeypatch.setattr(auth, "hash_password", lambda password: "hashed")
    monkeypatch.setattr(auth, "create_user", lambda *args, **kwargs: {
        "id": 1, "email": args[0], "role": kwargs["role"], "auth_version": 0,
    })
    monkeypatch.setattr(auth, "create_access_token", lambda *args: "token")
    request = auth.RegisterRequest(
        email="owner@example.com",
        password="password",
        role="superadmin",
    )

    response = auth.register(request)

    assert response["role"] == "superadmin"
    assert response["access_token"] == "token"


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


def test_registration_inherits_resolved_admin_organization(monkeypatch):
    from app.api.v1 import auth

    calls = {}
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: None)
    monkeypatch.setattr(auth, "hash_password", lambda password: "hashed")
    monkeypatch.setattr(auth, "get_admins", lambda: [{
        "id": 9, "email": "admin@example.com", "org_name": "Shilsha Technologies",
    }])
    monkeypatch.setattr(auth, "resolve_admin_for_signup", lambda **kwargs: {
        "id": 9, "org_name": "Shilsha Technologies",
    })
    monkeypatch.setattr(auth, "create_user", lambda *args, **kwargs: calls.update(kwargs) or {
        "id": 12, "email": args[0], "role": kwargs["role"], "auth_version": 0,
    })
    monkeypatch.setattr(auth, "create_access_token", lambda *args: "token")

    response = auth.register(auth.RegisterRequest(
        email="user@example.com", password="password", role="user",
    ))

    assert calls["admin_id"] == 9
    assert calls["org_name"] == "Shilsha Technologies"
    assert response["admin_id"] == 9


def test_registration_without_assigned_admin_keeps_organization_null(monkeypatch):
    from app.api.v1 import auth

    calls = {}
    monkeypatch.setattr(auth, "get_user_by_email", lambda email: None)
    monkeypatch.setattr(auth, "hash_password", lambda password: "hashed")
    monkeypatch.setattr(auth, "get_admins", lambda: [])
    monkeypatch.setattr(auth, "resolve_admin_for_signup", lambda **kwargs: None)
    monkeypatch.setattr(auth, "create_user", lambda *args, **kwargs: calls.update(kwargs) or {
        "id": 12, "email": args[0], "role": kwargs["role"], "auth_version": 0,
    })
    monkeypatch.setattr(auth, "create_access_token", lambda *args: "token")

    auth.register(auth.RegisterRequest(
        email="user@example.com", password="password", role="user",
    ))

    assert calls["admin_id"] is None
    assert calls["org_name"] is None


def test_admin_created_user_inherits_admin_organization(monkeypatch):
    from app.api.v1 import admin
    from app.schemas.admin import CreateManagedUserRequest

    calls = {}
    monkeypatch.setattr(admin, "get_actor_user", lambda current_user: {
        "id": 9, "role": "admin", "org_name": "Shilsha Technologies",
    })
    monkeypatch.setattr(admin, "get_user_by_email", lambda email: None)
    monkeypatch.setattr(admin, "hash_password", lambda password: "hashed")
    monkeypatch.setattr(admin, "create_user", lambda *args, **kwargs: calls.update(kwargs) or {
        "id": 12, "email": args[0],
    })

    admin.admin_create_user(
        CreateManagedUserRequest(email="user@example.com", password="password"),
        current_user={"user_id": 9},
    )

    assert calls["admin_id"] == 9
    assert calls["org_name"] == "Shilsha Technologies"


