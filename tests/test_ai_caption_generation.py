import json

from app.ai import event_fetcher


def _long_caption():
    paragraphs = [
        "Thoughtful onboarding can give new customers a clearer path through "
        "a product or service. A concise welcome and clear first steps help "
        "people understand where to begin.",
        "Useful guidance should answer the questions customers are likely to "
        "have as they get started. Organizing instructions around their goals "
        "can make the experience easier to follow.",
        "Teams can review onboarding materials for unclear language, missing "
        "steps, or places where customers may need extra support. Small "
        "improvements to clarity can make guidance more approachable.",
        "It is also useful to listen to customer feedback and revisit the "
        "experience as needs change. That gives teams a way to identify "
        "confusing moments and decide what to improve next.",
        "A thoughtful first experience is not just a welcome message; it is "
        "a chance to set expectations, make important information easy to "
        "find, and help customers take their next step with confidence.",
    ]
    return (
        "🚀 Make the first customer experience count.\n\n"
        + "\n\n".join(paragraphs)
        + "\n\n📌 Key takeaways\n"
        "✅ Keep guidance focused on customer goals.\n"
        "✅ Make important steps easy to find.\n\n"
        "👉 What is one improvement you would make to your onboarding?\n\n"
        "#CustomerExperience #Onboarding"
    )


def test_title_based_caption_prompt_requests_detail_without_unsupported_claims(
    monkeypatch,
):
    generated_caption = _long_caption()
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": generated_caption,
                "image_prompt": "A customer exploring a simple onboarding screen.",
            }
        )

    monkeypatch.setattr(event_fetcher, "generate_llm_response", fake_generate_llm_response)

    result = event_fetcher.generate_post_content_from_title(
        profile={
            "persona": "Customer success team",
            "industry": "Software",
            "brand_name": "Acme",
            "tone": "Helpful",
            "audience": "Small business owners",
        },
        title="How thoughtful onboarding helps new customers",
        platform="linkedin",
    )

    assert result["caption"] == generated_caption
    assert 1001 <= len(result["caption"]) <= 2000
    assert len(prompts) == 1
    assert "How thoughtful onboarding helps new customers" in prompts[0]
    assert "4-6 substantive sentences" in prompts[0]
    assert "at least 1,001 characters" in prompts[0]
    assert "Aim for 1,200-1,600 characters" in prompts[0]
    assert "Use 2-4 relevant emojis naturally" in prompts[0]
    assert "intentional paragraph breaks" in prompts[0]
    assert "Use this adaptive, scannable structure" in prompts[0]
    assert "Never invent role" in prompts[0]
    assert "do not fabricate URLs or markdown links." in prompts[0]
    assert "relevant hashtags" in prompts[0]
    assert (
        "Do not invent statistics, dates, names, results, or brand/product claims."
        in prompts[0]
    )
    assert "no more than 2,000 characters" in prompts[0]


def test_short_caption_is_retried_and_only_long_caption_is_returned(monkeypatch):
    short_caption = "A short caption."
    generated_caption = _long_caption()
    responses = [
        {
            "caption": short_caption,
            "image_prompt": "A customer exploring a simple onboarding screen.",
        },
        {
            "caption": generated_caption,
            "image_prompt": "A customer exploring a simple onboarding screen.",
        },
    ]
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(responses.pop(0))

    monkeypatch.setattr(event_fetcher, "generate_llm_response", fake_generate_llm_response)

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="How thoughtful onboarding helps new customers",
        platform="linkedin",
    )

    assert result["caption"] == generated_caption
    assert len(prompts) == 2
    assert "LENGTH CORRECTION" in prompts[1]
    assert "PREVIOUS RESPONSE JSON" in prompts[1]


def test_caption_that_remains_short_is_not_returned_as_success(monkeypatch):
    prompts = []

    def fake_generate_llm_response(*, messages, **kwargs):
        prompts.append(messages[0]["content"])
        return json.dumps(
            {
                "caption": "Still too short.",
                "image_prompt": "A customer exploring a simple onboarding screen.",
            }
        )

    monkeypatch.setattr(event_fetcher, "generate_llm_response", fake_generate_llm_response)

    result = event_fetcher.generate_post_content_from_title(
        profile={"tone": "Helpful"},
        title="How thoughtful onboarding helps new customers",
        platform="linkedin",
    )

    assert result == {"caption": "", "image_prompt": ""}
    assert len(prompts) == 2
