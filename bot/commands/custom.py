"""Simple text commands loaded from resources/commands.json.

Each entry maps a command name to a fixed reply, e.g.
    {"discord": "Join the Discord: https://discord.gg/example"}
Replies may include {user}, which becomes the name of the viewer who asked.
These commands don't call the AI, so they cost nothing to run.
"""

from __future__ import annotations

from typing import Optional

from .registry import CommandContext, CommandHandler, CommandRegistry


def _make_handler(reply: str) -> CommandHandler:
    async def handler(ctx: CommandContext, arg: str) -> Optional[str]:
        return reply.replace("{user}", ctx.user_login)

    return handler


def register_custom_commands(
    registry: CommandRegistry, commands: dict[str, str]
) -> list[str]:
    """Register text commands; built-in and mod command names can't be replaced.

    Returns:
        The names that were registered.
    """
    added: list[str] = []
    for name, reply in commands.items():
        if registry.has(name):
            print(
                f"[custom commands] Skipping '{name}': a built-in command already "
                "uses that name."
            )
            continue
        registry.register(name, _make_handler(reply))
        added.append(name)
    if added:
        print(f"[custom commands] Loaded: {', '.join(added)}")
    return added
