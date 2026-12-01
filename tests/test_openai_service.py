from types import SimpleNamespace

from bot.services.openai_service import (
    DEFAULT_CHAT_MODEL,
    IMAGE_UNAVAILABLE_MSG,
    LOCAL_PLACEHOLDER_KEY,
    OpenAIService,
)


def _fake_completion(text="hi"):
    msg = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def test_defaults_use_openai(monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    svc = OpenAIService(api_key="sk-test")
    assert svc.model == DEFAULT_CHAT_MODEL
    assert svc.images_enabled is True
    assert "api.openai.com" in str(svc._client.base_url)


def test_local_llm_needs_no_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    svc = OpenAIService(
        api_key="", base_url="http://localhost:11434/v1", model="llama3.2"
    )
    assert svc._client.api_key == LOCAL_PLACEHOLDER_KEY
    assert str(svc._client.base_url).startswith("http://localhost:11434/v1")
    assert svc.model == "llama3.2"
    assert svc.images_enabled is False


def test_chat_sends_configured_model():
    svc = OpenAIService(base_url="http://localhost:11434/v1", model="llama3.2")
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return _fake_completion("  a joke  ")

    svc._client.chat.completions.create = create
    assert svc.chat("tell a joke") == "a joke"
    assert seen["model"] == "llama3.2"


def test_image_disabled_returns_message_without_calling_api():
    svc = OpenAIService(base_url="http://localhost:11434/v1")

    def boom(**kwargs):
        raise AssertionError("images.generate should not be called")

    svc._client.images.generate = boom
    assert svc.image("a cat") == (None, IMAGE_UNAVAILABLE_MSG)


def test_images_can_be_forced_on_with_custom_base_url():
    svc = OpenAIService(base_url="http://localhost:8080/v1", images_enabled=True)
    assert svc.images_enabled is True
