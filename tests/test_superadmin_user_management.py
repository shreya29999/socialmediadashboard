import pytest
from fastapi import HTTPException


def test_superadmin_user_list_paginates_and_filters(monkeypatch):
    from app.api.v1 import superadmin

    expected = ([{"id": 2, "email": "admin@example.com", "role": "admin"}], 1)
    monkeypatch.setattr(superadmin, "list_managed_accounts", lambda *args: expected)
    response = superadmin.superadmin_get_users(
        page=2, limit=5, role="ADMIN", status="ACTIVE", search="admin",
        current_user={"user_id": 1},
    )
    assert response["users"] == expected[0]
    assert response["total"] == 1
    assert response["page"] == 2


@pytest.mark.parametrize("role,status", [("SUPER_ADMIN", None), (None, "disabled")])
def test_superadmin_list_rejects_invalid_filters(role, status):
    from app.api.v1.superadmin import superadmin_get_users

    with pytest.raises(HTTPException) as exc:
        superadmin_get_users(role=role, status=status, current_user={"user_id": 1})
    assert exc.value.status_code == 400


def test_account_status_request_accepts_camel_case():
    from app.schemas.superadmin import AccountStatusUpdate

    assert AccountStatusUpdate.model_validate({"isActive": False}).is_active is False


@pytest.mark.parametrize("active", [True, False])
def test_superadmin_changes_account_status(monkeypatch, active):
    from app.api.v1 import superadmin
    from app.schemas.superadmin import AccountStatusUpdate

    monkeypatch.setattr(superadmin, "set_account_active", lambda actor, target, value: {
        "id": target, "is_active": value,
    })
    result = superadmin.superadmin_set_user_status(
        "42", AccountStatusUpdate(isActive=active), {"user_id": 1}
    )
    assert result == {"id": 42, "is_active": active}


def test_account_role_route_upgrades_existing_user(monkeypatch):
    from app.api.v1 import superadmin
    from app.schemas.superadmin import AccountRoleUpdate

    monkeypatch.setattr(superadmin, "get_managed_account", lambda user_id: {"id": user_id, "role": "user"})
    monkeypatch.setattr(superadmin, "set_account_role", lambda actor, target, role: {"id": target, "role": role})
    result = superadmin.superadmin_set_user_role(
        "42", AccountRoleUpdate(role="ADMIN"), {"user_id": 1}
    )
    assert result == {"id": 42, "role": "admin"}


def test_account_role_route_rejects_invalid_transition(monkeypatch):
    from app.api.v1 import superadmin
    from app.schemas.superadmin import AccountRoleUpdate

    monkeypatch.setattr(superadmin, "get_managed_account", lambda user_id: {"id": user_id, "role": "admin"})
    with pytest.raises(HTTPException) as exc:
        superadmin.superadmin_set_user_role(
            "42", AccountRoleUpdate(role="ADMIN"), {"user_id": 1}
        )
    assert exc.value.status_code == 400


def test_superadmin_cannot_downgrade_or_delete_self():
    from app.api.v1 import superadmin
    from app.schemas.superadmin import AccountRoleUpdate

    with pytest.raises(HTTPException) as downgrade:
        superadmin.superadmin_set_user_role(
            "1", AccountRoleUpdate(role="USER"), {"user_id": 1}
        )
    assert downgrade.value.status_code == 409
    with pytest.raises(HTTPException) as deletion:
        superadmin.superadmin_delete_user("1", {"user_id": 1})
    assert deletion.value.status_code == 409


def test_superadmin_deletes_manageable_account(monkeypatch):
    from app.api.v1 import superadmin

    monkeypatch.setattr(superadmin, "delete_managed_account", lambda actor, target: {
        "id": target, "role": "admin",
    })
    result = superadmin.superadmin_delete_user("42", {"user_id": 1})
    assert result == {"message": "Account deleted", "user": {"id": 42, "role": "admin"}}


def test_bad_account_id_is_a_bad_request():
    from app.api.v1.superadmin import superadmin_get_user_detail

    with pytest.raises(HTTPException) as exc:
        superadmin_get_user_detail("not-an-id", {"user_id": 1})
    assert exc.value.status_code == 400


def test_inactive_account_cannot_log_in(monkeypatch):
    from app.api.v1 import auth

    monkeypatch.setattr(auth, "get_user_by_email", lambda email: {
        "id": 2, "email": email, "password_hash": "hash", "role": "user",
        "is_active": False, "deleted_at": None,
    })
    monkeypatch.setattr(auth, "verify_password", lambda plain, hashed: True)
    request = auth.LoginRequest(email="user@example.com", password="pass", role="user")
    with pytest.raises(HTTPException) as exc:
        auth.login(request)
    assert exc.value.status_code == 403


def test_regular_admin_cannot_use_superadmin_dependency(monkeypatch):
    from app.api import dependencies

    monkeypatch.setattr(dependencies, "get_user_by_id", lambda user_id: {
        "id": user_id, "role": "admin", "is_active": True, "deleted_at": None,
    })
    with pytest.raises(HTTPException) as exc:
        dependencies.get_current_superadmin({"user_id": 7})
    assert exc.value.status_code == 403


@pytest.mark.parametrize("user,token_version", [
    ({"is_active": False, "deleted_at": None, "auth_version": 0}, 0),
    ({"is_active": True, "deleted_at": None, "auth_version": 2}, 1),
    ({"is_active": True, "deleted_at": "deleted", "auth_version": 0}, 0),
])
def test_authentication_rejects_inactive_deleted_or_revoked_sessions(monkeypatch, user, token_version):
    from types import SimpleNamespace
    from app.api import dependencies

    monkeypatch.setattr(dependencies, "verify_access_token", lambda token: {
        "user_id": 12, "auth_version": token_version,
    })
    monkeypatch.setattr(dependencies, "get_user_by_id", lambda user_id: user)
    with pytest.raises(HTTPException) as exc:
        dependencies.get_current_user(SimpleNamespace(credentials="signed-token"))
    assert exc.value.status_code == 401

