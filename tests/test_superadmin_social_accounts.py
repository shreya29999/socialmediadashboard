from datetime import datetime, timezone

import pytest
from fastapi import HTTPException


def test_superadmin_social_account_endpoint_response_and_forwarded_filters(monkeypatch):
    from app.api.v1 import superadmin

    account = {
        "id": 41, "platform": "linkedin", "account_name": "Acme LinkedIn",
        "platform_account_id": "urn:li:person:abc123", "status": "connected",
        "user": {"id": 12, "name": "Alex User", "email": "alex@example.com"},
        "brand": {"id": 7, "name": "Acme"},
        "organization": {"id": 3, "name": "Acme Admin"},
        "connected_at": datetime(2026, 12, 21, tzinfo=timezone.utc), "updated_at": None,
    }
    captured = {}

    def list_accounts(**kwargs):
        captured.update(kwargs)
        return [account], 21

    monkeypatch.setattr(superadmin, "list_social_accounts_for_superadmin", list_accounts)
    response = superadmin.superadmin_get_social_accounts(
        page=2, limit=10, search="Acme", platform="linkedin", organization_id=3,
        user_id=12, brand_id=7, status="connected", current_user={"user_id": 1},
    )

    assert response == {"social_accounts": [account], "total": 21, "page": 2, "limit": 10}
    assert captured == {
        "page": 2, "limit": 10, "search": "Acme", "platform": "linkedin",
        "organization_id": 3, "user_id": 12, "brand_id": 7, "status": "connected",
    }
    assert not {"access_token", "refresh_token", "token_expires_at"} & account.keys()


def test_superadmin_endpoint_rejects_unsupported_status(monkeypatch):
    from app.api.v1 import superadmin

    monkeypatch.setattr(superadmin, "list_social_accounts_for_superadmin", lambda **_kwargs: ([], 0))
    with pytest.raises(HTTPException) as exc:
        superadmin.superadmin_get_social_accounts(status="disconnected", current_user={"user_id": 1})
    assert exc.value.status_code == 400


@pytest.mark.parametrize("role", ["admin", "user"])
def test_only_superadmin_can_access_cross_organization_dependency(monkeypatch, role):
    from app.api import dependencies

    monkeypatch.setattr(dependencies, "get_user_by_id", lambda user_id: {
        "id": user_id, "role": role, "is_active": True, "deleted_at": None,
    })
    with pytest.raises(HTTPException) as exc:
        dependencies.get_current_superadmin({"user_id": 4})
    assert exc.value.status_code == 403


def test_social_account_repository_filters_all_orgs_and_returns_no_credentials(monkeypatch):
    from types import SimpleNamespace

    from app.repositories import social_account_repository as repository

    state = {"statements": [], "params": []}

    class Result:
        def __init__(self, rows=None, scalar=None):
            self.rows = rows or []
            self.scalar_value = scalar

        def all(self):
            return self.rows

    account_row = SimpleNamespace(
        id=41, platform="linkedin", account_name="Acme LinkedIn",
        platform_account_id="urn:li:person:abc123", connected_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        user_id=12, user_name="Alex User", user_email="alex@example.com", brand_id=7,
        brand_name="Acme", organization_id=3, organization_name="Acme Org",
    )
    admin_row = SimpleNamespace(id=3, personal_name="Acme Admin", org_name="Acme Org")

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def scalar(self, statement):
            state["statements"].append(str(statement))
            return 1

        def execute(self, statement):
            state["statements"].append(str(statement))
            state["params"].append(statement.compile().params)
            if len(state["statements"]) == 2:
                return Result([account_row])
            return Result([admin_row])

    monkeypatch.setattr(repository, "SessionLocal", FakeDB)
    rows, total = repository.list_social_accounts_for_superadmin(
        page=2, limit=5, search="Acme", platform="linkedin", organization_id=3,
        user_id=12, brand_id=7, status="connected",
    )
    assert total == 1
    assert rows[0]["organization"] == {"id": 3, "name": "Acme Admin"}
    assert rows[0]["user"] == {"id": 12, "name": "Alex User", "email": "alex@example.com"}
    assert rows[0]["brand"] == {"id": 7, "name": "Acme"}
    assert not {"access_token", "refresh_token", "token_expires_at", "account_email"} & rows[0].keys()
    assert all("social_accounts.access_token" not in sql for sql in state["statements"])
    assert "social_accounts.page_id" in state["statements"][0]
    assert 5 in state["params"][0].values()
