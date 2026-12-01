"""Per-channel runtime settings and cooldown tracking.

Defaults come from the env file. Mods can change a channel's settings at
runtime with mod commands ($bot, $cooldown, $images, $recapmode, $modmode); those
changes last until
the bot restarts and only affect that channel.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace

# Who can use a gated command: nobody, everyone, or mods/VIPs/broadcaster.
ACCESS_MODES: tuple[str, ...] = ("off", "on", "mods")
IMAGES_MODES = ACCESS_MODES
# Auto-moderation: off, flag (log only) or on (delete/timeout).
MODERATION_MODES: tuple[str, ...] = ("off", "flag", "on")

# Upper bound for cooldowns set by mods, in seconds.
MAX_COOLDOWN_SECONDS = 3600


@dataclass
class ChannelSettings:
    """Settings for one channel.

    Attributes:
        enabled: Whether the bot answers regular commands. Mod commands always work.
        images_mode: "off", "on" (everyone) or "mods" (mods, VIPs and broadcaster).
        cooldown_seconds: Wait after any bot reply before the next command in the channel.
        user_cooldown_seconds: Wait before the same viewer can use a command again.
        recap_mode: Who can use $recap: "off", "on" or "mods".
        recap_cooldown_seconds: Wait between recaps in the channel.
        moderation_mode: "off", "flag" (log only) or "on" (delete/timeout).
    """

    enabled: bool = True
    images_mode: str = "off"
    cooldown_seconds: float = 10
    user_cooldown_seconds: float = 30
    recap_mode: str = "on"
    recap_cooldown_seconds: float = 300
    moderation_mode: str = "off"


class ChannelState:
    """Holds each channel's settings and the times commands were last used."""

    def __init__(
        self,
        defaults: ChannelSettings | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._defaults = defaults or ChannelSettings()
        self._clock = clock
        self._settings: dict[str, ChannelSettings] = {}
        self._channel_last: dict[str, float] = {}
        self._user_last: dict[tuple[str, str], float] = {}
        self._recap_last: dict[str, float] = {}

    def settings(self, channel: str) -> ChannelSettings:
        """Return the (mutable) settings for `channel`, created from the defaults."""
        if channel not in self._settings:
            self._settings[channel] = replace(self._defaults)
        return self._settings[channel]

    def is_ready(self, channel: str, user: str) -> bool:
        """Return True if neither the channel nor the user is on cooldown."""
        s = self.settings(channel)
        now = self._clock()
        last_channel = self._channel_last.get(channel)
        if last_channel is not None and now - last_channel < s.cooldown_seconds:
            return False
        last_user = self._user_last.get((channel, user))
        if last_user is not None and now - last_user < s.user_cooldown_seconds:
            return False
        return True

    def mark_used(self, channel: str, user: str) -> None:
        """Start the channel and user cooldowns after the bot replies."""
        now = self._clock()
        self._channel_last[channel] = now
        self._user_last[(channel, user)] = now

    def recap_ready(self, channel: str) -> bool:
        """Return True if the channel's recap cooldown has passed."""
        last = self._recap_last.get(channel)
        wait = self.settings(channel).recap_cooldown_seconds
        return last is None or self._clock() - last >= wait

    def mark_recap(self, channel: str) -> None:
        """Start the channel's recap cooldown."""
        self._recap_last[channel] = self._clock()
