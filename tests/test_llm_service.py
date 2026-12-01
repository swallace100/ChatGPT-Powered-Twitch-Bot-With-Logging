from types import SimpleNamespace

from bot.services.llm_service import (
    LOCAL_PLACEHOLDER_KEY,
    LLMService,
)

LOCAL_URL = "http://localhost:11434/v1"


def _fake_completion(text="hi"):
    msg = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def test_local_llm_needs_no_key():
    svc = LLMService(base_url=LOCAL_URL, model="llama3.2", api_key="")
    assert svc._client.api_key == LOCAL_PLACEHOLDER_KEY
    assert str(svc._client.base_url).startswith(LOCAL_URL)
    assert svc.model == "llama3.2"


def test_hosted_provider_uses_given_key():
    svc = LLMService(
        base_url="https://api.example.com/v1", model="some-model", api_key="secret"
    )
    assert svc._client.api_key == "secret"
    assert str(svc._client.base_url).startswith("https://api.example.com/v1")


def test_chat_sends_configured_model():
    svc = LLMService(base_url=LOCAL_URL, model="llama3.2")
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return _fake_completion("  a joke  ")

    svc._client.chat.completions.create = create
    assert svc.chat("tell a joke") == "a joke"
    assert seen["model"] == "llama3.2"
