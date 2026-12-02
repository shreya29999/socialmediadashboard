import pytest
from fastapi import HTTPException


def test_delete_brand_returns_deleted_brand_id(monkeypatch):
    from app.api.v1 import brands

    calls = {}

    def fake_delete_brand(user_id, brand_id):
        calls.update(user_id=user_id, brand_id=brand_id)
        return {"id": brand_id, "deleted": True}

    monkeypatch.setattr(brands, "delete_brand", fake_delete_brand)

    response = brands.delete_user_brand(
        brand_id=22,
        current_user={"user_id": 7},
    )

    assert calls == {"user_id": 7, "brand_id": 22}
    assert response == {
        "message": "Brand deleted successfully",
        "brand_id": 22,
    }


def test_delete_brand_returns_404_when_user_has_no_membership(monkeypatch):
    from app.api.v1 import brands

    monkeypatch.setattr(brands, "delete_brand", lambda **kwargs: None)

    with pytest.raises(HTTPException) as exc_info:
        brands.delete_user_brand(
            brand_id=22,
            current_user={"user_id": 7},
        )

    assert exc_info.value.status_code == 404


def test_delete_brand_requires_owner_role(monkeypatch):
    from app.api.v1 import brands

    monkeypatch.setattr(brands, "delete_brand", lambda **kwargs: False)

    with pytest.raises(HTTPException) as exc_info:
        brands.delete_user_brand(
            brand_id=22,
            current_user={"user_id": 7},
        )

    assert exc_info.value.status_code == 403
