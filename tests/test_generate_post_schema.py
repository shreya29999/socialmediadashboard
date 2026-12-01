from app.schemas.posts import GeneratePostRequest


def test_generate_post_request_allows_omitted_schedule():
    request = GeneratePostRequest(
        title="Machine learning",
        platforms=["linkedin"],
    )

    assert request.scheduled_at is None
