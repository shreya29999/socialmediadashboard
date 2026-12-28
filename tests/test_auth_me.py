from app.api.v1 import auth


def test_me_includes_only_assigned_admin_summary(monkeypatch):
    users = {
        7: {
            "id": 7,
            "email": "user@example.com",
            "role": "user",
            "admin_id": 2,
            "personal_name": None,
        },
        2: {
            "id": 2,
            "email": "admin@example.com",
            "role": "admin",
            "personal_name": "Admin Name",
            "org_name": "Organization Name",
            "password_hash": "must not leak",
            "address": "private address",
        },
        3: {
            "id": 3,
            "email": "other-admin@example.com",
            "role": "admin",
            "personal_name": "Other Admin",
        },
    }
    looked_up = []

    def get_user(user_id):
        looked_up.append(user_id)
        return users.get(user_id)

    monkeypatch.setattr(auth, "get_user_by_id", get_user)

    result = auth.get_me({"user_id": 7})

    assert result["admin_id"] == 2
    assert result["admin"] == {
        "id": 2,
        "name": "Admin Name",
        "email": "admin@example.com",
    }
    assert "password_hash" not in result["admin"]
    assert "address" not in result["admin"]
    assert 3 not in looked_up


def test_me_uses_admin_org_name_when_personal_name_is_missing(monkeypatch):
    users = {
        7: {"id": 7, "email": "user@example.com", "role": "user", "admin_id": 2},
        2: {
            "id": 2,
            "email": "admin@example.com",
            "role": "admin",
            "personal_name": None,
            "org_name": "Admin Organization",
        },
    }
    monkeypatch.setattr(auth, "get_user_by_id", users.get)

    result = auth.get_me({"user_id": 7})

    assert result["admin"]["name"] == "Admin Organization"


def test_me_returns_null_admin_values_when_unassigned(monkeypatch):
    user = {"id": 7, "email": "user@example.com", "role": "user", "admin_id": None}
    monkeypatch.setattr(auth, "get_user_by_id", lambda _user_id: user)

    result = auth.get_me({"user_id": 7})

    assert result["admin_id"] is None
    assert result["admin"] is None


def test_me_ignores_assignment_that_does_not_resolve_to_an_admin(monkeypatch):
    users = {
        7: {"id": 7, "email": "user@example.com", "role": "user", "admin_id": 3},
        3: {"id": 3, "email": "another-user@example.com", "role": "user"},
    }
    monkeypatch.setattr(auth, "get_user_by_id", users.get)

    result = auth.get_me({"user_id": 7})

    assert result["admin"] is None


def test_me_preserves_other_role_response(monkeypatch):
    user = {"id": 2, "email": "admin@example.com", "role": "admin", "admin_id": None}
    monkeypatch.setattr(auth, "get_user_by_id", lambda _user_id: user)

    assert auth.get_me({"user_id": 2}) is user
