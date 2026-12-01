from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

# Twitch badge set IDs that grant extra permissions.
MOD_BADGES = frozenset({"broadcaster", "moderator"})
PRIVILEGED_BADGES = MOD_BADGES | {"vip"}


@dataclass(frozen=True)
class CommandContext:
    """Runtime context for a single command invocation.

    Attributes:
        broadcaster_id: Twitch broadcaster's numeric user ID.
        channel_login: Channel login name where the message appeared.
        user_login: Login name of the chatter invoking the command.
        badges: Twitch badge set IDs the chatter has (e.g. "moderator", "vip").
    """

    broadcaster_id: str
    channel_login: str
    user_login: str
    badges: frozenset[str] = frozenset()

    @property
    def is_mod(self) -> bool:
        """True for moderators and the broadcaster."""
        return bool(self.badges & MOD_BADGES)

    @property
    def is_privileged(self) -> bool:
        """True for moderators, VIPs and the broadcaster."""
        return bool(self.badges & PRIVILEGED_BADGES)


# Async handler signature: (ctx, arg) -> Optional[str]
CommandHandler = Callable[[CommandContext, str], Awaitable[str | None]]


class CommandRegistry:
    """Registry that parses prefixed chat messages and dispatches them to async handlers."""

    def __init__(self, prefixes: tuple[str, ...] = ("$",)):
        """
        Initialize a new command registry.

        Args:
            prefixes: Tuple of recognized command prefixes (e.g., ("$", "!")).
        """
        if not isinstance(prefixes, tuple):
            prefixes = tuple(prefixes)
        self._prefixes: tuple[str, ...] = prefixes
        self._handlers: dict[str, CommandHandler] = {}
        self._mod_only: set[str] = set()
        self._aliases: set[str] = set()

    # --- Registration ---

    def register(
        self, name: str, handler: CommandHandler, *, mod_only: bool = False
    ) -> None:
        """
        Register a new command handler.

        Args:
            name: Command name (case-insensitive).
            handler: Async function implementing the command.
            mod_only: If True, only mods and the broadcaster can run it, and it
                works even while the bot is paused or on cooldown.
        """
        key = name.strip().lower()
        if not key:
            raise ValueError("Command name cannot be empty.")
        self._handlers[key] = handler
        if mod_only:
            self._mod_only.add(key)
        else:
            self._mod_only.discard(key)

    def unregister(self, name: str) -> None:
        """Remove a command (and its mod-only mark). Unknown names are ignored."""
        key = name.strip().lower()
        self._handlers.pop(key, None)
        self._mod_only.discard(key)
        self._aliases.discard(key)

    def is_mod_only(self, name: str | None) -> bool:
        """Return True if `name` is a registered mod-only command."""
        return bool(name) and name.strip().lower() in self._mod_only

    def add_alias(self, alias: str, target: str) -> None:
        """
        Register an alias that points to an existing command.

        Args:
            alias: Alternate name for the command.
            target: Original registered command name to alias.
        Raises:
            KeyError: If the target command does not exist.
        """
        target_key = target.strip().lower()
        alias_key = alias.strip().lower()
        if target_key not in self._handlers:
            raise KeyError(f"Target command not found: {target}")
        self._handlers[alias_key] = self._handlers[target_key]
        self._aliases.add(alias_key)
        if target_key in self._mod_only:
            self._mod_only.add(alias_key)

    # --- parsing ---

    def parse(self, text: str) -> tuple[str | None, str]:
        """
        Parse a message for a prefixed command.

        Returns:
            tuple: (command, arg) or (None, "") if no valid prefix/command found.
        """
        if not text:
            return None, ""
        if not any(text.startswith(p) for p in self._prefixes):
            return None, ""
        prefix = next(p for p in self._prefixes if text.startswith(p))
        rest = text[len(prefix) :].strip()
        if not rest:
            return None, ""
        parts = rest.split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""
        return cmd, arg

    # --- Dispatch ---

    async def dispatch(self, ctx: CommandContext, text: str) -> str | None:
        """
        Execute the appropriate command handler for a message.

        Args:
            ctx (CommandContext): Context object containing channel/user info.
            text (str): Full chat message text.

        Returns:
            str | None: Command response string, or None if no match.
        """
        cmd, arg = self.parse(text)
        if not cmd:
            return None
        handler = self._handlers.get(cmd)
        if not handler:
            return None
        if cmd in self._mod_only and not ctx.is_mod:
            return None  # silently ignore mod commands from viewers
        return await handler(ctx, arg)

    # --- Introspection ---

    def has(self, name: str) -> bool:
        """Return True if a command or alias with this name is registered."""
        return name.strip().lower() in self._handlers

    def public_commands(self) -> tuple[str, ...]:
        """Viewer commands in registration order (no aliases or mod commands)."""
        return tuple(
            name
            for name in self._handlers
            if name not in self._aliases and name not in self._mod_only
        )

    def list_commands(self) -> tuple[str, ...]:
        """
        Return a sorted tuple of all registered command names.
        """
        return tuple(sorted(self._handlers.keys()))

    @property
    def prefixes(self) -> tuple[str, ...]:
        """
        Return the tuple of active command prefixes (e.g. "$", "!").
        """
        return self._prefixes
