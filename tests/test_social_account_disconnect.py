from types import SimpleNamespace

from fastapi import HTTPException
import pytest


@pytest.mark.parametrize(
    ("account_id", "platform", "platform_name"),
    [
        (11, "facebook", "Facebook"),
        (12, "instagram", "Instagram"),
        (13, "linkedin", "LinkedIn"),
    ],
)
def test_disconnect_account_is_scoped_to_signed_in_user(
    monkeypatch,
    account_id,
    platform,
    platform_name,
):
    from app.api.v1 import social_accounts

    calls = []
    monkeypatch.setattr(
        social_accounts,
        "delete_social_account",
        lambda **kwargs: calls.append(kwargs)
        or {"id": account_id, "platform": platform},
    )

    response = social_accounts.disconnect_platform_account(
        account_id,
        current_user={"user_id": 7},
    )

    assert calls == [{"account_id": account_id, "user_id": 7}]
    assert response == {
        "message": f"{platform_name} account disconnected",
        "account_id": account_id,
        "platform": platform,
    }


def test_disconnect_unknown_or_other_users_account_returns_not_found(monkeypatch):
    from app.api.v1 import social_accounts

    monkeypatch.setattr(
        social_accounts,
        "delete_social_account",
        lambda **kwargs: None,
    )

    with pytest.raises(HTTPException) as error:
        social_accounts.disconnect_platform_account(
            11,
            current_user={"user_id": 7},
        )

    assert error.value.status_code == 404


def test_delete_social_account_removes_only_the_owned_row(monkeypatch):
    from app.repositories import social_account_repository

    account = SimpleNamespace(id=11, user_id=7, platform="facebook")
    deleted = []
    committed = []

    class FakeResult:
        def scalar_one_or_none(self):
            return account

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, statement):
            params = list(statement.compile().params.values())
            assert 11 in params
            assert 7 in params
            return FakeResult()

        def delete(self, row):
            deleted.append(row)

        def commit(self):
            committed.append(True)

    monkeypatch.setattr(
        social_account_repository,
        "SessionLocal",
        FakeSession,
    )

    result = social_account_repository.delete_social_account(
        account_id=11,
        user_id=7,
    )

    assert result == {"id": 11, "platform": "facebook"}
    assert deleted == [account]
    assert committed == [True]
