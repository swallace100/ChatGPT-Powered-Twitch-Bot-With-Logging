import asyncio

import pytest

from bot.commands import CommandContext, CommandRegistry, register_builtins
from bot.eventsub_bot import EventSubChatBot
from bot.handlers import TWITCH_MAX_MESSAGE_LEN, fit_chat_message, handle_chat_message


def _bot(tmp_path):
    return EventSubChatBot(
        client_id="cid",
        access_token="token",
        bot_user_id="42",
        channel_logins=["chan"],
        log_directory=str(tmp_path),
    )


def _event(text, channel="chan"):
    return {
        "broadcaster_user_login": channel,
        "broadcaster_user_id": "1",
        "chatter_user_login": "viewer",
        "message": {"text": text},
    }


def _log_text(tmp_path):
    return "".join(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.txt"))


# ---- chat is logged during cooldown ----


@pytest.mark.asyncio
async def test_messages_are_logged_while_on_cooldown(tmp_path):
    bot = _bot(tmp_path)
    bot.set_active(False)  # commands off; chat should still be logged

    await bot._on_chat_message(_event("hello during cooldown"))

    assert "viewer: hello during cooldown" in _log_text(tmp_path)


# ---- slow commands don't block chat ----


@pytest.mark.asyncio
async def test_slow_command_does_not_block_chat(tmp_path):
    bot = _bot(tmp_path)
    release = asyncio.Event()
    calls = []

    async def slow_bridge(event):
        calls.append(event["message"]["text"])
        await release.wait()

    bot._command_bridge = slow_bridge

    await asyncio.wait_for(bot._on_chat_message(_event("$joke")), timeout=1)
    # Chat keeps flowing and is logged while the command is still running
    await asyncio.wait_for(bot._on_chat_message(_event("still chatting")), timeout=1)
    # A second command in the same channel is skipped while the first runs
    await bot._on_chat_message(_event("$trivia"))
    await asyncio.sleep(0)

    assert calls == ["$joke"]
    assert "viewer: still chatting" in _log_text(tmp_path)

    release.set()
    await asyncio.gather(*bot._tasks)
    assert not bot._busy_channels

    # Once finished, the channel accepts commands again
    await bot._on_chat_message(_event("$trivia"))
    await asyncio.gather(*bot._tasks)
    assert calls == ["$joke", "$trivia"]


@pytest.mark.asyncio
async def test_non_commands_skip_dispatch(tmp_path):
    bot = _bot(tmp_path)
    calls = []

    async def bridge(event):
        calls.append(event)

    bot._command_bridge = bridge
    await bot._on_chat_message(_event("just chatting"))
    await asyncio.sleep(0)
    assert calls == []


# ---- replies fit Twitch's 500-character limit ----


def test_fit_chat_message_trims_long_text():
    out = fit_chat_message("x" * 800)
    assert len(out) == TWITCH_MAX_MESSAGE_LEN
    assert out.endswith("…")


def test_fit_chat_message_keeps_short_text():
    assert fit_chat_message("  hi  ") == "hi"


@pytest.mark.asyncio
async def test_long_reply_is_trimmed_before_sending(monkeypatch):
    from bot import bootstrap

    async def long_reply(ctx, text):
        return "y" * 900

    monkeypatch.setattr(bootstrap.registry, "dispatch", long_reply)
    sent = {}

    async def not_live(_):
        return False

    def api_send(bid, sid, msg):
        sent["msg"] = msg

    await handle_chat_message(
        broadcaster_id="b1",
        channel_login="chan",
        user_login="user",
        text="$story",
        api_send=api_send,
        suppress_when_live=False,
        is_live_fn=not_live,
    )
    assert len(sent["msg"]) == TWITCH_MAX_MESSAGE_LEN


# ---- help text uses the configured prefix ----


@pytest.mark.asyncio
async def test_about_and_inputs_use_configured_prefix(fake_ai):
    reg = CommandRegistry(prefixes=("!",))
    register_builtins(reg, fake_ai)
    ctx = CommandContext(broadcaster_id="b", channel_login="c", user_login="u")

    about = await reg.dispatch(ctx, "!about")
    inputs = await reg.dispatch(ctx, "!inputs")

    assert "!joke" in about and "$" not in about
    assert "!image" in inputs and "$" not in inputs
