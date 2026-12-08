import asyncio
from datetime import datetime, timezone


def test_generate_and_store_uses_repository_layer(monkeypatch):
    calls = {}

    def fake_profile(user_id):
        calls["profile"] = user_id
        return {
            "persona": "creator",
            "industry": "tech",
            "brand_name": "Acme",
            "tone": "friendly",
            "audience": "startup founders",
            "country_code": "US",
            "language": "en",
            "posts_per_week": 3,
        }

    def fake_template(**kwargs):
        calls["template"] = kwargs
        return {"id": 11, "user_id": kwargs["user_id"]}

    def fake_post(template_id, scheduled_at, reposted_from_id=None, status="scheduled"):
        calls["post"] = {
            "template_id": template_id,
            "scheduled_at": scheduled_at,
            "reposted_from_id": reposted_from_id,
            "status": status,
        }
        return {"id": 77}

    def fake_content(
        profile,
        title,
        platform,
        creative_direction=None,
        regeneration_feedback=None,
    ):
        calls["content"] = {
            "title": title,
            "platform": platform,
            "creative_direction": creative_direction,
            "regeneration_feedback": regeneration_feedback,
        }
        return {"caption": "Test caption", "image_prompt": "Test prompt"}

    async def fake_media(image_prompt, profile):
        calls["media"] = {
            "prompt": image_prompt,
            "profile": profile["brand_name"],
        }
        return "https://example.com/image.png"

    monkeypatch.setattr("app.services.post_service.get_user_profile", fake_profile)
    monkeypatch.setattr("app.services.post_service.create_post_template", fake_template)
    monkeypatch.setattr("app.services.post_service.create_scheduled_post", fake_post)
    monkeypatch.setattr("app.services.post_service.generate_post_content_from_title", fake_content)
    monkeypatch.setattr("app.services.post_service.generate_media_url", fake_media)

    import app.services.post_service as post_service_module

    result = asyncio.run(
        post_service_module.PostService.generate_and_store(
            user_id=2,
            title="Launch update",
            platforms=["linkedin"],
            creative_direction="Use a friendly, approachable voice.",
            generate_image=True,
            scheduled_at=datetime(2026, 1, 10, 15, 0, tzinfo=timezone.utc),
        )
    )

    assert calls["profile"] == 2
    assert calls["content"]["creative_direction"] == (
        "Use a friendly, approachable voice."
    )
    assert calls["content"]["regeneration_feedback"] is None
    assert calls["media"] == {"prompt": "Test prompt", "profile": "Acme"}
    assert calls["template"]["user_id"] == 2
    assert calls["post"]["template_id"] == 11
    assert calls["post"]["scheduled_at"] is None
    assert calls["post"]["status"] == "draft"
    assert result["post_id"] == 77
    assert result["caption"] == "Test caption"
    assert result["status"] == "draft"
    assert result["scheduled_at"] is None
    assert result["image_url"] == "https://example.com/image.png"


def test_regeneration_uses_current_caption_as_generation_source(monkeypatch):
    source_caption = (
        "Python Developer\n\n"
        "Experience: 1–2 years\n"
        "Apply by: 31 December 2026\n"
        "Apply at: jobs@example.com"
    )
    calls = {}

    monkeypatch.setattr(
        "app.services.post_service.get_user_profile",
        lambda user_id: {"brand_name": "Acme", "tone": "professional"},
    )
    monkeypatch.setattr(
        "app.services.post_service.get_post_by_id",
        lambda post_id: {
            "id": post_id,
            "user_id": 2,
            "status": "draft",
            "generation_title": "Python Developer",
            "content_text": source_caption,
            "media_url": None,
            "regeneration_count": 1,
        },
    )

    def generate_content(
        profile,
        title,
        platform,
        creative_direction=None,
        regeneration_feedback=None,
    ):
        calls["generation_source"] = title
        calls["regeneration_feedback"] = regeneration_feedback
        return {
            "caption": source_caption,
            "image_prompt": "A Python developer working at a laptop.",
        }

    def update_existing_post(post_id, **kwargs):
        calls["update"] = {"post_id": post_id, **kwargs}
        return {"regeneration_count": 2}

    monkeypatch.setattr(
        "app.services.post_service.generate_post_content_from_title",
        generate_content,
    )
    monkeypatch.setattr(
        "app.services.post_service.update_post",
        update_existing_post,
    )

    import app.services.post_service as post_service_module

    result = asyncio.run(
        post_service_module.PostService.generate_and_store(
            user_id=2,
            title="Python Developer",
            platforms=["linkedin"],
            generate_image=False,
            existing_post_id=77,
            regeneration_feedback="Make the opening more direct.",
        )
    )

    assert calls["generation_source"] == source_caption
    assert calls["regeneration_feedback"] == "Make the opening more direct."
    assert calls["update"]["content_text"] == source_caption
    assert calls["update"]["generation_title"] == "Python Developer"
    assert calls["update"]["increment_regeneration_count"] is True
    assert result["regeneration_count"] == 2
    assert result["title"] == "Python Developer"
