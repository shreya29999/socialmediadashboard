import asyncio


def test_footer_failure_keeps_generated_image_for_upload(monkeypatch):
    from app.ai import event_fetcher

    uploaded = []

    async def generate_image(image_prompt, profile):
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
