import json

from app.ai import event_fetcher


def _caption_with_characters(count):
    return "x" * count


def test_title_based_caption_requests_char_range_for_every_platform(monkeypatch):
    generated_caption = _caption_with_characters(1500)
    prompts = []
    call_options = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        call_options.append(kwargs)
        return json.dumps(
            {
                "caption": generated_caption,
                "image_prompt": "A customer exploring a simple onboarding screen.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    for platform in ("linkedin", "instagram", "facebook"):
        result = event_fetcher.generate_post_content_from_title(
            profile={"tone": "Helpful"},
            title="How thoughtful onboarding helps new customers",
            platform=platform,
        )
        assert len(result["caption"]) == 1500

    assert len(prompts) == 3
    normalized_prompts = [" ".join(prompt.split()) for prompt in prompts]
    assert all(
        "between 1000 and 2000 characters" in prompt
        for prompt in normalized_prompts
    )
    assert all("1,200-1,600 characters" in prompt for prompt in normalized_prompts)
    assert all("1001 words" not in prompt for prompt in prompts)
    assert all(options["max_tokens"] == 4096 for options in call_options)
    assert all(options["json_mode"] is True for options in call_options)


def test_caption_character_boundaries_are_accepted(monkeypatch):
    responses = [
        {"caption": _caption_with_characters(1000), "image_prompt": "An image."},
        {"caption": _caption_with_characters(2000), "image_prompt": "An image."},
    ]
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(responses.pop(0))

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    for expected_length in (1000, 2000):
        result = event_fetcher.generate_post_content_from_title(
            profile={"tone": "Helpful"},
            title="A topic with enough detail",
            platform="linkedin",
        )
        assert len(result["caption"]) == expected_length

    assert len(prompts) == 2
    assert all("LENGTH CORRECTION" not in prompt for prompt in prompts)


def test_short_caption_is_retried_and_only_valid_caption_is_returned(monkeypatch):
    responses = [
        {"caption": _caption_with_characters(999), "image_prompt": "An image."},
        {"caption": _caption_with_characters(1200), "image_prompt": "An image."},
    ]
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(responses.pop(0))

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="A topic with enough detail",
        platform="linkedin",
    )

    assert len(result["caption"]) == 1200
    assert len(prompts) == 2
    assert "LENGTH CORRECTION" in prompts[1]
    assert "999 characters" in prompts[1]
    assert "PREVIOUS RESPONSE JSON" in prompts[1]


def test_overlong_caption_is_retried_and_trimmed(monkeypatch):
    responses = [
        {"caption": _caption_with_characters(2001), "image_prompt": "An image."},
        {"caption": _caption_with_characters(2000), "image_prompt": "An image."},
    ]

    def fake_generate_llm_response(*, messages, **kwargs):
        return json.dumps(responses.pop(0))

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="A topic with enough detail",
        platform="linkedin",
    )

    assert len(result["caption"]) == 2000


def test_caption_still_outside_character_range_is_not_returned(monkeypatch):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(999),
                "image_prompt": "An image.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="A topic with enough detail",
        platform="linkedin",
    )

    assert result == {"caption": "", "image_prompt": ""}
    assert len(prompts) == 2
