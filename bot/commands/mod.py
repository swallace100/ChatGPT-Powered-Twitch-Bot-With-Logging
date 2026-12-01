"""Mod-only commands for controlling the bot in a channel.

Only moderators and the broadcaster can run these; viewers are ignored. They
work even while the bot is paused or on cooldown. Changes apply to the channel
they were typed in and are saved, so they still apply after a restart.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from bot.channel_state import (
    ACCESS_MODES,
    MAX_COOLDOWN_SECONDS,
    MODERATION_MODES,
    ChannelState,
)

from .registry import CommandContext, CommandRegistry

# Public mod command names, in the order `modhelp` lists them.
MOD_COMMANDS: tuple[str, ...] = (
    "bot",
    "cooldown",
    "images",
    "recapmode",
    "modmode",
    "reload",
    "modhelp",
)


class _Summary(Protocol):
    def chat_message(self) -> str: ...


_WHO = {"off": "turned off", "on": "on for everyone", "mods": "on for mods and VIPs"}

_ON = {"on", "enable", "resume", "start"}
_OFF = {"off", "disable", "pause", "stop"}


def _fmt_seconds(n: float) -> str:
    return f"{n:g}s"


class ModCommands:
    """Implements the mod-only control commands.

    Args:
        state: Per-channel settings shared with the rest of the bot.
        prefix: Command prefix shown in replies (e.g. "$" or "!").
    """

    def __init__(
        self,
        state: ChannelState,
        prefix: str = "$",
        reload: Callable[[], _Summary] | None = None,
    ) -> None:
        self.state = state
        self.prefix = prefix
        self._reload = reload

    async def bot(self, ctx: CommandContext, arg: str) -> str | None:
        """Pause or resume the bot's regular commands: bot on|off."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in _ON:
            self.state.update(ctx.channel_login, {"enabled": True})
            return "✅ Bot resumed."
        if choice in _OFF:
            self.state.update(ctx.channel_login, {"enabled": False})
            return f"💤 Bot paused. Mods can use {self.prefix}bot on to resume."
        status = "on" if s.enabled else "paused"
        return f"🤖 Bot is {status}. Use {self.prefix}bot on|off."

    async def cooldown(self, ctx: CommandContext, arg: str) -> str | None:
        """Show or set cooldowns: cooldown [user|recap] <seconds>."""
        s = self.state.settings(ctx.channel_login)
        parts = arg.lower().split()
        usage = (
            f"⏱️ Cooldown {_fmt_seconds(s.cooldown_seconds)}, per viewer "
            f"{_fmt_seconds(s.user_cooldown_seconds)}, recap "
            f"{_fmt_seconds(s.recap_cooldown_seconds)}. Use {self.prefix}cooldown "
            f"[user|recap] <seconds>."
        )
        if not parts:
            return usage

        kind = parts[0] if parts[0] in ("user", "recap") else "channel"
        value = parts[1] if kind != "channel" and len(parts) > 1 else parts[0]
        try:
            seconds = float(value)
        except ValueError:
            return usage
        if not 0 <= seconds <= MAX_COOLDOWN_SECONDS:
            return f"⏱️ Pick a value from 0 to {MAX_COOLDOWN_SECONDS} seconds."

        if kind == "user":
            self.state.update(ctx.channel_login, {"user_cooldown_seconds": seconds})
            return f"⏱️ Per-viewer cooldown set to {_fmt_seconds(seconds)}."
        if kind == "recap":
            self.state.update(ctx.channel_login, {"recap_cooldown_seconds": seconds})
            return f"⏱️ Recap cooldown set to {_fmt_seconds(seconds)}."
        self.state.update(ctx.channel_login, {"cooldown_seconds": seconds})
        return f"⏱️ Channel cooldown set to {_fmt_seconds(seconds)}."

    async def images(self, ctx: CommandContext, arg: str) -> str | None:
        """Show or set who can use the image command: images off|on|mods."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in ACCESS_MODES:
            self.state.update(ctx.channel_login, {"images_mode": choice})
            return f"🖼️ Images {_WHO[choice]}."
        return f"🖼️ Images are {s.images_mode}. " f"Use {self.prefix}images off|on|mods."

    async def recapmode(self, ctx: CommandContext, arg: str) -> str | None:
        """Show or set who can use the recap command: recapmode off|on|mods."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in ACCESS_MODES:
            self.state.update(ctx.channel_login, {"recap_mode": choice})
            return f"📝 Recaps {_WHO[choice]}."
        return f"📝 Recaps are {s.recap_mode}. Use {self.prefix}recapmode off|on|mods."

    async def modmode(self, ctx: CommandContext, arg: str) -> str | None:
        """Show or set auto-moderation: modmode off|flag|on."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in MODERATION_MODES:
            self.state.update(ctx.channel_login, {"moderation_mode": choice})
            what = {
                "off": "turned off",
                "flag": "flagging only (logged, nothing removed)",
                "on": "on (rule-breaking messages are removed)",
            }[choice]
            return f"🛡️ Auto-moderation {what}."
        return (
            f"🛡️ Auto-moderation is {s.moderation_mode}. "
            f"Use {self.prefix}modmode off|flag|on."
        )

    async def reload(self, ctx: CommandContext, arg: str) -> str | None:
        """Reload the customization files from resources/ without restarting."""
        if self._reload is None:
            return "🔄 Reloading isn't available."
        return self._reload().chat_message()

    async def modhelp(self, ctx: CommandContext, arg: str) -> str | None:
        """List the mod commands."""
        p = self.prefix
        return (
            f"🛡️ Mod commands: {p}bot on|off, {p}cooldown [user|recap] <s>, "
            f"{p}images off|on|mods, {p}recapmode off|on|mods, "
            f"{p}modmode off|flag|on, {p}reload"
        )


def register_mod_commands(
    registry: CommandRegistry,
    state: ChannelState,
    reload: Callable[[], _Summary] | None = None,
) -> ModCommands:
    """Register the mod-only commands on a registry.

    Args:
        reload: Reloads the customization files and returns a summary with a
            `chat_message()`; used by the reload command.
    """
    cmds = ModCommands(state, prefix=registry.prefixes[0], reload=reload)
    for name in MOD_COMMANDS:
        registry.register(name, getattr(cmds, name), mod_only=True)
    return cmds
