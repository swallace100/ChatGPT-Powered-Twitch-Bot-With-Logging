from __future__ import annotations

from typing import Awaitable, Callable, Iterable, Optional

from bot.channel_state import ChannelState
from bot.commands import CommandContext
from bot.bootstrap import registry, channel_state, BOT_USER_ID

import asyncio

# api_send: (broadcaster_id, sender_id, message) -> None
# is_live_fn: async (broadcaster_id) -> bool

# Twitch rejects chat messages longer than this.
TWITCH_MAX_MESSAGE_LEN = 500


def fit_chat_message(text: str, limit: int = TWITCH_MAX_MESSAGE_LEN) -> str:
    """Trim `text` to Twitch's message length limit, ending with an ellipsis."""
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


async def handle_chat_message(
    broadcaster_id: str,
    channel_login: str,
    user_login: str,
    text: str,
    api_send: Callable[[str, str, str], None],
    suppress_when_live: bool,
    is_live_fn: Callable[[str], Awaitable[bool]],
    badges: Iterable[str] = (),
    state: ChannelState | None = None,
) -> None:
    """Parse a chat line and dispatch a command, sending a reply if produced.

    Args:
        broadcaster_id: Numeric Twitch user ID for the channel.
        channel_login: Channel login name (displayed in logs).
        user_login: The chatter’s login name.
        text: Full chat message.
        api_send: Callable used to send chat messages (bot.send_message).
        suppress_when_live: If True, do not run commands while the channel is live.
        is_live_fn: Async function to check live state for the broadcaster.
        badges: The chatter's Twitch badge set IDs (e.g. "moderator", "vip").
        state: Per-channel settings and cooldowns (defaults to the shared one).

    Notes:
        - This function is intentionally small: parsing/dispatch lives in `registry`.
        - Exceptions from command handlers are caught and logged so the WS loop
          continues running even if one command misbehaves.
    """
    if not text:
        return
    state = state or channel_state

    ctx = CommandContext(
        broadcaster_id=broadcaster_id,
        channel_login=channel_login,
        user_login=user_login,
        badges=frozenset(badges),
    )

    cmd, _ = registry.parse(text)
    is_mod_command = registry.is_mod_only(cmd)

    # Mod commands skip the pause, cooldown and live checks so mods can
    # always control the bot.
    if not is_mod_command:
        if not state.settings(channel_login).enabled:
            return
        if not state.is_ready(channel_login, user_login):
            return
        if suppress_when_live and await is_live_fn(broadcaster_id):
            print(f"#{channel_login} is live — command suppressed.")
            return

    try:
        reply: Optional[str] = await registry.dispatch(ctx, text)
    except Exception as e:
        # Never let a bad handler take down the socket loop
        print(f"[handlers] Command dispatch error: {e!r}")
        return

    if reply:
        try:
            await asyncio.to_thread(
                api_send, broadcaster_id, BOT_USER_ID, fit_chat_message(reply)
            )
            if not is_mod_command:
                state.mark_used(channel_login, user_login)
        except Exception as e:
            print(f"[handlers] Failed to send message: {e!r}")
