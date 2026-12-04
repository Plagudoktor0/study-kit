import json

import pytest

from studykit import ai_client


class FakeKeyring:
    def __init__(self):
        self.saved = {}

    def get_password(self, service, name):
        return self.saved.get((service, name))

    def set_password(self, service, name, value):
        self.saved[(service, name)] = value

    def delete_password(self, service, name):
        del self.saved[(service, name)]


@pytest.fixture
def keyring(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr(ai_client, "_keyring", lambda: fake)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return fake


def answer(text="hello", stop="end_turn"):
    body = {"content": [{"type": "text", "text": text}], "stop_reason": stop}
    return json.dumps(body).encode()


def test_key_is_saved_in_the_keychain_and_can_be_removed(data_file, keyring):
    assert ai_client.has_key() is False
    ai_client.save_key("  sk-abc  ")
    assert ai_client.load_key() == "sk-abc"
    assert keyring.saved[(ai_client.KEYRING_SERVICE, "api_key")] == "sk-abc"
    ai_client.delete_key()
    assert ai_client.has_key() is False


def test_empty_key_is_refused(data_file, keyring):
    with pytest.raises(ai_client.AiError):
        ai_client.save_key("   ")


def test_key_from_the_environment_is_used_when_none_is_saved(data_file, keyring, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-env")
    assert ai_client.load_key() == "sk-env"


def test_complete_sends_the_expected_request(data_file, keyring):
    ai_client.save_key("sk-abc")
    seen = {}

    def post(url, headers, body):
        seen.update(url=url, headers=headers, body=json.loads(body))
        return answer("the reply")

    reply = ai_client.complete("be brief", "question?", model="claude-sonnet-5-5", post=post)
    assert reply == "the reply"
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["x-api-key"] == "sk-abc"
    assert seen["headers"]["anthropic-version"] == "2023-06-01"
    assert seen["body"]["model"] == "claude-sonnet-5-5"
    assert seen["body"]["system"] == "be brief"
    assert seen["body"]["messages"] == [{"role": "user", "content": "question?"}]
    assert seen["body"]["max_tokens"] > 0


def test_complete_without_a_key_says_what_to_do(keyring, data_file):
    with pytest.raises(ai_client.NoApiKey, match="API key"):
        ai_client.complete("s", "u", post=lambda *a: answer())


def test_text_blocks_are_joined(data_file, keyring):
    ai_client.save_key("k")
    body = {
        "content": [
            {"type": "text", "text": "one "},
            {"type": "tool_use", "name": "x"},
            {"type": "text", "text": "two"},
        ],
        "stop_reason": "end_turn",
    }
    assert ai_client.complete("s", "u", post=lambda *a: json.dumps(body).encode()) == "one two"


def test_a_cut_off_answer_is_an_error(data_file, keyring):
    ai_client.save_key("k")
    with pytest.raises(ai_client.AiError, match="cut off"):
        ai_client.complete("s", "u", post=lambda *a: answer("{", stop="max_tokens"))


@pytest.mark.parametrize("raw", [b"not json", b"[]", b'{"content": []}'])
def test_unreadable_or_empty_answers_are_errors(data_file, keyring, raw):
    ai_client.save_key("k")
    with pytest.raises(ai_client.AiError):
        ai_client.complete("s", "u", post=lambda *a: raw)


def test_error_messages_tell_the_user_what_to_do():
    assert "API key" in ai_client._http_message(401, b"{}")
    assert "limit" in ai_client._http_message(429, b"{}")
    assert "busy" in ai_client._http_message(529, b"{}")
    assert "overloaded" in ai_client._http_message(503, b'{"error": {"message": "model overloaded"}}')
    detail = json.dumps({"error": {"message": "credit balance is too low"}}).encode()
    assert "credit balance is too low" in ai_client._http_message(400, detail)
    assert "(400)" in ai_client._http_message(400, b"<html>")


@pytest.fixture
def data_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))


def test_the_claude_models_are_suggested(data_file):
    assert set(ai_client.PROVIDERS["anthropic"].models) == {"claude-haiku-5-5", "claude-sonnet-5-5"}
    assert ai_client.current().model == ai_client.DEFAULT_MODEL


def test_openai_style_request_and_answer(keyring, data_file):
    ai_client.save_choice("openrouter", "vendor/some-model")
    ai_client.save_key("or-key")
    seen = {}

    def post(url, headers, body):
        seen.update(url=url, headers=headers, body=json.loads(body))
        return json.dumps(
            {"choices": [{"message": {"content": " hi "}, "finish_reason": "stop"}]}
        ).encode()

    assert ai_client.complete("be brief", "q?", post=post) == "hi"
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer or-key"
    assert seen["body"]["model"] == "vendor/some-model"
    assert seen["body"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert seen["body"]["messages"][1] == {"role": "user", "content": "q?"}


def test_openai_uses_its_own_token_field(keyring, data_file):
    ai_client.save_choice("openai", "")
    ai_client.save_key("k")
    seen = {}

    def post(url, headers, body):
        seen.update(json.loads(body))
        return json.dumps({"choices": [{"message": {"content": "x"}}]}).encode()

    ai_client.complete("s", "u", post=post)
    assert seen["model"] == "gpt-4o-mini" and "max_completion_tokens" in seen


def test_openai_style_cut_off_and_garbage(keyring, data_file):
    ai_client.save_choice("gemini", "")
    ai_client.save_key("k")
    cut = json.dumps({"choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}).encode()
    with pytest.raises(ai_client.AiError, match="cut off"):
        ai_client.complete("s", "u", post=lambda *a: cut)
    with pytest.raises(ai_client.AiError):
        ai_client.complete("s", "u", post=lambda *a: b'{"choices": []}')


def test_each_provider_has_its_own_key(keyring, data_file):
    ai_client.save_key("claude-key", "anthropic")
    ai_client.save_key("gpt-key", "openai")
    assert ai_client.load_key("anthropic") == "claude-key"
    assert ai_client.load_key("openai") == "gpt-key"
    assert ai_client.has_key("gemini") is False
    ai_client.save_choice("openai", "")
    assert ai_client.load_key() == "gpt-key"


def test_a_local_model_needs_no_key_and_custom_needs_an_address(keyring, data_file):
    ai_client.save_choice("ollama", "llama3")
    assert ai_client.ready() is True
    seen = {}

    def post(url, headers, body):
        seen.update(url=url, headers=headers)
        return json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()

    assert ai_client.complete("s", "u", post=post) == "ok"
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in seen["headers"]
    ai_client.save_choice("custom", "m", "")
    ai_client.save_key("k", "custom")
    with pytest.raises(ai_client.AiError, match="address"):
        ai_client.complete("s", "u", post=post)
    ai_client.save_choice("custom", "m", "https://example.com/v1")
    ai_client.complete("s", "u", post=post)
    assert seen["url"] == "https://example.com/v1/chat/completions"


def test_a_missing_model_name_is_explained(keyring, data_file):
    ai_client.save_choice("openrouter", "")
    ai_client.save_key("k")
    with pytest.raises(ai_client.AiError, match="model"):
        ai_client.complete("s", "u", post=lambda *a: b"{}")


def test_unknown_provider_is_refused(data_file):
    with pytest.raises(ai_client.AiError):
        ai_client.save_choice("nope")


def test_models_are_listed_for_an_openai_style_service(keyring, data_file):
    ai_client.save_key("g-key", "gemini")
    seen = {}

    def fetch(url, headers):
        seen.update(url=url, headers=headers)
        return json.dumps({"data": [{"id": "models/b-model"}, {"id": "models/a-model"}]}).encode()

    assert ai_client.list_models("gemini", fetch=fetch) == ["a-model", "b-model"]
    assert seen["url"].endswith("/v1beta/openai/models")
    assert seen["headers"]["authorization"] == "Bearer g-key"


def test_models_are_listed_for_claude_with_a_key_that_is_not_saved_yet(keyring, data_file):
    seen = {}

    def fetch(url, headers):
        seen.update(url=url, headers=headers)
        return json.dumps({"data": [{"id": "claude-x"}]}).encode()

    assert ai_client.list_models("anthropic", key=" typed ", fetch=fetch) == ["claude-x"]
    assert seen["url"].startswith("https://api.anthropic.com/v1/models")
    assert seen["headers"]["x-api-key"] == "typed"


def test_listing_models_explains_problems(keyring, data_file):
    with pytest.raises(ai_client.NoApiKey):
        ai_client.list_models("openai", fetch=lambda u, h: b"{}")
    with pytest.raises(ai_client.AiError, match="address"):
        ai_client.list_models("custom", key="k", fetch=lambda u, h: b"{}")
    with pytest.raises(ai_client.AiError, match="no models"):
        ai_client.list_models("ollama", fetch=lambda u, h: b'{"data": []}')
    with pytest.raises(ai_client.AiError, match="could not be read"):
        ai_client.list_models("ollama", fetch=lambda u, h: b"nope")


def test_a_busy_service_is_tried_again_and_then_succeeds(keyring, data_file):
    ai_client.save_key("k")
    attempts, waits = [], []

    def post(url, headers, body):
        attempts.append(1)
        if len(attempts) < 3:
            raise ai_client.Busy("busy")
        return answer("finally")

    assert ai_client.complete("s", "u", post=post, sleep=waits.append) == "finally"
    assert len(attempts) == 3 and waits == [3, 8]


def test_a_service_that_stays_busy_gives_the_busy_message(keyring, data_file):
    ai_client.save_key("k")
    waits = []

    def post(url, headers, body):
        raise ai_client.Busy("The AI service is busy right now (503).")

    with pytest.raises(ai_client.Busy, match="503"):
        ai_client.complete("s", "u", post=post, sleep=waits.append)
    assert waits == [3, 8, 20]


def test_other_errors_are_not_retried(keyring, data_file):
    ai_client.save_key("k")
    calls = []

    def post(url, headers, body):
        calls.append(1)
        raise ai_client.AiError("bad key")

    with pytest.raises(ai_client.AiError):
        ai_client.complete("s", "u", post=post, sleep=lambda s: None)
    assert calls == [1]


# ---------- streaming ----------


def claude_events(*pieces, stop="end_turn"):
    lines = [json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": p}}) for p in pieces]
    lines.append(json.dumps({"type": "message_delta", "delta": {"stop_reason": stop}}))
    return lines


def test_claude_answer_is_streamed_piece_by_piece(data_file, keyring):
    ai_client.save_key("k")
    seen, sent = [], []

    def stream(url, headers, body):
        sent.append(json.loads(body))
        yield from claude_events("Hel", "lo ", "world")

    text = ai_client.complete("s", "u", on_text=seen.append, stream=stream)
    assert text == "Hello world"
    assert seen == ["Hel", "Hello ", "Hello world"]
    assert sent[0]["stream"] is True


def test_openai_style_answer_is_streamed(keyring, data_file):
    ai_client.save_choice("ollama", "m")
    seen = []

    def stream(url, headers, body):
        for piece in ("A", "B"):
            yield json.dumps({"choices": [{"delta": {"content": piece}}]})
        yield json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        yield "[DONE]"

    assert ai_client.complete("s", "u", on_text=seen.append, stream=stream) == "AB"
    assert seen[-1] == "AB"


def test_a_streamed_answer_that_was_cut_off_is_an_error(data_file, keyring):
    ai_client.save_key("k")
    with pytest.raises(ai_client.AiError, match="cut off"):
        ai_client.complete(
            "s", "u", on_text=lambda t: None, stream=lambda *a: iter(claude_events("part", stop="max_tokens"))
        )


def test_a_busy_service_is_tried_again_before_any_word_arrived(data_file, keyring, monkeypatch):
    ai_client.save_key("k")
    monkeypatch.setattr(ai_client, "RETRY_DELAYS", (0.2, 0.2))
    tries = []

    def stream(url, headers, body):
        tries.append(1)
        if len(tries) < 3:
            raise ai_client.Busy("busy")
        yield from claude_events("ok")

    assert ai_client.complete("s", "u", on_text=lambda t: None, stream=stream, sleep=lambda s: None) == "ok"
    assert len(tries) == 3


def test_a_service_error_event_is_reported(data_file, keyring):
    ai_client.save_key("k")

    def stream(url, headers, body):
        yield json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": "bad model"}})

    def plain(url, headers, body):  # the plain request fails the same way, and that is what is reported
        raise ai_client.AiError("bad model")

    with pytest.raises(ai_client.AiError, match="bad model"):
        ai_client.complete("s", "u", on_text=lambda t: None, stream=stream, post=plain)


def test_stop_ends_a_stream_that_has_not_started(data_file, keyring):
    import threading
    import time

    ai_client.save_key("k")
    release = threading.Event()

    def stream(url, headers, body):
        release.wait(5)
        yield from claude_events("late")

    flag = {"stop": False}
    threading.Timer(0.3, lambda: flag.update(stop=True)).start()
    started = time.monotonic()
    with pytest.raises(ai_client.Cancelled):
        ai_client.complete("s", "u", on_text=lambda t: None, stream=stream, cancel=lambda: flag["stop"])
    release.set()
    assert time.monotonic() - started < 3


def test_a_service_without_streaming_gets_the_plain_request_and_is_remembered(data_file, keyring):
    ai_client.save_key("k")
    seen, plain = [], []

    def bad_stream(url, headers, body):
        raise ai_client.AiError("this endpoint does not support stream")
        yield  # pragma: no cover

    def post(url, headers, body):
        plain.append(json.loads(body))
        return answer("whole answer")

    assert ai_client.complete("s", "u", on_text=seen.append, stream=bad_stream, post=post) == "whole answer"
    assert seen == ["whole answer"] and "stream" not in plain[0]
    # next time the stream is not tried at all
    def never(url, headers, body):
        raise AssertionError("stream tried again")
        yield  # pragma: no cover

    again = ai_client.complete("s", "u", on_text=seen.append, stream=never, post=post)
    assert again == "whole answer"


def test_an_empty_stream_falls_back_too(data_file, keyring):
    ai_client.save_key("k")
    text = ai_client.complete(
        "s", "u", on_text=lambda t: None, stream=lambda *a: iter(["not json at all"]), post=lambda *a: answer("plain")
    )
    assert text == "plain"


def test_an_error_after_words_arrived_is_not_hidden_by_the_fallback(data_file, keyring):
    ai_client.save_key("k")

    def broken(url, headers, body):
        yield from claude_events("some words")[:1]
        raise ai_client.AiError("connection lost")

    with pytest.raises(ai_client.AiError, match="connection lost"):
        ai_client.complete("s", "u", on_text=lambda t: None, stream=broken, post=lambda *a: answer("plain"))
