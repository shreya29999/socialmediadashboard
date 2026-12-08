import json
from datetime import datetime

from app.ai import event_fetcher


def _caption_with_characters(count):
    return "x" * count


def test_post_prompts_include_current_date_and_upcoming_new_year(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 8, tzinfo=tz)

    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(1500),
                "image_prompt": "A New Year celebration.",
            }
        )

    monkeypatch.setattr(event_fetcher, "datetime", FixedDateTime)
    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    event_fetcher.generate_post_content(
        profile={},
        trigger={"type": "event", "name": "New Year", "angle": "Celebrate"},
        platform="instagram",
    )
    event_fetcher.generate_post_content_from_title(
        profile={},
        title="New Year post",
        platform="instagram",
    )

    assert len(prompts) == 2
    for prompt in prompts:
        assert "CURRENT DATE (UTC): 2026-12-08" in prompt
        assert "NEXT NEW YEAR: January 1, 2027" in prompt
        assert "Preserve any explicit date or year supplied by the user." in prompt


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
    assert all("Aim for 1,200–1,600." in prompt for prompt in normalized_prompts)
    assert all("1001 words" not in prompt for prompt in prompts)
    assert all(options["max_tokens"] == 4096 for options in call_options)
    assert all(options["json_mode"] is True for options in call_options)


def test_creative_direction_is_included_for_caption_and_image_generation(
    monkeypatch,
):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(1500),
                "image_prompt": "A professional using a laptop.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="A new productivity tool",
        platform="linkedin",
        creative_direction="Make AI approachable for curious professionals.",
    )

    assert result["caption"]
    assert len(prompts) == 1
    assert "Make AI approachable for curious professionals." in prompts[0]
    assert "of both the caption and image prompt" in prompts[0]
    assert "Creative direction may affect visual style only" in prompts[0]
    assert "Branding is applied separately after image generation" in prompts[0]
    normalized_prompt = " ".join(prompts[0].split())
    assert "the app places its configured logo and footer there" in normalized_prompt


def test_regeneration_feedback_is_added_without_replacing_creative_direction(
    monkeypatch,
):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(1500),
                "image_prompt": "A professional using a laptop.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="The current draft text",
        platform="linkedin",
        creative_direction="Keep the brand voice warm.",
        regeneration_feedback="Make the opening more specific.",
    )

    assert len(prompts) == 1
    assert "Keep the brand voice warm." in prompts[0]
    assert "Make the opening more specific." in prompts[0]
    assert "USER FEEDBACK FOR THIS REGENERATION" in prompts[0]
    assert "do not invent facts or change locked details" in prompts[0]


def test_creative_direction_preserves_complete_draft_flow(monkeypatch):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(1500),
                "image_prompt": "A business development team at work.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    event_fetcher.generate_post_content_from_title(
        profile={"tone": "Professional"},
        title=(
            "We're hiring a BDE in Noida.\n\n"
            "Location: Sector 62\n"
            "Experience: 1–3 years\n"
            "Apply by: 31 December 2026\n\n"
            "What we're looking for:\n"
            "- IT project sales\n"
            "- Lead generation\n\n"
            "Apply at jobs@example.com\n"
            "Application link: https://example.com/careers/bde"
        ),
        platform="linkedin",
        creative_direction="Make it more confident and approachable.",
    )

    assert len(prompts) == 1
    normalized_prompt = " ".join(prompts[0].split())
    assert "Treat it as copy to polish, not a topic to rewrite" in normalized_prompt
    assert "Preserve its original flow, section and bullet order" in normalized_prompt
    assert (
        "Treat every supplied email address, date/time/deadline, experience "
        "requirement, and application link/URL as locked text" in normalized_prompt
    )
    assert "Copy each one character-for-character" in normalized_prompt
    assert "do not reformat dates, change number ranges or units, shorten URLs" in normalized_prompt
    assert "check that every locked detail from the source is present exactly as supplied" in normalized_prompt
    assert "For every input, including short topics/titles, preserve each supplied email" in normalized_prompt
    assert "This rule takes priority over style and length guidance" in normalized_prompt
    assert "Make only light edits for grammar, clarity, and readability" in normalized_prompt
    assert "Make it more confident and approachable." in normalized_prompt
    assert "do not expand them to meet the general range" in normalized_prompt


def test_hiring_prompt_avoids_placeholders_and_generic_company_claims(
    monkeypatch,
):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": _caption_with_characters(1500),
                "image_prompt": "A software team planning a project.",
            }
        )

    monkeypatch.setattr(
        event_fetcher, "generate_llm_response", fake_generate_llm_response
    )

    event_fetcher.generate_post_content_from_title(
        profile={"tone": "Professional"},
        title="Hiring a business development executive in Noida",
        platform="linkedin",
        creative_direction="Keep it human and professional.",
    )

    normalized_prompt = " ".join(prompts[0].split())
    assert "Never output placeholders such as" in normalized_prompt
    assert "Do not invent company size, customer reach" in normalized_prompt
    assert "Avoid stock AI/recruiting phrases" in normalized_prompt
    assert "at most 3–5 specific, relevant hashtags" in normalized_prompt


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
