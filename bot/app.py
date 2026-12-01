# bot/app.py
from __future__ import annotations

import asyncio
import contextlib
import inspect
import signal
from collections.abc import Awaitable, Callable

from bot.bootstrap import (
    ACCESS_TOKEN,
    BOT_USER_ID,
    CLIENT_ID,
    CLIENT_SECRET,
    DASHBOARD_LAN,
    DASHBOARD_PORT,
    DASHBOARD_TOKEN,
    ENV_PATH,
    INITIAL_CHANNELS,
    LOG_DIR,
    PREFIXES,
    REFRESH_TOKEN,
    RUN_WHEN_LIVE,
    channel_state,
    customizations,
    moderator,
    recap_command,
    require_settings,
    timed_messenger,
)
from bot.channel_state import SETTINGS_PATH
from bot.dashboard import Dashboard
from bot.eventsub_bot import EventSubChatBot
from bot.handlers import fit_chat_message, handle_chat_message
from bot.moderation import badges_from_event


def _make_command_bridge(bot: EventSubChatBot) -> Callable[[dict], Awaitable[None]]:
    """Create a coroutine that adapts EventSub events to the command handler.

    The bridge extracts safe fields from the EventSub 'channel.chat.message' event
    and delegates to `handle_chat_message`. Any missing-key issues are logged and
    ignored (to avoid crashing the WS loop on malformed frames).

    Args:
        bot: The active EventSubChatBot instance.

    Returns:
        Coroutine function accepting a raw EventSub event dict.
    """

    async def _bridge(event: dict) -> None:
        try:
            channel_login = event["broadcaster_user_login"]
            broadcaster_id = event["broadcaster_user_id"]
            user_login = event["chatter_user_login"]
            text = event["message"]["text"]
        except KeyError as e:
            # Be resilient to upstream schema changes or partial events
            print(f"[bridge] Missing key in event payload: {e!s}. Event: {event}")
            return

        badges = badges_from_event(event)

        await handle_chat_message(
            broadcaster_id=broadcaster_id,
            channel_login=channel_login,
            user_login=user_login,
            text=text,
            api_send=bot.send_message,
            suppress_when_live=getattr(bot, "_suppress_when_live", True),
            is_live_fn=bot.is_channel_live,
            badges=badges,
        )

    return _bridge


def build_bot() -> EventSubChatBot:
    """Construct and configure the EventSubChatBot from loaded env values."""
    bot = EventSubChatBot(
        client_id=CLIENT_ID,
        access_token=ACCESS_TOKEN,
        bot_user_id=BOT_USER_ID,
        channel_logins=list(INITIAL_CHANNELS or ["riotgames"]),
        log_directory=LOG_DIR or "logs",
        active=True,
        prefixes=PREFIXES or ("$",),
        suppress_when_live=not RUN_WHEN_LIVE,
        refresh_token=REFRESH_TOKEN,
        client_secret=CLIENT_SECRET,
        env_path=ENV_PATH,
    )

    # Attach the command bridge the WS handler will call.
    bot._command_bridge = _make_command_bridge(bot)
    # Count viewer messages so timed messages only post while chat is active.
    bot.chat_listeners.append(timed_messenger.record_chat)
    # $recap labels the bot's own messages. (Customizations keeps its list of
    # timed messages to leave out up to date.)
    recap_command.bot_login_fn = lambda: bot.bot_login
    # Rule-based moderation (does nothing while MODERATION_MODE is off)
    bot.moderator = moderator
    return bot


async def _run_bot(bot: EventSubChatBot) -> None:
    """Run the bot plus background jobs (timed messages) until it stops."""

    def send(broadcaster_id: str, message: str) -> None:
        bot.send_message(broadcaster_id, BOT_USER_ID, fit_chat_message(message))

    timed = asyncio.create_task(timed_messenger.run(lambda: bot._login_to_id, send))
    dashboard = await _start_dashboard(bot)
    try:
        await bot.start()
    finally:
        timed.cancel()
        if dashboard is not None:
            await dashboard.stop()


async def _start_dashboard(bot: EventSubChatBot) -> Dashboard | None:
    """Start the settings page if DASHBOARD_PORT is set; never stops the bot."""
    if not DASHBOARD_PORT:
        return None
    dashboard = Dashboard(
        channel_state,
        lambda: bot.channel_logins,
        DASHBOARD_PORT,
        token=DASHBOARD_TOKEN or None,
        customizations=customizations,
        manager=bot,
        lan=DASHBOARD_LAN,
    )
    try:
        await dashboard.start()
    except OSError as e:
        print(
            f"[dashboard] Couldn't start the settings page on port {DASHBOARD_PORT} "
            f"({e}). Is another program using it? The bot runs without the page."
        )
        return None
    if not DASHBOARD_LAN:
        print(f"[dashboard] Settings page (only from this computer): {dashboard.url}")
        return dashboard
    print(f"[dashboard] Settings page on this computer: {dashboard.url}")
    for url in dashboard.lan_urls():
        print(f"[dashboard] From other devices on your network: {url}")
    print(
        "[dashboard] DASHBOARD_LAN is on: anyone on your network with the link can "
        "change settings, and the connection isn't encrypted. Only use it on a "
        "network you trust."
    )
    return dashboard


async def _run_with_signals(coro: Awaitable[None]) -> None:
    """Run a coroutine until completion, handling Ctrl+C/SIGTERM gracefully."""
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _request_stop(*_: object) -> None:
        stop_event.set()

    # Best-effort signal handling (SIGTERM not on Windows Git Bash sometimes)
    with contextlib.ExitStack() as stack:
        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is None:
                continue
            try:
                loop.add_signal_handler(sig, _request_stop)
                stack.callback(loop.remove_signal_handler, sig)
            except NotImplementedError:
                # Windows without Proactor or environments that don’t support signals
                pass

        task = asyncio.create_task(coro)

        # Wait for either the task to finish or a stop signal
        done, pending = await asyncio.wait(
            {task, asyncio.create_task(stop_event.wait())},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if stop_event.is_set():
            # If we received a stop signal, cancel the main task
            for t in pending:
                t.cancel()
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


def run() -> None:
    """Entry point used by main.py."""
    require_settings()
    # Load settings changed earlier (from chat or the settings page) and save new ones.
    channel_state.use_save_file(SETTINGS_PATH)
    bot = build_bot()

    # Sanity check: ensure start is async
    if not inspect.iscoroutinefunction(bot.start):
        raise TypeError("bot.start must be defined as `async def start(self):`")

    try:
        asyncio.run(_run_with_signals(_run_bot(bot)))
    except KeyboardInterrupt:
        # Redundant in most cases due to signal handling, but harmless.
        pass
    except asyncio.CancelledError:
        # Normal shutdown path when we cancel on signal.
        pass
    except Exception as e:
        # Print rich traceback and re-raise so CI tooling surfaces failures.
        import traceback

        print("[app] Unhandled exception during run():")
        traceback.print_exc()
        raise e
    finally:
        # Try to close the websocket cleanly
        with contextlib.suppress(Exception):
            asyncio.run(bot.stop())
