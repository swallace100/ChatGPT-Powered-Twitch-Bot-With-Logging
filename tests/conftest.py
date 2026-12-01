import pytest


class FakeAI:
    def __init__(self, text="ok", image_url="http://img"):
        self.text = text
        self.image_url = image_url

    def chat(self, prompt: str):
        return self.text

    def image(self, prompt: str, size: str):
        return self.image_url, None


@pytest.fixture
def fake_ai():
    return FakeAI()


@pytest.fixture
def env_setup(monkeypatch, tmp_path):
    # Keep tests isolated from your real env
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("TWITCH_CLIENT_ID", "cid")
    monkeypatch.setenv("TWITCH_ACCESS_TOKEN", "token")
    monkeypatch.setenv("TWITCH_BOT_ID", "123")
    monkeypatch.setenv("LOG_DIRECTORY", str(tmp_path / "logs"))
    yield


@pytest.fixture(autouse=True)
def fresh_channel_state(monkeypatch):
    """Give each test its own cooldown/settings state so tests don't affect each other."""
    from bot import handlers
    from bot.channel_state import ChannelState

    monkeypatch.setattr(handlers, "channel_state", ChannelState())
