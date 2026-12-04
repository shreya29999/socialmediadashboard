import pytest
from pydantic import ValidationError

from app.schemas.posts import CreatePostRequest, UpdatePostRequest


def test_post_schemas_accept_captions_up_to_2000_characters():
    caption = "x" * 2000

    create_request = CreatePostRequest(
        content_text=caption,
        brand_id=1,
        social_account_ids=[1],
        platforms=["linkedin"],
        start_date="2026-12-03T13:00:00Z",
    )
    update_request = UpdatePostRequest(content_text=caption)

    assert create_request.content_text == caption
    assert update_request.content_text == caption


def test_post_schemas_reject_captions_over_2000_characters():
    caption = "x" * 2001

    with pytest.raises(ValidationError):
        CreatePostRequest(
            content_text=caption,
            brand_id=1,
            social_account_ids=[1],
            platforms=["linkedin"],
            start_date="2026-12-03T13:00:00Z",
        )

    with pytest.raises(ValidationError):
        UpdatePostRequest(content_text=caption)


def test_update_post_accepts_generated_image_url():
    request = UpdatePostRequest(image_url="https://example.com/image.png")

    assert request.media_url == "https://example.com/image.png"
