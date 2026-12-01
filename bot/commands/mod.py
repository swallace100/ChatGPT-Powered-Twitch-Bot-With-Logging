"""Mod-only commands for controlling the bot in a channel.

Only moderators and the broadcaster can run these; viewers are ignored. They
work even while the bot is paused or on cooldown. Changes apply to the channel
they were typed in and last until the bot restarts.
"""

from __future__ import annotations

from typing import Optional

from bot.channel_state import IMAGES_MODES, MAX_COOLDOWN_SECONDS, ChannelState

from .registry import CommandContext, CommandRegistry

# Public mod command names, in the order `modhelp` lists them.
MOD_COMMANDS: tuple[str, ...] = ("bot", "cooldown", "images", "modhelp")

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

    def __init__(self, state: ChannelState, prefix: str = "$") -> None:
        self.state = state
        self.prefix = prefix

    async def bot(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Pause or resume the bot's regular commands: bot on|off."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in _ON:
            s.enabled = True
            return "✅ Bot resumed."
        if choice in _OFF:
            s.enabled = False
            return f"💤 Bot paused. Mods can use {self.prefix}bot on to resume."
        status = "on" if s.enabled else "paused"
        return f"🤖 Bot is {status}. Use {self.prefix}bot on|off."

    async def cooldown(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Show or set cooldowns: cooldown <seconds> | cooldown user <seconds>."""
        s = self.state.settings(ctx.channel_login)
        parts = arg.lower().split()
        usage = (
            f"⏱️ Cooldown {_fmt_seconds(s.cooldown_seconds)}, per viewer "
            f"{_fmt_seconds(s.user_cooldown_seconds)}. Use {self.prefix}cooldown "
            f"<seconds> or {self.prefix}cooldown user <seconds>."
        )
        if not parts:
            return usage

        per_user = parts[0] == "user"
        value = parts[1] if per_user and len(parts) > 1 else parts[0]
        try:
            seconds = float(value)
        except ValueError:
            return usage
        if not 0 <= seconds <= MAX_COOLDOWN_SECONDS:
            return f"⏱️ Pick a value from 0 to {MAX_COOLDOWN_SECONDS} seconds."

        if per_user:
            s.user_cooldown_seconds = seconds
            return f"⏱️ Per-viewer cooldown set to {_fmt_seconds(seconds)}."
        s.cooldown_seconds = seconds
        return f"⏱️ Channel cooldown set to {_fmt_seconds(seconds)}."

    async def images(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Show or set who can use the image command: images off|on|mods."""
        s = self.state.settings(ctx.channel_login)
        choice = arg.strip().lower()
        if choice in IMAGES_MODES:
            s.images_mode = choice
            who = {
                "off": "turned off",
                "on": "on for everyone",
                "mods": "on for mods and VIPs",
            }[choice]
            return f"🖼️ Images {who}."
        return f"🖼️ Images are {s.images_mode}. " f"Use {self.prefix}images off|on|mods."

    async def modhelp(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """List the mod commands."""
        p = self.prefix
        return (
            f"🛡️ Mod commands: {p}bot on|off, {p}cooldown <s>, "
            f"{p}cooldown user <s>, {p}images off|on|mods"
        )


def register_mod_commands(registry: CommandRegistry, state: ChannelState) -> ModCommands:
    """Register the mod-only commands on a registry."""
    cmds = ModCommands(state, prefix=registry.prefixes[0])
    for name in MOD_COMMANDS:
        registry.register(name, getattr(cmds, name), mod_only=True)
    return cmds
