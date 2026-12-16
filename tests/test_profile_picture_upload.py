import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def upload_context(monkeypatch):
    from app.api.dependencies import get_current_user
    from app.api.v1 import profile
    from app.main import app

    calls = {"destroyed": [], "saved": []}
    monkeypatch.setattr(profile, "configure_cloudinary", lambda: None)

    def upload(contents, **kwargs):
        calls["upload_options"] = kwargs
        return {
            "secure_url": "https://res.cloudinary.com/demo/image/upload/v1/profile_pictures/user_7_" + "a" * 32 + ".png",
            "public_id": kwargs["folder"] + "/" + kwargs["public_id"],
        }

    monkeypatch.setattr(profile.cloudinary.uploader, "upload", upload)
    monkeypatch.setattr(
        profile.cloudinary.uploader,
        "destroy",
        lambda public_id, **kwargs: calls["destroyed"].append(public_id),
    )
    monkeypatch.setattr(
        profile,
        "replace_profile_image",
        lambda user_id, url: calls["saved"].append((user_id, url)) or None,
    )

    app.dependency_overrides[get_current_user] = lambda: {"user_id": 7}
    with TestClient(app) as client:
        yield client, calls, profile
    app.dependency_overrides.pop(get_current_user, None)


def _png_bytes():
    ok, encoded = cv2.imencode(".png", np.zeros((2, 2, 3), dtype=np.uint8))
    assert ok
    return encoded.tobytes()


@pytest.mark.parametrize("role", ["user", "admin", "superadmin"])
def test_each_role_can_upload_own_profile_picture(upload_context, role):
    client, calls, _profile = upload_context
    from app.api.dependencies import get_current_user
    from app.main import app

    app.dependency_overrides[get_current_user] = lambda: {"user_id": 7, "role": role}
    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", _png_bytes(), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert response.json()["success"] is True
    assert response.json()["data"]["profile_image"].startswith("https://res.cloudinary.com/")
    assert calls["saved"][0][0] == 7
    assert calls["upload_options"]["folder"] == "profile_pictures"


def test_replacement_deletes_prior_canonical_cloudinary_image(upload_context, monkeypatch):
    client, calls, profile = upload_context
    previous = "https://res.cloudinary.com/demo/image/upload/v1/profile_pictures/user_7_" + "b" * 32 + ".png"
    monkeypatch.setattr(profile, "replace_profile_image", lambda _id, _url: previous)

    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", _png_bytes(), "image/png")},
    )

    assert response.status_code == 200
    assert calls["destroyed"] == ["profile_pictures/user_7_" + "b" * 32]


def test_invalid_or_empty_image_is_rejected_before_cloudinary(upload_context):
    client, calls, _profile = upload_context
    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", b"not an image", "image/png")},
    )
    empty_response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("empty.png", b"", "image/png")},
    )

    assert response.status_code == 400
    assert empty_response.status_code == 400
    assert calls["saved"] == []


def test_oversized_image_is_rejected(upload_context):
    client, calls, _profile = upload_context
    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("large.png", b"x" * (5 * 1024 * 1024 + 1), "image/png")},
    )

    assert response.status_code == 413
    assert calls["saved"] == []


def test_database_failure_cleans_up_new_cloudinary_image(upload_context, monkeypatch):
    client, calls, profile = upload_context
    monkeypatch.setattr(
        profile,
        "replace_profile_image",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )

    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", _png_bytes(), "image/png")},
    )

    assert response.status_code == 500
    assert len(calls["destroyed"]) == 1
    assert calls["destroyed"][0].startswith("profile_pictures/user_7_")


def test_unauthenticated_upload_is_rejected(upload_context):
    client, _calls, _profile = upload_context
    from app.api.dependencies import get_current_user
    from app.main import app

    app.dependency_overrides.pop(get_current_user, None)
    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", _png_bytes(), "image/png")},
    )
    assert response.status_code == 401


def test_cloudinary_failure_returns_gateway_error(upload_context, monkeypatch):
    client, calls, profile = upload_context
    monkeypatch.setattr(
        profile.cloudinary.uploader,
        "upload",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("Cloudinary unavailable")),
    )

    response = client.post(
        "/api/profile/upload-picture",
        files={"profile_picture": ("avatar.png", _png_bytes(), "image/png")},
    )

    assert response.status_code == 502
    assert calls["saved"] == []


def test_missing_image_is_reported(upload_context):
    client, calls, _profile = upload_context
    response = client.post("/api/profile/upload-picture")

    assert response.status_code == 400
    assert calls["saved"] == []


def test_auth_me_returns_saved_profile_image(upload_context, monkeypatch):
    client, _calls, _profile = upload_context
    from app.api.v1 import auth

    profile_image = "https://res.cloudinary.com/demo/image/upload/profile_pictures/current.jpg"
    monkeypatch.setattr(
        auth,
        "get_user_by_id",
        lambda user_id: {
            "id": user_id,
            "email": "member@example.com",
            "role": "user",
            "profile_image": profile_image,
        },
    )

    response = client.get("/auth/me")

    assert response.status_code == 200
    assert response.json()["profile_image"] == profile_image