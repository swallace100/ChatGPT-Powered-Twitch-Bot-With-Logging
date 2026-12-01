"""Per-channel runtime settings and cooldown tracking.

Defaults come from the env file. Mods can change a channel's settings with mod
commands ($bot, $cooldown, $images, $recapmode, $modmode), and the person running
the bot can change them on the settings page. Changes only affect that channel.

When a save file is given, changed settings are written to it and loaded again on
the next start. Only values that differ from the env defaults are saved, so a
setting nobody changed keeps following the env file.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

# Who can use a gated command: nobody, everyone, or mods/VIPs/broadcaster.
ACCESS_MODES: tuple[str, ...] = ("off", "on", "mods")
IMAGES_MODES = ACCESS_MODES
# Auto-moderation: off, flag (log only) or on (delete/timeout).
MODERATION_MODES: tuple[str, ...] = ("off", "flag", "on")

# Upper bound for cooldowns set by mods, in seconds.
MAX_COOLDOWN_SECONDS = 3600

# Where changed settings are saved (git-ignored).
SETTINGS_PATH = Path("resources/channel_settings.json")

# Allowed values for each text setting, and the settings that are cooldowns.
_CHOICES: dict[str, tuple[str, ...]] = {
    "images_mode": ACCESS_MODES,
    "recap_mode": ACCESS_MODES,
    "moderation_mode": MODERATION_MODES,
}
_COOLDOWNS = ("cooldown_seconds", "user_cooldown_seconds", "recap_cooldown_seconds")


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


SETTING_NAMES: tuple[str, ...] = tuple(f.name for f in fields(ChannelSettings))


def check_setting(name: str, value: Any) -> Any:
    """Return `value` if it is valid for setting `name`; raise ValueError if not.

    Cooldowns come back as floats. Error messages are written for the person who
    entered the value.
    """
    if name == "enabled":
        if not isinstance(value, bool):
            raise ValueError("enabled must be true or false.")
        return value
    if name in _CHOICES:
        allowed = _CHOICES[name]
        if value not in allowed:
            raise ValueError(f"{name} must be one of: {', '.join(allowed)}.")
        return value
    if name in _COOLDOWNS:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{name} must be a number of seconds.")
        if not math.isfinite(value) or not 0 <= value <= MAX_COOLDOWN_SECONDS:
            raise ValueError(f"{name} must be from 0 to {MAX_COOLDOWN_SECONDS} seconds.")
        return float(value)
    raise ValueError(f"Unknown setting: {name}.")


class ChannelState:
    """Holds each channel's settings and the times commands were last used.

    Args:
        defaults: Starting settings for every channel (from the env file).
        clock: Time source for cooldowns; tests pass a fake one.
        save_path: File that changed settings are saved to and loaded from.
            None (the default) keeps changes in memory only.
    """

    def __init__(
        self,
        defaults: ChannelSettings | None = None,
        clock: Callable[[], float] = time.monotonic,
        save_path: Path | None = None,
    ) -> None:
        self._defaults = defaults or ChannelSettings()
        self._clock = clock
        self._save_path: Path | None = None
        self._settings: dict[str, ChannelSettings] = {}
        self._channel_last: dict[str, float] = {}
        self._user_last: dict[tuple[str, str], float] = {}
        self._recap_last: dict[str, float] = {}
        if save_path is not None:
            self.use_save_file(save_path)

    def use_save_file(self, path: Path) -> None:
        """Load saved settings from `path` and save every later change to it."""
        self._save_path = path
        self._load()

    @property
    def defaults(self) -> ChannelSettings:
        """A copy of the starting settings from the env file."""
        return replace(self._defaults)

    def settings(self, channel: str) -> ChannelSettings:
        """Return the settings for `channel`, created from the defaults.

        Read settings from the returned object. Change them with `update()`, so
        the change is checked and saved.
        """
        if channel not in self._settings:
            self._settings[channel] = replace(self._defaults)
        return self._settings[channel]

    def changed(self, channel: str) -> dict[str, Any]:
        """Return the settings of `channel` that differ from the defaults."""
        current = asdict(self.settings(channel))
        default = asdict(self._defaults)
        return {k: v for k, v in current.items() if v != default[k]}

    def update(self, channel: str, changes: dict[str, Any]) -> ChannelSettings:
        """Check and apply `changes` to a channel's settings, then save them.

        Nothing is applied if any value is invalid.

        Raises:
            ValueError: if a setting name or value isn't valid.
        """
        checked = {name: check_setting(name, value) for name, value in changes.items()}
        s = self.settings(channel)
        for name, value in checked.items():
            setattr(s, name, value)
        self._save()
        return s

    def reset(self, channel: str) -> ChannelSettings:
        """Put a channel back on the env defaults and save."""
        self._settings[channel] = replace(self._defaults)
        self._save()
        return self._settings[channel]

    # ---- save file ----

    def _load(self) -> None:
        """Load saved settings. A missing file is fine; bad entries are skipped."""
        path = self._save_path
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"[settings] Couldn't read {path} ({e}); using the env defaults.")
            return
        if not isinstance(data, dict):
            print(f"[settings] {path} isn't a JSON object; using the env defaults.")
            return
        for channel, saved in data.items():
            if not isinstance(saved, dict):
                print(f"[settings] {path}: skipped {channel}: not a JSON object.")
                continue
            s = self.settings(str(channel).lower())
            for name, value in saved.items():
                try:
                    setattr(s, name, check_setting(name, value))
                except ValueError as e:
                    print(f"[settings] {path}: skipped {channel}: {e}")

    def _save(self) -> None:
        """Write every channel's changed settings to the save file, if there is one."""
        path = self._save_path
        if path is None:
            return
        data = {}
        for channel in sorted(self._settings):
            changed = self.changed(channel)
            if changed:
                data[channel] = changed
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Write a temporary file first so a crash can't leave half a file.
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        except OSError as e:
            print(f"[settings] Couldn't save settings to {path}: {e}")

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
