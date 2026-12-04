"""Ask an AI model a question.

Works with Anthropic (Claude) and with any service that speaks the OpenAI "chat completions"
format: OpenAI, Google Gemini, OpenRouter, a local Ollama, and so on.

Only the standard library is used, so nothing new has to be bundled into the app.
API keys are typed by you and kept in the system keychain (Windows Credential Manager,
macOS Keychain) through the `keyring` package, one key per provider. They are never written
to data.json and never shown again after you save them.

A "study-kit" provider (your own server with subscriptions) can later be added to PROVIDERS
without touching the rest of the app.
"""

import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from studykit import net, storage

ANTHROPIC_VERSION = "2023-06-01"
KEYRING_SERVICE = "study-kit-ai"
TIMEOUT = 180  # seconds; a long summary can take a while to write
DEFAULT_PROVIDER = "anthropic"


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    kind: str  # "anthropic" or "openai" (the OpenAI chat format)
    base_url: str
    default_model: str
    models: tuple = ()  # suggestions for the model box; any other name can be typed
    needs_key: bool = True
    token_field: str = "max_tokens"
    hint: str = ""


PROVIDERS = {
    p.key: p
    for p in (
        Provider(
            "anthropic",
            "Anthropic (Claude)",
            "anthropic",
            "https://api.anthropic.com/v1/messages",
            "claude-haiku-5-5",
            ("claude-haiku-5-5", "claude-sonnet-5-5"),
            hint="Key from console.anthropic.com",
        ),
        Provider(
            "openai",
            "OpenAI",
            "openai",
            "https://api.openai.com/v1",
            "gpt-4o-mini",
            ("gpt-4o-mini",),
            token_field="max_completion_tokens",
            hint="Key from platform.openai.com",
        ),
        Provider(
            "gemini",
            "Google Gemini",
            "openai",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-3.8-flash",
            ("gemini-3.8-flash",),
            hint="Key from aistudio.google.com",
        ),
        Provider(
            "openrouter",
            "OpenRouter (many models)",
            "openai",
            "https://openrouter.ai/api/v1",
            "",
            hint="Key from openrouter.ai. Type a model name such as vendor/model",
        ),
        Provider(
            "ollama",
            "Ollama (on this computer, free)",
            "openai",
            "http://localhost:11434/v1",
            "",
            needs_key=False,
            hint="No key needed. Type the name of a model you installed, or press Load models",
        ),
        Provider(
            "custom",
            "Other (OpenAI-compatible)",
            "openai",
            "",
            "",
            hint="Type the service address (ending in /v1) and a model name",
        ),
    )
}

# Kept for older code and tests: the two Claude models.
DEFAULT_MODEL = PROVIDERS["anthropic"].default_model


class AiError(Exception):
    """A problem the user can understand and act on."""


class Busy(AiError):
    """The service is overloaded or the limit was reached; trying again later can work."""


class Cancelled(Exception):
    """The user pressed Stop while a question was on its way."""


class NoApiKey(AiError):
    """No API key is saved yet."""


# ---------- Which provider and model ----------


@dataclass(frozen=True)
class Config:
    provider: Provider
    model: str
    base_url: str


def current() -> Config:
    """The provider, model and address chosen in AI settings."""
    settings = storage.load()["settings"]
    provider = PROVIDERS.get(settings.get("ai_provider"), PROVIDERS[DEFAULT_PROVIDER])
    model = str(settings.get("ai_model") or "").strip() or provider.default_model
    base_url = provider.base_url
    if provider.key == "custom":
        base_url = str(settings.get("ai_base_url") or "").strip()
    return Config(provider, model, base_url)


def save_choice(provider: str, model: str = "", base_url: str = "") -> None:
    if provider not in PROVIDERS:
        raise AiError("Unknown AI provider.")
    data = storage.load()
    data["settings"]["ai_provider"] = provider
    data["settings"]["ai_model"] = model.strip()
    if provider == "custom":
        data["settings"]["ai_base_url"] = base_url.strip()
    storage.save(data)


# ---------- API keys ----------


def _keyring():
    try:
        import keyring
    except ImportError as error:
        raise AiError("The 'keyring' package is missing. Run: pip install keyring") from error
    return keyring


def _key_name(provider: str) -> str:
    return "api_key" if provider == DEFAULT_PROVIDER else f"api_key:{provider}"


def _env_name(provider: str) -> str:
    return "ANTHROPIC_API_KEY" if provider == DEFAULT_PROVIDER else f"{provider.upper()}_API_KEY"


def load_key(provider: str | None = None) -> str:
    """The saved key. A key in an environment variable (ANTHROPIC_API_KEY, OPENAI_API_KEY...)
    is used when none is saved."""
    provider = provider or current().provider.key
    try:
        saved = _keyring().get_password(KEYRING_SERVICE, _key_name(provider))
    except AiError:
        raise
    except Exception:  # noqa: BLE001 - a missing keychain must not stop the app
        saved = None
    return (saved or os.environ.get(_env_name(provider), "")).strip()


def save_key(key: str, provider: str | None = None) -> None:
    key = key.strip()
    if not key:
        raise AiError("Paste your API key first.")
    provider = provider or current().provider.key
    try:
        _keyring().set_password(KEYRING_SERVICE, _key_name(provider), key)
    except AiError:
        raise
    except Exception as error:  # noqa: BLE001
        raise AiError(f"Could not save the key in the system keychain: {error}") from None


def delete_key(provider: str | None = None) -> None:
    provider = provider or current().provider.key
    try:
        _keyring().delete_password(KEYRING_SERVICE, _key_name(provider))
    except Exception:  # noqa: BLE001 - nothing saved is fine
        pass



def has_key(provider: str | None = None) -> bool:
    provider = provider or current().provider.key
    return bool(load_key(provider))


def ready() -> bool:
    """Can a question be sent right now (key saved, or none needed)?"""
    config = current()
    return (not config.provider.needs_key) or has_key(config.provider.key)


# ---------- Sending a question ----------


def _http_post(url: str, headers: dict, body: bytes | None) -> bytes:
    """POST the body (or GET when there is no body)."""
    request = urllib.request.Request(
        url, data=body, headers=headers, method="POST" if body is not None else "GET"
    )
    try:
        with net.urlopen(request, TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        message = _http_message(error.code, error.read())
        busy = error.code == 429 or error.code >= 500
        raise (Busy if busy else AiError)(message) from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise AiError(f"Could not reach the AI service: {net.reason(error)}.") from None


def _http_message(status: int, body: bytes) -> str:
    """Turn an error answer into one sentence the user can act on."""
    detail = ""
    try:
        error = json.loads(body).get("error")
        detail = error.get("message", "") if isinstance(error, dict) else str(error or "")
    except (ValueError, AttributeError):
        pass
    if status in (401, 403):
        return "The service did not accept the API key. Check it in AI settings."
    if status == 404:
        return f"The service does not know this model or address. Check the model name in AI settings (old names get retired). {detail}".strip()
    if status == 429:
        return f"The request limit was reached. Wait a minute and try again. {detail}".strip()
    if status >= 500:
        return f"The AI service is busy right now ({status}). {detail}".strip()
    return f"The AI service refused the request ({status}). {detail}".strip()


def _anthropic_request(config, key, system, user, model, max_tokens):
    url = config.base_url
    headers = {
        "content-type": "application/json",
        "x-api-key": key,
        "anthropic-version": ANTHROPIC_VERSION,
    }
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    return url, headers, body


def _openai_request(config, key, system, user, model, max_tokens):
    url = config.base_url.rstrip("/") + "/chat/completions"
    headers = {"content-type": "application/json"}
    if key:
        headers["authorization"] = f"Bearer {key}"
    body = {
        "model": model,
        config.provider.token_field: max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    return url, headers, body


def _anthropic_text(answer: dict) -> tuple[str, bool]:
    parts = [b.get("text", "") for b in answer.get("content", []) if b.get("type") == "text"]
    return "".join(parts), answer.get("stop_reason") == "max_tokens"


def _openai_text(answer: dict) -> tuple[str, bool]:
    choice = answer["choices"][0]
    return choice["message"].get("content") or "", choice.get("finish_reason") == "length"


RETRY_DELAYS = (3, 8, 20)  # seconds to wait before each new try when the service is busy


def _send(post, url, headers, body, sleep):
    """Send the request again, a few times, when the service says it is busy."""
    for delay in RETRY_DELAYS:
        try:
            return post(url, headers, body)
        except Busy:
            sleep(delay)
    return post(url, headers, body)


def _cancellable(post, sleep, cancel):
    """Wrap `post` and `sleep` so that Stop ends the wait at once.

    A request already sent cannot be called back, so it runs in its own thread and is simply
    left behind when Stop is pressed; its answer is thrown away.
    """

    def stoppable_post(url, headers, body):
        box = {}

        def run():
            try:
                box["answer"] = post(url, headers, body)
            except BaseException as error:  # noqa: BLE001 - handed to the waiting side
                box["error"] = error

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(0.2)
            if cancel():
                raise Cancelled()
        if "error" in box:
            raise box["error"]
        return box["answer"]

    def stoppable_sleep(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cancel():
                raise Cancelled()
            sleep(min(0.2, max(0.0, end - time.monotonic())))

    return stoppable_post, stoppable_sleep


def _stream_key(config) -> str:
    return f"{config.provider.key}|{config.base_url}"


def _no_stream(config) -> bool:
    return _stream_key(config) in storage.load()["settings"].get("no_stream", [])


def _remember_no_stream(config) -> None:
    data = storage.load()
    known = set(data["settings"].get("no_stream", []))
    known.add(_stream_key(config))
    data["settings"]["no_stream"] = sorted(known)
    storage.save(data)


def complete(
    system: str,
    user: str,
    model: str | None = None,
    max_tokens: int = 6000,
    post=None,
    sleep=time.sleep,
    cancel=None,
    on_text=None,
    stream=None,
) -> str:
    """Send one question and return the text of the answer.

    `post(url, headers, body)` and `sleep` can be replaced (the tests do this).
    With `on_text(text_so_far)` the answer is streamed and the callback is called while it is
    being written (from the thread that called this function); `stream(url, headers, body)`
    can replace the real network stream.
    """
    config = current()
    provider = config.provider
    key = load_key(provider.key) if provider.needs_key else ""
    if provider.needs_key and not key:
        raise NoApiKey("Add your API key in AI settings first.")
    if not config.base_url:
        raise AiError("Type the service address in AI settings first.")
    model = (model or config.model).strip()
    if not model:
        raise AiError("Type a model name in AI settings first.")
    build = _anthropic_request if provider.kind == "anthropic" else _openai_request
    url, headers, payload = build(config, key, system, user, model, max_tokens)
    text = None
    streaming = on_text is not None and (post is None or stream is not None)
    if streaming and _no_stream(config):
        streaming = False  # this service did not accept streaming before
    if streaming:
        got = {"text": False}

        def note(partial):
            got["text"] = True
            on_text(partial)

        payload["stream"] = True
        body = json.dumps(payload).encode("utf-8")
        read_event = _anthropic_event if provider.kind == "anthropic" else _openai_event
        try:
            text, cut = _streamed(
                lambda: (stream or _http_stream)(url, headers, body), read_event, note, cancel, sleep
            )
            if not text.strip() and not cut:
                raise AiError("The AI service sent an empty stream.")
        except (Cancelled, Busy):
            raise
        except AiError:
            if got["text"]:
                raise  # words already arrived: say what went wrong
            text = None  # streaming does not work here: ask again, the plain way
            payload.pop("stream", None)
    if text is None:
        post = post or _http_post
        if cancel:
            post, sleep = _cancellable(post, sleep, cancel)
        raw = _send(post, url, headers, json.dumps(payload).encode("utf-8"), sleep)
        read = _anthropic_text if provider.kind == "anthropic" else _openai_text
        try:
            text, cut = read(json.loads(raw))
        except (ValueError, AttributeError, TypeError, KeyError, IndexError):
            raise AiError("The AI service sent an answer that could not be read.") from None
        if streaming and on_text is not None:
            _remember_no_stream(config)  # the plain request worked, so streaming was the problem
            on_text(text)
    if cut:
        raise AiError("The answer was cut off. Pick one lecture instead of all of them.")
    text = text.strip()
    if not text:
        raise AiError("The AI service sent an empty answer. Try again.")
    return text


# ---------- Streaming: the answer appears while it is being written ----------


def _http_stream(url: str, headers: dict, body: bytes):
    """POST and yield the 'data:' payload of every server-sent event as it arrives."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        response = net.urlopen(request, TIMEOUT)
    except urllib.error.HTTPError as error:
        message = _http_message(error.code, error.read())
        busy = error.code == 429 or error.code >= 500
        raise (Busy if busy else AiError)(message) from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise AiError(f"Could not reach the AI service: {net.reason(error)}.") from None
    with response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if line.startswith("data:"):
                yield line[5:].strip()


def _anthropic_event(payload: str):
    """(text, cut) from one event of Claude's stream."""
    event = json.loads(payload)
    kind = event.get("type")
    if kind == "content_block_delta":
        return event.get("delta", {}).get("text") or "", False
    if kind == "message_delta":
        return "", event.get("delta", {}).get("stop_reason") == "max_tokens"
    if kind == "error":
        error = event.get("error", {})
        busy = error.get("type") in ("overloaded_error", "rate_limit_error")
        raise (Busy if busy else AiError)(error.get("message") or "The AI service reported an error.")
    return "", False


def _openai_event(payload: str):
    event = json.loads(payload)
    if isinstance(event.get("error"), dict):
        raise AiError(event["error"].get("message") or "The AI service reported an error.")
    choices = event.get("choices") or [{}]
    choice = choices[0]
    text = (choice.get("delta") or {}).get("content") or ""
    return text, choice.get("finish_reason") == "length"


def _streamed(lines_of, read_event, on_text, cancel, sleep) -> tuple[str, bool]:
    """Run the stream in its own thread so Stop works even before the first word arrives.

    A service that is busy before sending anything is tried again a few times; once words
    have arrived a failure is reported instead (the text so far is not thrown away silently).
    """
    box: queue.Queue = queue.Queue()
    halt = threading.Event()

    def run():
        try:
            for attempt in range(len(RETRY_DELAYS) + 1):
                got_any = False
                try:
                    for payload in lines_of():
                        if halt.is_set():
                            return
                        if payload == "[DONE]":
                            break
                        got_any = True
                        try:
                            box.put(("event", read_event(payload)))
                        except ValueError:
                            continue  # a keep-alive line that is not an event
                    box.put(("end", None))
                    return
                except Busy as error:
                    if got_any or attempt == len(RETRY_DELAYS):
                        raise error
                    waited = 0.0
                    while waited < RETRY_DELAYS[attempt] and not halt.is_set():
                        sleep(0.2)
                        waited += 0.2
        except BaseException as error:  # noqa: BLE001 - handed to the waiting side
            box.put(("error", error))

    threading.Thread(target=run, daemon=True).start()
    text, cut = "", False
    while True:
        if cancel and cancel():
            halt.set()
            raise Cancelled()
        try:
            kind, value = box.get(timeout=0.2)
        except queue.Empty:
            continue
        if kind == "error":
            raise value
        if kind == "end":
            return text, cut
        piece, was_cut = value
        cut = cut or was_cut
        if piece:
            text += piece
            if on_text:
                on_text(text)


# ---------- Which models can this key use? ----------


def list_models(provider: str | None = None, key: str | None = None, base_url: str = "", fetch=None) -> list[str]:
    """Ask the service for the models this key can use, so the user can pick one.

    `key` is used instead of the saved key when given (a key typed but not saved yet).
    `fetch(url, headers)` can replace the real network call (the tests do this).
    """
    config = current()
    chosen = PROVIDERS.get(provider or config.provider.key, config.provider)
    if chosen.key == "custom":
        base_url = base_url or (config.base_url if config.provider.key == "custom" else "")
    else:
        base_url = chosen.base_url
    if not base_url:
        raise AiError("Type the service address first.")
    key = (key or "").strip() or (load_key(chosen.key) if chosen.needs_key else "")
    if chosen.needs_key and not key:
        raise NoApiKey("Add your API key first, then load the models.")
    if chosen.kind == "anthropic":
        url = base_url.replace("/messages", "/models") + "?limit=100"
        headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    else:
        url = base_url.rstrip("/") + "/models"
        headers = {"authorization": f"Bearer {key}"} if key else {}
    raw = (fetch or (lambda u, h: _http_post(u, h, None)))(url, headers)
    try:
        items = json.loads(raw)["data"]
        names = [str(item["id"]).removeprefix("models/") for item in items]
    except (ValueError, KeyError, TypeError):
        raise AiError("The service sent a model list that could not be read.") from None
    if not names:
        raise AiError("The service returned no models for this key.")
    return sorted(set(names))
