"""Settings page for the person running the bot.

A small web server, run inside the bot, that shows each channel's settings and
lets you change them: the same settings mod commands change in chat. Both go
through `ChannelState.update()`, so the page and chat always agree, and changes
are saved.

The page also edits the customization files (personality, text commands, timed
messages and moderation rules) through `Customizations`, which checks, saves and
applies them without a restart.

Security: the server only listens on this computer (127.0.0.1). Each start makes
a new secret key, and the bot prints a link containing it. Opening that link
stores the key in a cookie; every other request without it gets a 401.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from aiohttp import web

from bot.channel_state import (
    ACCESS_MODES,
    MAX_COOLDOWN_SECONDS,
    MODERATION_MODES,
    ChannelState,
)
from bot.customization import CustomizationError
from bot.customizer import Customizations

STATIC_DIR = Path(__file__).with_name("static")
COOKIE_NAME = "bot_dashboard"
# Host names the page may be opened under. Checking the Host header blocks
# "DNS rebinding", where another website points its own name at 127.0.0.1.
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

_STATIC_FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}

_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

_NO_ACCESS_PAGE = (
    "<!DOCTYPE html><meta charset='utf-8'><title>Bot settings</title>"
    "<p style='font-family:system-ui;margin:2rem'>To open the settings page, use the "
    "link the bot printed in its console when it started. The link changes each "
    "time the bot starts.</p>"
)


class Dashboard:
    """Serves the settings page and its small JSON API.

    Args:
        state: Per-channel settings shared with the rest of the bot.
        channels: Returns the channels the bot is in (lowercase logins).
        port: Port to listen on.
        host: Address to listen on. Keep it 127.0.0.1 unless you know why not.
        token: Secret key for the page; a new random one if not given.
        customizations: The customization files; None hides that part of the page.
    """

    def __init__(
        self,
        state: ChannelState,
        channels: Callable[[], Iterable[str]],
        port: int,
        host: str = "127.0.0.1",
        token: str | None = None,
        customizations: Customizations | None = None,
    ) -> None:
        self.state = state
        self.customizations = customizations
        self._channels = channels
        self.port = port
        self.host = host
        self.token = token or secrets.token_urlsafe(24)
        self._runner: web.AppRunner | None = None

    @property
    def url(self) -> str:
        """The link to open the page, including the secret key."""
        return f"http://localhost:{self.port}/?token={self.token}"

    # ---- server lifecycle ----

    def make_app(self) -> web.Application:
        """Build the aiohttp application (used directly by tests)."""
        app = web.Application(middlewares=[self._guard], client_max_size=256 * 1024)
        app.router.add_get("/", self._static)
        app.router.add_get("/app.js", self._static)
        app.router.add_get("/style.css", self._static)
        app.router.add_get("/api/settings", self._get_settings)
        app.router.add_patch("/api/channels/{channel}", self._patch_channel)
        app.router.add_post("/api/channels/{channel}/reset", self._reset_channel)
        app.router.add_get("/api/customization", self._get_customization)
        app.router.add_put("/api/customization/{kind}", self._save_customization)
        app.router.add_post("/api/customization/reload", self._reload_customization)
        return app

    async def start(self) -> None:
        """Start listening. Raises OSError if the port is already in use."""
        runner = web.AppRunner(self.make_app(), access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, self.host, self.port).start()
        except OSError:
            await runner.cleanup()
            raise
        self._runner = runner

    async def stop(self) -> None:
        """Stop the server if it is running."""
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # ---- access control ----

    def _has_token(self, value: str | None) -> bool:
        return bool(value) and secrets.compare_digest(value, self.token)

    @web.middleware
    async def _guard(self, request: web.Request, handler: Any) -> web.StreamResponse:
        if request.url.host not in LOCAL_HOSTS:
            return self._secure(
                web.Response(status=403, text="Open the page at localhost.")
            )

        # Opening the printed link: keep the key in a cookie and drop it from the URL.
        if request.path == "/" and "token" in request.query:
            if not self._has_token(request.query.get("token")):
                return self._secure(
                    web.Response(
                        status=401, text=_NO_ACCESS_PAGE, content_type="text/html"
                    )
                )
            response = web.Response(status=302, headers={"Location": "/"})
            response.set_cookie(
                COOKIE_NAME, self.token, httponly=True, samesite="Strict", path="/"
            )
            return self._secure(response)

        if not self._has_token(request.cookies.get(COOKIE_NAME)):
            if request.path.startswith("/api/"):
                response = web.json_response({"error": "Not signed in."}, status=401)
            else:
                response = web.Response(
                    status=401, text=_NO_ACCESS_PAGE, content_type="text/html"
                )
            return self._secure(response)

        # Changes must be sent as JSON: a plain HTML form on another site can't do that.
        if request.method != "GET" and request.content_type != "application/json":
            return self._secure(web.json_response({"error": "Send JSON."}, status=415))

        return self._secure(await handler(request))

    @staticmethod
    def _secure(response: web.StreamResponse) -> web.StreamResponse:
        response.headers.update(_SECURITY_HEADERS)
        return response

    # ---- handlers ----

    async def _static(self, request: web.Request) -> web.Response:
        name, content_type = _STATIC_FILES[request.path]
        text = (STATIC_DIR / name).read_text(encoding="utf-8")
        return web.Response(text=text, content_type=content_type)

    def _channel_list(self) -> list[str]:
        return list(dict.fromkeys(c.lower() for c in self._channels()))

    def _channel_json(self, channel: str) -> dict[str, Any]:
        return {
            "name": channel,
            "settings": asdict(self.state.settings(channel)),
            "changed": sorted(self.state.changed(channel)),
        }

    def _known_channel(self, request: web.Request) -> str | None:
        """Return the channel named in the URL, or None if the bot isn't in it."""
        channel = request.match_info["channel"].lower()
        return channel if channel in self._channel_list() else None

    @staticmethod
    def _not_found() -> web.Response:
        return web.json_response({"error": "The bot isn't in that channel."}, status=404)

    async def _get_settings(self, request: web.Request) -> web.Response:
        return web.json_response(
            {
                "channels": [self._channel_json(c) for c in self._channel_list()],
                "defaults": asdict(self.state.defaults),
                "options": {
                    "access_modes": list(ACCESS_MODES),
                    "moderation_modes": list(MODERATION_MODES),
                    "max_cooldown": MAX_COOLDOWN_SECONDS,
                },
            }
        )

    async def _patch_channel(self, request: web.Request) -> web.Response:
        channel = self._known_channel(request)
        if channel is None:
            return self._not_found()
        try:
            changes = await request.json()
        except ValueError:
            return web.json_response({"error": "That isn't valid JSON."}, status=400)
        if not isinstance(changes, dict) or not changes:
            return web.json_response(
                {"error": "Send the settings to change."}, status=400
            )
        try:
            self.state.update(channel, changes)
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        print(f"[dashboard] {channel}: changed {', '.join(sorted(changes))}")
        return web.json_response(self._channel_json(channel))

    async def _reset_channel(self, request: web.Request) -> web.Response:
        channel = self._known_channel(request)
        if channel is None:
            return self._not_found()
        self.state.reset(channel)
        print(f"[dashboard] {channel}: reset to the defaults")
        return web.json_response(self._channel_json(channel))

    # ---- customization files ----

    @staticmethod
    def _customization_json(c: Customizations) -> dict[str, Any]:
        return {**c.snapshot(), "prefix": c.registry.prefixes[0]}

    async def _get_customization(self, request: web.Request) -> web.Response:
        if self.customizations is None:
            return web.json_response({"available": False})
        return web.json_response(
            {"available": True, **self._customization_json(self.customizations)}
        )

    async def _save_customization(self, request: web.Request) -> web.Response:
        c = self.customizations
        if c is None:
            return web.json_response({"error": "Not available."}, status=404)
        savers = {
            "personality": lambda body: c.save_personality(
                body.get("text") if isinstance(body, dict) else None
            ),
            "commands": c.save_commands,
            "timed_messages": c.save_timed_messages,
            "moderation": c.save_moderation,
        }
        kind = request.match_info["kind"]
        if kind not in savers:
            return web.json_response({"error": "Unknown file."}, status=404)
        try:
            body = await request.json()
        except ValueError:
            return web.json_response({"error": "That isn't valid JSON."}, status=400)
        try:
            savers[kind](body)
        except CustomizationError as e:
            return web.json_response({"error": str(e)}, status=400)
        except OSError as e:
            return web.json_response(
                {"error": f"Couldn't save the file: {e}"}, status=500
            )
        print(f"[dashboard] saved {kind}")
        return web.json_response(self._customization_json(c))

    async def _reload_customization(self, request: web.Request) -> web.Response:
        c = self.customizations
        if c is None:
            return web.json_response({"error": "Not available."}, status=404)
        result = c.reload()
        return web.json_response(
            {
                "message": result.chat_message(),
                "errors": result.errors,
                "customization": self._customization_json(c),
            }
        )
