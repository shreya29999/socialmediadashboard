from app.ai import event_fetcher


def _run_query(monkeypatch, query, history=None):
    retrieval_queries = []
    prompts = []

    monkeypatch.setattr(event_fetcher, "_get_chat_history", lambda *args, **kwargs: history or [])
    monkeypatch.setattr(event_fetcher, "get_user_by_id", lambda user_id: {"timezone": "UTC"})
    monkeypatch.setattr(event_fetcher, "_save_chat_turn", lambda *args, **kwargs: None)

    def retrieve(user_id, query, limit):
        retrieval_queries.append(query)
        return []

    def respond(messages, **kwargs):
        prompts.extend(messages)
        return "mock reply"

    monkeypatch.setattr(event_fetcher, "retrieve_rag_documents", retrieve)
    monkeypatch.setattr(event_fetcher, "generate_llm_response", respond)
    result = event_fetcher.answer_rag_query(7, query)
    return result, retrieval_queries, prompts


def test_multilingual_casual_conversation_skips_rag_and_keeps_language_instruction(monkeypatch):
    for query in ("नमस्ते, कैसे हो?", "Hey yaar, kya haal hai?", "Hello, how are you?"):
        result, retrieved, messages = _run_query(monkeypatch, query)
        assert result["answer"] == "mock reply"
        assert retrieved == []
        assert "Hindi in Devanagari" in messages[0]["content"]


def test_general_short_followup_keeps_history_but_skips_rag(monkeypatch):
    history = [
        {"role": "user", "content": "Tell me a joke"},
        {"role": "assistant", "content": "Why did the..."},
    ]
    _, retrieved, messages = _run_query(monkeypatch, "Why?", history)
    assert retrieved == []
    assert any(message.get("content") == "Tell me a joke" for message in messages)


def test_casual_reply_after_product_conversation_does_not_retrieve(monkeypatch):
    history = [{"role": "user", "content": "How do I schedule a post in SocialDesk?"}]
    _, retrieved, _ = _run_query(monkeypatch, "Thanks yaar!", history)
    assert retrieved == []


def test_socialdesk_query_retrieves_and_hinglish_product_request_is_recognized(monkeypatch):
    _, retrieved, _ = _run_query(monkeypatch, "Mere posts ka status kya hai?")
    assert len(retrieved) == 1

    _, retrieved, _ = _run_query(monkeypatch, "How do I schedule a post in SocialDesk?")
    assert len(retrieved) == 1


def test_followup_to_socialdesk_query_retrieves_with_history_context(monkeypatch):
    history = [{"role": "user", "content": "How do I schedule a post in SocialDesk?"}]
    _, retrieved, _ = _run_query(monkeypatch, "What about tomorrow?", history)
    assert len(retrieved) == 1
    assert "Previous user question" in retrieved[0]
