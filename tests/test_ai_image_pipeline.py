import asyncio


def test_footer_failure_keeps_generated_image_for_upload(monkeypatch):
    from app.ai import event_fetcher

    uploaded = []
    image_requests = []

    async def generate_image(image_prompt, profile, creative_direction=None):
        image_requests.append(
            (image_prompt, creative_direction)
        )
        return b"generated-image"

    async def apply_logo(**kwargs):
        return b"logo-branded-image"

    async def apply_footer(**kwargs):
        return None

    def upload(image_bytes):
        uploaded.append(image_bytes)
        return "https://example.com/generated.jpg"

    monkeypatch.setattr(event_fetcher, "generate_post_image", generate_image)
    monkeypatch.setattr(event_fetcher, "apply_logo_with_opencv", apply_logo)
    monkeypatch.setattr(event_fetcher, "apply_footer_with_opencv", apply_footer)
    monkeypatch.setattr(event_fetcher, "upload_generated_image", upload)

    image_url = asyncio.run(
        event_fetcher.generate_media_url(
            image_prompt="A sample image",
            profile={
                "footer_enabled": True,
                "footer_url": "https://example.com/footer.png",
            },
        )
    )

    assert image_url == "https://example.com/generated.jpg"
    assert uploaded == [b"logo-branded-image"]
    assert image_requests == [
        ("A sample image", None)
    ]


def test_image_provider_prompt_forbids_generated_branding(monkeypatch):
    from app.ai import event_fetcher

    prompts = []

    async def generate_image(full_prompt):
        prompts.append(full_prompt)
        return b"generated-image"

    monkeypatch.setattr(event_fetcher, "IMAGE_PROVIDER", "pollinations")
    monkeypatch.setattr(event_fetcher, "_generate_image_pollinations", generate_image)

    result = asyncio.run(
        event_fetcher.generate_post_image(
            image_prompt=(
                "A professional at a laptop with the company logo in the corner"
            ),
            profile={"industry": "technology", "tone": "professional"},
        )
    )

    assert result == b"generated-image"
    assert len(prompts) == 1
    assert "Branding is applied separately after image generation" in prompts[0]
    assert "Never generate or reproduce a logo" in prompts[0]
    assert "even if requested in the image description" in prompts[0]
    assert "Keep the top corners and bottom edge free of graphics" in prompts[0]
