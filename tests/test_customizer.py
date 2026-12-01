"""Reloading and saving the customization files while the bot runs."""

import json

import pytest

from bot.channel_state import ChannelState
from bot.commands import (
    CommandContext,
    CommandRegistry,
)
from bot.customization import CustomizationError, TimedMessagesConfig
from bot.timed_messages import TimedMessenger

MOD = CommandContext(
    broadcaster_id="1",
    channel_login="chan",
    user_login="mod",
    badges=frozenset({"moderator"}),
)
VIEWER = CommandContext(broadcaster_id="1", channel_login="chan", user_login="viewer")


def write(path, data):
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)


async def reply(c, text, ctx=VIEWER):
    return await c.registry.dispatch(ctx, text)


# ---------------- startup and reload ----------------


async def test_load_all_applies_every_file(custom, custom_paths):
    write(custom_paths.personality, "You are Sprocket.")
    write(custom_paths.commands, {"discord": "Join {user}!"})
    write(custom_paths.timed_messages, {"messages": ["Follow!"], "interval_minutes": 5})
    write(custom_paths.moderation, {"blocked_words": ["badword"]})
    custom.load_all()

    assert custom.llm.personality == "You are Sprocket."
    assert await reply(custom, "$discord") == "Join viewer!"
    assert custom.timed.config.messages == ["Follow!"]
    assert custom.recap.skip_bot_texts == ["Follow!"]
    assert custom.moderator.rules.blocked_words == ["badword"]


def test_load_all_still_stops_the_bot_on_a_mistake(custom, custom_paths):
    write(custom_paths.commands, "{not json")
    with pytest.raises(CustomizationError):
        custom.load_all()


async def test_reload_picks_up_changes(custom, custom_paths):
    write(custom_paths.commands, {"discord": "old"})
    custom.load_all()

    write(custom_paths.commands, {"socials": "new"})
    write(custom_paths.moderation, {"blocked_words": ["nope"]})
    result = custom.reload()

    assert result.errors == {}
    assert await reply(custom, "$socials") == "new"
    assert await reply(custom, "$discord") is None  # removed from the file
    assert await reply(custom, "$joke") is not None  # built-ins are untouched
    assert custom.moderator.check(
        "chan", "viewer", {"message": {"text": "say nope"}}
    )  # new rule
    assert "1 text command" in result.chat_message()


async def test_reload_keeps_the_old_version_of_a_broken_file(custom, custom_paths):
    write(custom_paths.commands, {"discord": "still here"})
    custom.load_all()

    write(custom_paths.commands, "{broken")
    write(custom_paths.personality, "New personality")
    result = custom.reload()

    assert "commands.json" in result.errors
    assert await reply(custom, "$discord") == "still here"
    assert custom.llm.personality == "New personality"  # other files still reload
    message = result.chat_message()
    assert "personality" in message and "kept as before" in message


def test_deleting_a_file_goes_back_to_the_defaults(custom, custom_paths):
    write(custom_paths.personality, "From the file")
    write(custom_paths.timed_messages, {"messages": ["Hi"]})
    custom.load_all()

    custom_paths.personality.unlink()
    custom_paths.timed_messages.unlink()
    custom.reload()

    assert custom.llm.personality == "env line"
    assert custom.timed.config.messages == []


async def test_reload_command_is_mod_only(custom, custom_paths):
    write(custom_paths.commands, {"discord": "hi"})
    assert await reply(custom, "$reload") is None
    out = await reply(custom, "$reload", MOD)
    assert out.startswith("🔄 Reloaded:")
    assert await reply(custom, "$discord") == "hi"


async def test_modhelp_lists_reload(custom):
    assert "$reload" in await reply(custom, "$modhelp", MOD)


# ---------------- saving from the settings page ----------------


async def test_save_commands_writes_and_applies(custom, custom_paths):
    custom.save_commands({"$Discord": "Join us", "hug": "{user} hugs chat"})

    assert json.loads(custom_paths.commands.read_text()) == {
        "discord": "Join us",
        "hug": "{user} hugs chat",
    }
    assert await reply(custom, "$hug") == "viewer hugs chat"


@pytest.mark.parametrize("name", ["joke", "bot", "reload"])
def test_save_commands_refuses_built_in_names(custom, custom_paths, name):
    with pytest.raises(CustomizationError, match="built-in"):
        custom.save_commands({name: "nope"})
    assert not custom_paths.commands.exists()


def test_save_commands_can_keep_existing_text_commands(custom):
    custom.save_commands({"discord": "v1"})
    custom.save_commands({"discord": "v2"})  # its own name isn't "taken"
    assert custom.commands == {"discord": "v2"}


def test_save_commands_refuses_bad_names_without_writing(custom, custom_paths):
    with pytest.raises(CustomizationError, match="isn't a valid command name"):
        custom.save_commands({"two words": "x"})
    assert not custom_paths.commands.exists()


def test_save_personality_and_clear_it(custom, custom_paths):
    custom.save_personality("  You are Sprocket.  ")
    assert custom_paths.personality.read_text() == "You are Sprocket.\n"
    assert custom.llm.personality == "You are Sprocket."
    assert custom.snapshot()["personality"]["source"] == "file"

    custom.save_personality("")
    assert not custom_paths.personality.exists()
    assert custom.llm.personality == "env line"
    assert custom.snapshot()["personality"]["source"] == "env"


def test_save_personality_too_long(custom):
    with pytest.raises(CustomizationError, match="under 2000"):
        custom.save_personality("x" * 2001)


def test_save_timed_messages(custom, custom_paths):
    custom.save_timed_messages(
        {"interval_minutes": 10, "min_chat_messages": 3, "messages": ["Follow!"]}
    )
    assert json.loads(custom_paths.timed_messages.read_text())["messages"] == ["Follow!"]
    assert custom.timed.config.interval_minutes == 10
    assert custom.recap.skip_bot_texts == ["Follow!"]

    with pytest.raises(CustomizationError, match="at least 1"):
        custom.save_timed_messages({"interval_minutes": 0, "messages": []})
    assert custom.timed.config.interval_minutes == 10


def test_save_moderation_round_trips(custom, custom_paths):
    rules = custom.snapshot()["moderation"]
    rules["action"] = "timeout"
    rules["links"]["allow"] = ["twitch.tv"]
    rules["blocked_words"] = ["spoiler"]
    custom.save_moderation(rules)

    assert json.loads(custom_paths.moderation.read_text()) == rules
    assert custom.snapshot()["moderation"] == rules
    assert custom.moderator.check("chan", "v", {"message": {"text": "no SPOILER please"}})


def test_save_moderation_refuses_bad_values(custom, custom_paths):
    with pytest.raises(CustomizationError, match="action"):
        custom.save_moderation({"action": "ban"})
    assert not custom_paths.moderation.exists()


def test_registry_unregister():
    reg = CommandRegistry()

    async def handler(ctx, arg):
        return "x"

    reg.register("temp", handler, mod_only=True)
    reg.unregister("TEMP")
    reg.unregister("never-registered")
    assert not reg.has("temp") and not reg.is_mod_only("temp")


def test_timed_messages_added_later_are_posted():
    clock = {"t": 0.0}
    timed = TimedMessenger(
        TimedMessagesConfig(), ChannelState(), clock=lambda: clock["t"]
    )
    timed.record_chat("chan")
    assert timed.due_message("chan") is None

    timed.config = TimedMessagesConfig(
        messages=["Hi"], interval_minutes=1, min_chat_messages=0
    )
    clock["t"] = 61
    assert timed.due_message("chan") == "Hi"
