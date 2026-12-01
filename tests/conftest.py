import pytest

from bot.channel_state import ChannelState
from bot.commands import (
    CommandRegistry,
    RecapCommand,
    register_builtins,
    register_mod_commands,
    register_recap,
)
from bot.customization import TimedMessagesConfig
from bot.customizer import CustomizationPaths, Customizations
from bot.moderation import ModerationRules, Moderator
from bot.services.llm_service import LLMService
from bot.timed_messages import TimedMessenger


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


@pytest.fixture
def custom_paths(tmp_path):
    return CustomizationPaths(
        personality=tmp_path / "personality.txt",
        commands=tmp_path / "commands.json",
        timed_messages=tmp_path / "timed_messages.json",
        moderation=tmp_path / "moderation.json",
    )


@pytest.fixture
def custom(custom_paths, tmp_path, fake_ai):
    """The same wiring as bot/bootstrap.py, with files in a temp folder."""
    state = ChannelState()
    registry = CommandRegistry(prefixes=("$",))
    llm = LLMService(base_url="http://localhost:1/v1", model="test")
    register_builtins(registry, fake_ai, state)
    recap = register_recap(registry, RecapCommand(llm, state, log_dir=tmp_path))
    timed = TimedMessenger(TimedMessagesConfig(), state)
    moderator = Moderator(ModerationRules(), state, tmp_path)
    c = Customizations(
        registry,
        llm,
        timed,
        moderator,
        recap,
        env_personality="env line",
        paths=custom_paths,
    )
    register_mod_commands(registry, state, reload=c.reload)
    return c
