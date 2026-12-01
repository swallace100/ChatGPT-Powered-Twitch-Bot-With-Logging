from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import pathlib
import re
import time
from collections.abc import Callable
from typing import Any

import websockets
from dotenv import set_key

from bot.twitch_auth import TwitchAuth

HELIX = "https://api.twitch.tv/helix"
WS_URL = "wss://eventsub.wss.twitch.tv/ws"
# Twitch logins: letters, digits or underscores, up to 25 characters.
CHANNEL_NAME = re.compile(r"^[a-z0-9_]{1,25}$")

# Reconnect backoff after a failed connection: 1s, 2s, 4s, … up to 60s.
RECONNECT_MIN_SECONDS = 1.0
RECONNECT_MAX_SECONDS = 60.0
# Extra wait beyond Twitch's keepalive timeout before treating the link as dead.
KEEPALIVE_GRACE_SECONDS = 10.0
WELCOME_TIMEOUT_SECONDS = 15.0
TOKEN_VALIDATE_INTERVAL_SECONDS = 60 * 60


class EventSubChatBot:
    """AI-powered Twitch bot that listens via EventSub WebSocket and replies via Helix.

    Responsibilities:
        - Resolve channel logins → broadcaster IDs.
        - Maintain a WebSocket session for EventSub notifications.
        - Subscribe to `channel.chat.message` per configured channel.
        - Log messages and delegate command handling via an injected bridge.
    """

    def __init__(
        self,
        client_id: str,
        access_token: str,
        bot_user_id: str,
        channel_logins: list[str],
        log_directory: str = "logs",
        active: bool = True,
        prefixes=("$",),
        suppress_when_live: bool = True,
        refresh_token: str = "",
        client_secret: str = "",
        env_path: str | None = None,
        connect: Callable[..., Any] = websockets.connect,
    ):
        self.client_id = client_id
        self.bot_user_id = str(bot_user_id)
        self.channel_logins = channel_logins
        self.log_dir = pathlib.Path(log_directory)
        self.prefixes = (
            tuple(prefixes) if isinstance(prefixes, (list, tuple)) else (prefixes,)
        )
        self._active = active
        self._suppress_when_live = suppress_when_live

        # Token handling: refreshes on 401 and saves new tokens to the env file
        self.auth = TwitchAuth(
            client_id=client_id,
            access_token=access_token,
            refresh_token=refresh_token,
            client_secret=client_secret,
            env_path=env_path,
        )

        # runtime state
        self._live_cache: dict[str, tuple[bool, float]] = {}

        # Command tasks run in the background so the WS loop keeps reading chat.
        self._tasks: set[asyncio.Task] = set()
        self._busy_channels: set[str] = set()
        # Called with the channel login for each viewer message (not the bot's own).
        self.chat_listeners: list[Callable[[str], None]] = []

        self._connect = connect
        self._ws: Any = None
        self._session_id: str | None = None
        self._session_ready = False
        self._stopping = False
        self._sub_ids: dict[str, str] = {}  # login -> subscription id
        self._login_to_id: dict[str, str] = {}  # login -> broadcaster user id
        self.bot_login: str = ""  # the bot account's login, resolved at startup
        # Optional bot.moderation.Moderator; set by the app.
        self.moderator: Any = None

    # ---------------- lifecycle ----------------

    async def start(self) -> None:
        """Check the token, resolve channels, then stay connected until stopped."""
        await asyncio.to_thread(self.auth.ensure_fresh)
        await asyncio.to_thread(self._resolve_logins_to_ids)
        if not self._login_to_id:
            raise RuntimeError("No valid channels to subscribe to.")

        validator = asyncio.create_task(self._validate_token_periodically())
        try:
            await self._run_forever()
        finally:
            validator.cancel()

    async def stop(self) -> None:
        """Stop reconnecting and close the websocket if open."""
        self._stopping = True
        if self._ws:
            await self._ws.close()
            self._ws = None

    # ---------------- control helpers ----------------

    def get_active(self) -> bool:
        """Return whether the bot is currently active."""
        return self._active

    def set_active(self, status: bool) -> None:
        """Enable/disable the bot’s message handling."""
        self._active = status
        print(f"Active set to {self._active}")

    # ---------------- connection management ----------------

    async def _run_forever(self) -> None:
        """Run websocket sessions, reconnecting with backoff when one fails."""
        backoff = RECONNECT_MIN_SECONDS
        while not self._stopping:
            self._session_ready = False
            try:
                await self._run_session()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self._stopping:
                    break
                if self._session_ready:
                    backoff = RECONNECT_MIN_SECONDS  # it was working; retry fast
                print(f"[ws] Connection lost ({e!r}). Reconnecting in {backoff:g}s…")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, RECONNECT_MAX_SECONDS)

    async def _open(self, url: str) -> tuple[Any, float]:
        """Connect to `url` and wait for Twitch's welcome message."""
        ws = await self._connect(url, ping_interval=None)
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=WELCOME_TIMEOUT_SECONDS)
            frame = json.loads(raw)
            if frame.get("metadata", {}).get("message_type") != "session_welcome":
                raise RuntimeError(f"Unexpected first message: {frame}")
        except BaseException:
            await ws.close()
            raise
        session = frame["payload"]["session"]
        self._session_id = session["id"]
        keepalive = float(session.get("keepalive_timeout_seconds") or 10)
        print(f"WS connected. session={self._session_id} keepalive={keepalive:g}s")
        return ws, keepalive

    async def _run_session(self) -> None:
        """Run one websocket session until it fails or the bot stops."""
        ws, keepalive = await self._open(WS_URL)
        self._ws = ws
        try:
            await self._subscribe_all()
            self._session_ready = True

            while not self._stopping:
                timeout = keepalive + KEEPALIVE_GRACE_SECONDS
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                except TimeoutError:
                    raise ConnectionError(
                        f"no message from Twitch in {timeout:g}s"
                    ) from None
                f = json.loads(raw)
                mtype = f.get("metadata", {}).get("message_type")

                if mtype == "session_keepalive":
                    continue
                if mtype == "session_reconnect":
                    # Twitch is moving us to another server. Subscriptions carry
                    # over; connect to the new URL before closing the old one.
                    url = f["payload"]["session"]["reconnect_url"]
                    print("[ws] Twitch requested a reconnect; switching servers…")
                    new_ws, keepalive = await self._open(url)
                    old, ws = ws, new_ws
                    self._ws = ws
                    await old.close()
                    continue
                if mtype == "revocation":
                    print(
                        "Subscription revoked:",
                        f.get("payload", {}).get("subscription"),
                    )
                    continue
                if mtype != "notification":
                    continue

                sub_type = f["payload"]["subscription"]["type"]
                if sub_type == "channel.chat.message":
                    await self._on_chat_message(f["payload"]["event"])
        finally:
            with contextlib.suppress(Exception):
                await ws.close()

    async def _subscribe_all(self) -> None:
        """Subscribe to chat for every channel; fail if none succeed."""
        ok = 0
        for login in list(self._login_to_id.keys()):
            try:
                await asyncio.to_thread(self._subscribe_chat_for, login)
                ok += 1
            except Exception as e:
                print(f"SUBSCRIBE ERROR for {login}: {e}")
        if not ok:
            raise RuntimeError("could not subscribe to any channel")

    async def _validate_token_periodically(self) -> None:
        """Validate the token hourly (Twitch asks apps to) and refresh if needed."""
        while True:
            await asyncio.sleep(TOKEN_VALIDATE_INTERVAL_SECONDS)
            try:
                await asyncio.to_thread(self.auth.ensure_fresh)
            except Exception as e:
                print(f"[auth] Token check failed: {e!r}")

    # ---------------- events ----------------

    async def _on_chat_message(self, event: dict) -> None:
        """Handle a single `channel.chat.message` event."""
        # expected fields:
        #   broadcaster_user_login, broadcaster_user_id
        #   chatter_user_login, chatter_user_id
        #   message: { text, fragments: [...] }
        try:
            channel_login = event["broadcaster_user_login"]
            broadcaster_id = event["broadcaster_user_id"]
            user_login = event["chatter_user_login"]
            text = event["message"]["text"]
        except KeyError as e:
            print(f"[on_chat_message] Missing key in event: {e!s}. Event: {event}")
            return

        print(f"[{channel_login} ({broadcaster_id})] {user_login}: {text}")

        # Always log, even while commands are on cooldown.
        self._log_message(channel_login, user_login, text)

        # Moderation: the check is instant; any Twitch calls run in the background.
        if self.moderator is not None:
            violation = self.moderator.review(event, self.bot_user_id)
            if violation:
                self._spawn(self.moderator.handle(event, violation, self))
                if self.moderator.acts_in(channel_login):
                    return  # message is being removed; don't count it or run it

        if str(event.get("chatter_user_id", "")) != self.bot_user_id:
            for listener in self.chat_listeners:
                listener(channel_login)

        if not self._active or not hasattr(self, "_command_bridge"):
            return
        if not text.startswith(self.prefixes):
            return  # not a command; nothing to dispatch
        if channel_login in self._busy_channels:
            return  # a command is already running in this channel

        # Run the command in the background so a slow AI reply doesn't stop
        # the bot from reading and logging chat in the meantime.
        self._busy_channels.add(channel_login)
        task = self._spawn(self._command_bridge(event))
        task.add_done_callback(lambda _: self._busy_channels.discard(channel_login))

    def _spawn(self, coro: Any) -> asyncio.Task:
        """Run `coro` in the background, keeping a reference and logging failures."""
        task = asyncio.create_task(coro)
        self._tasks.add(task)

        def _done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception():
                print(f"[bot] Background task failed: {t.exception()!r}")

        task.add_done_callback(_done)
        return task

    # ---------------- REST helpers & utilities ----------------

    def _resolve_logins_to_ids(self) -> None:
        """Resolve channel logins to IDs (and the bot's own login) via Helix /users."""
        if not self.channel_logins:
            self._login_to_id = {}
            return

        params = [("login", login) for login in self.channel_logins]
        params.append(("id", self.bot_user_id))
        r = self.auth.request("GET", f"{HELIX}/users", params=params, timeout=15)
        r.raise_for_status()
        data = r.json().get("data", [])
        wanted = {login.lower() for login in self.channel_logins}
        self._login_to_id = {
            u["login"].lower(): u["id"] for u in data if u["login"].lower() in wanted
        }
        for u in data:
            if str(u["id"]) == self.bot_user_id:
                self.bot_login = u["login"].lower()

        missing = [
            login for login in self.channel_logins if login not in self._login_to_id
        ]
        if missing:
            print(f"⚠️ Could not resolve these logins: {missing}")
        else:
            print(f"Resolved channels: {self._login_to_id}")

    def _subscribe_chat_for(self, login: str) -> None:
        """Create EventSub subscription for `channel.chat.message` for one channel."""
        bid = self._login_to_id.get(login)
        if not bid:
            return
        payload = {
            "type": "channel.chat.message",
            "version": "1",
            "condition": {
                "broadcaster_user_id": str(bid),
                "user_id": str(self.bot_user_id),
            },
            "transport": {"method": "websocket", "session_id": self._session_id},
        }
        r = self.auth.request(
            "POST",
            f"{HELIX}/eventsub/subscriptions",
            data=json.dumps(payload),
            timeout=15,
        )
        if r.status_code >= 400:
            print("SUBSCRIBE ERROR", login, r.status_code, r.text)
            r.raise_for_status()
        data = r.json()
        sub_id = data["data"][0]["id"]
        self._sub_ids[login] = sub_id
        print(f"✅ Subscribed to #{login} ({bid})")

    # ---------------- joining and leaving channels while running ----------------

    async def add_channel(self, login: str) -> str:
        """Join a channel now and add it to INITIAL_CHANNELS in the env file.

        Returns:
            A short message saying what happened (for the settings page).

        Raises:
            ValueError: with a message for the person, if the channel can't be added.
        """
        login = login.strip().lstrip("#").lower()
        if not CHANNEL_NAME.match(login):
            raise ValueError(
                "Twitch names are letters, numbers or underscores, up to 25 characters."
            )
        if login in self.channel_logins:
            raise ValueError(f"The bot is already in #{login}.")

        r = await asyncio.to_thread(
            self.auth.request,
            "GET",
            f"{HELIX}/users",
            params={"login": login},
            timeout=15,
        )
        r.raise_for_status()
        users = r.json().get("data", [])
        if not users:
            raise ValueError(f"There's no Twitch channel named {login}.")

        self._login_to_id[login] = users[0]["id"]
        if self._session_ready:
            try:
                await asyncio.to_thread(self._subscribe_chat_for, login)
            except Exception as e:
                del self._login_to_id[login]
                raise ValueError(
                    f"Twitch wouldn't let the bot read #{login}: {e}"
                ) from None
        # (If the bot is reconnecting, the next connection subscribes to it.)
        self.channel_logins.append(login)
        return self._save_channels(f"Joined #{login}.")

    async def remove_channel(self, login: str) -> str:
        """Leave a channel now and remove it from INITIAL_CHANNELS in the env file.

        The channel's chat logs and saved settings are kept.

        Raises:
            ValueError: if the bot isn't in the channel, or it's the last one.
        """
        login = login.strip().lstrip("#").lower()
        if login not in self.channel_logins:
            raise ValueError(f"The bot isn't in #{login}.")
        if len(self.channel_logins) == 1:
            raise ValueError("The bot needs at least one channel.")

        sub_id = self._sub_ids.pop(login, None)
        if sub_id:
            try:
                await asyncio.to_thread(
                    self.auth.request,
                    "DELETE",
                    f"{HELIX}/eventsub/subscriptions",
                    params={"id": sub_id},
                    timeout=15,
                )
            except Exception as e:
                # The subscription ends with this connection anyway.
                print(f"[channels] Couldn't unsubscribe from #{login}: {e!r}")
        self.channel_logins.remove(login)
        self._login_to_id.pop(login, None)
        print(f"[channels] Left #{login}")
        return self._save_channels(f"Left #{login}.")

    def _save_channels(self, done: str) -> str:
        """Write the channel list to INITIAL_CHANNELS; return `done` plus any caveat."""
        path = self.auth.env_path
        if path is None or not path.exists():
            return f"{done} Add it to INITIAL_CHANNELS to keep it after a restart."
        try:
            set_key(
                str(path),
                "INITIAL_CHANNELS",
                ",".join(self.channel_logins),
                quote_mode="never",
            )
        except OSError as e:
            print(f"[channels] Couldn't save INITIAL_CHANNELS to {path}: {e}")
            return f"{done} It couldn't be saved to {path.name}, so update INITIAL_CHANNELS there."
        return done

    def _log_message(self, channel: str, user: str, text: str) -> None:
        """Append a chat line to logs/<channel>/<YYYY-MM-DD>/<YYYY-MM-DD>.txt."""
        now = datetime.datetime.now()
        date_str = now.date().isoformat()
        time_str = now.strftime("%H:%M:%S")
        path = self.log_dir / channel / date_str
        path.mkdir(parents=True, exist_ok=True)
        file_path = path / f"{date_str}.txt"
        with file_path.open("a", encoding="utf-8") as f:
            f.write(f"{date_str} {time_str} {user}: {text}\n")

    async def _is_channel_live(self, broadcaster_id: str) -> bool:
        """Private live check with a 15s cache (Helix /streams)."""
        now = time.time()
        cached = self._live_cache.get(broadcaster_id)
        if cached and (now - cached[1] < 15):
            return cached[0]

        r = await asyncio.to_thread(
            self.auth.request,
            "GET",
            f"{HELIX}/streams",
            params={"user_id": broadcaster_id},
            timeout=10,
        )
        r.raise_for_status()
        is_live = bool(r.json().get("data"))
        self._live_cache[broadcaster_id] = (is_live, now)
        return is_live

    # ---- public wrapper for app/handlers ----

    async def is_channel_live(self, broadcaster_id: str) -> bool:
        """Public API: return whether the channel is currently live."""
        return await self._is_channel_live(broadcaster_id)

    def send_message(self, broadcaster_id: str, sender_id: str, message: str):
        """POST /chat/messages (requires user:write:chat)."""
        data = {
            "broadcaster_id": str(broadcaster_id),
            "sender_id": str(sender_id),
            "message": message,
        }
        r = self.auth.request("POST", f"{HELIX}/chat/messages", json=data, timeout=15)
        if r.status_code >= 400:
            print("SEND ERROR", r.status_code, r.text)
        r.raise_for_status()
        return r.json()

    # ---- moderation actions (need the bot to be a mod + moderator scopes) ----

    def _check_mod_response(self, r: Any, what: str) -> None:
        if r.status_code in (401, 403):
            raise PermissionError(
                f"Twitch refused to {what} ({r.status_code}). Make the bot a "
                f"moderator (/mod {self.bot_login or 'yourbot'}) and re-run "
                "`python get_tokens.py` to grant the moderator permissions."
            )
        r.raise_for_status()

    def delete_message(self, broadcaster_id: str, message_id: str) -> None:
        """DELETE /moderation/chat (requires moderator:manage:chat_messages)."""
        r = self.auth.request(
            "DELETE",
            f"{HELIX}/moderation/chat",
            params={
                "broadcaster_id": str(broadcaster_id),
                "moderator_id": self.bot_user_id,
                "message_id": message_id,
            },
            timeout=15,
        )
        self._check_mod_response(r, "delete a message")

    def timeout_user(
        self, broadcaster_id: str, user_id: str, seconds: int, reason: str
    ) -> None:
        """POST /moderation/bans with a duration (requires moderator:manage:banned_users)."""
        r = self.auth.request(
            "POST",
            f"{HELIX}/moderation/bans",
            params={
                "broadcaster_id": str(broadcaster_id),
                "moderator_id": self.bot_user_id,
            },
            json={
                "data": {
                    "user_id": str(user_id),
                    "duration": int(seconds),
                    "reason": reason[:500],
                }
            },
            timeout=15,
        )
        self._check_mod_response(r, "time out a user")
