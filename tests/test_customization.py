import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bot.channel_state import ChannelState
from bot.commands import (
    CommandContext,
    CommandRegistry,
    register_builtins,
    register_custom_commands,
    register_mod_commands,
)
from bot.customization import (
    CustomizationError,
    TimedMessagesConfig,
    load_custom_commands,
    load_personality,
    load_timed_messages,
)
from bot.eventsub_bot import EventSubChatBot
from bot.services.llm_service import BASE_SYSTEM_PROMPT, LLMService
from bot.timed_messages import TimedMessenger

RESOURCES = Path(__file__).resolve().parent.parent / "resources"


def _write(tmp_path, name, content):
    p = tmp_path / name
    p.write_text(
        content if isinstance(content, str) else json.dumps(content), encoding="utf-8"
    )
    return p


def _ctx(user="viewer", badges=frozenset()):
    return CommandContext(
        broadcaster_id="1", channel_login="chan", user_login=user, badges=badges
    )


# ---------------- personality ----------------


def test_personality_file_wins_over_env(tmp_path):
    p = _write(tmp_path, "personality.txt", "  You are Sprocket.  \n")
    assert load_personality("env line", path=p) == "You are Sprocket."


def test_personality_falls_back_to_env(tmp_path):
    assert load_personality(" env line ", path=tmp_path / "missing.txt") == "env line"


def test_chat_sends_personality_as_system_message():
    svc = LLMService(
        base_url="http://localhost:11434/v1", model="m", personality="Be a pirate."
    )
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        msg = SimpleNamespace(content="arr")
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    svc._client.chat.completions.create = create
    assert svc.chat("Tell a joke") == "arr"

    system, user = seen["messages"]
    assert system["role"] == "system" and "Be a pirate." in system["content"]
    assert system["content"].startswith(BASE_SYSTEM_PROMPT)
    assert user == {"role": "user", "content": "Tell a joke"}


def test_no_personality_uses_base_prompt_only():
    svc = LLMService(base_url="http://localhost:11434/v1", model="m")
    assert svc.system_prompt == BASE_SYSTEM_PROMPT


# ---------------- custom commands ----------------


def test_load_custom_commands_normalizes_names(tmp_path):
    p = _write(tmp_path, "commands.json", {"Discord": " Join us! ", "!socials": "links"})
    assert load_custom_commands(p) == {"discord": "Join us!", "socials": "links"}


def test_missing_commands_file_is_fine(tmp_path):
    assert load_custom_commands(tmp_path / "nope.json") == {}


@pytest.mark.parametrize(
    "content",
    [
        '{"discord": "missing quote}',  # invalid JSON
        '["discord"]',  # not an object
        '{"two words": "x"}',  # bad name
        '{"discord": ""}',  # empty reply
        '{"discord": 5}',  # not text
    ],
)
def test_bad_commands_file_stops_with_message(tmp_path, content):
    p = _write(tmp_path, "commands.json", content)
    with pytest.raises(CustomizationError) as e:
        load_custom_commands(p)
    assert "commands.json" in str(e.value)


@pytest.mark.asyncio
async def test_custom_commands_reply_and_fill_in_user(fake_ai):
    reg = CommandRegistry(prefixes=("!",))
    register_builtins(reg, fake_ai)
    register_custom_commands(reg, {"hug": "{user} hugs chat!", "discord": "link"})

    assert await reg.dispatch(_ctx(user="sam"), "!hug") == "sam hugs chat!"
    inputs = await reg.dispatch(_ctx(), "!inputs")
    assert "!discord" in inputs and "!hug" in inputs
    assert "!help" not in inputs  # aliases aren't listed


@pytest.mark.asyncio
async def test_custom_commands_cannot_replace_builtins(fake_ai):
    reg = CommandRegistry(prefixes=("$",))
    register_builtins(reg, fake_ai)
    register_mod_commands(reg, ChannelState())

    added = register_custom_commands(reg, {"joke": "nope", "bot": "nope", "x": "ok"})

    assert added == ["x"]
    assert await reg.dispatch(_ctx(), "$joke") == "ok"  # still the AI joke
    inputs = await reg.dispatch(_ctx(), "$inputs")
    assert "$bot" not in inputs  # mod commands stay hidden from viewers


# ---------------- timed messages config ----------------


def test_timed_messages_defaults_without_file(tmp_path):
    cfg = load_timed_messages(tmp_path / "nope.json")
    assert cfg.messages == [] and cfg.interval_minutes == 15


@pytest.mark.parametrize(
    "content",
    [
        {"messages": "not a list"},
        {"messages": ["ok", ""]},
        {"messages": ["ok"], "interval_minutes": 0.5},
        {"messages": ["ok"], "min_chat_messages": -1},
        {"messages": ["ok"], "interval_minutes": "soon"},
    ],
)
def test_bad_timed_messages_file_stops_with_message(tmp_path, content):
    p = _write(tmp_path, "timed_messages.json", content)
    with pytest.raises(CustomizationError):
        load_timed_messages(p)


def test_example_files_load():
    assert load_personality(path=RESOURCES / "personality.txt_example")
    assert "discord" in load_custom_commands(RESOURCES / "commands.json_example")
    assert load_timed_messages(RESOURCES / "timed_messages.json_example").messages


# ---------------- timed messenger ----------------


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _messenger(messages=("a", "b"), interval=10, min_chat=3):
    clock = Clock()
    state = ChannelState()
    cfg = TimedMessagesConfig(list(messages), interval, min_chat)
    return TimedMessenger(cfg, state, clock=clock), clock, state


def _chat(m, n, channel="chan"):
    for _ in range(n):
        m.record_chat(channel)


def test_waits_for_interval_and_activity():
    m, clock, _ = _messenger()
    _chat(m, 3)
    assert m.due_message("chan") is None  # interval not reached yet

    clock.now += 600
    assert m.due_message("chan") == "a"
    assert m.due_message("chan") is None  # timer reset

    clock.now += 600
    _chat(m, 2)
    assert m.due_message("chan") is None  # not enough chat
    _chat(m, 1)
    assert m.due_message("chan") == "b"  # rotates

    clock.now += 600
    _chat(m, 3)
    assert m.due_message("chan") == "a"  # wraps around


def test_channels_are_independent():
    m, clock, _ = _messenger()
    _chat(m, 3, "one")
    m.record_chat("two")
    clock.now += 600
    assert m.due_message("one") == "a"
    assert m.due_message("two") is None


def test_paused_bot_posts_nothing():
    m, clock, state = _messenger()
    _chat(m, 3)
    clock.now += 600
    state.settings("chan").enabled = False
    assert m.due_message("chan") is None


def test_no_messages_means_disabled():
    m, clock, _ = _messenger(messages=())
    assert not m.enabled
    _chat(m, 10)
    clock.now += 6000
    assert m.due_message("chan") is None


# ---------------- chat listeners ----------------


@pytest.mark.asyncio
async def test_chat_listeners_skip_the_bots_own_messages(tmp_path):
    bot = EventSubChatBot("cid", "tok", "42", ["chan"], log_directory=str(tmp_path))
    seen = []
    bot.chat_listeners.append(seen.append)

    base = {
        "broadcaster_user_login": "chan",
        "broadcaster_user_id": "1",
        "chatter_user_login": "x",
        "message": {"text": "hello"},
    }
    await bot._on_chat_message({**base, "chatter_user_id": "7"})
    await bot._on_chat_message({**base, "chatter_user_id": "42"})  # the bot

    assert seen == ["chan"]
