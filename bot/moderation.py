"""Rule-based chat moderation.

Modes (per channel; MODERATION_MODE in the env file, `$modmode` in chat):
  off   - do nothing (default)
  flag  - write matches to logs/<channel>/moderation.txt and the console;
          optionally post a short notice for mods
  on    - also delete the message, or time the user out

Rules come from resources/moderation.json (all optional, with defaults):
blocked words, links (with an allowlist), repeated messages and excessive caps.
Mods, VIPs, the broadcaster and the bot itself are never moderated.
Taking action needs the bot to be a moderator in the channel and the
moderator:manage:* scopes from get_tokens.py.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bot.channel_state import ChannelState
from bot.commands.registry import PRIVILEGED_BADGES
from bot.customization import CustomizationError, _read_json

MODERATION_PATH = Path("resources/moderation.json")
ACTIONS: tuple[str, ...] = ("delete", "timeout")
MAX_TIMEOUT_SECONDS = 1_209_600  # Twitch's limit: two weeks

# Bare domains only count as links with one of these endings (or "www.");
# links with http(s):// always count. Keeps "lol.jk" or "e.g." from matching.
_COMMON_TLDS = (
    "com|net|org|io|gg|tv|ly|co|me|xyz|ru|info|link|app|dev|live|shop|site|"
    "online|click|top|biz|us|uk|de|fr|be|to|cc|ws|tk|ml|ga|cf|gq"
)
_LINK = re.compile(
    rf"(?:https?://[^\s/]+|\bwww\.[^\s/]+|\b(?:[a-z0-9-]+\.)+(?:{_COMMON_TLDS})\b)",
    re.IGNORECASE,
)


# ---------------- rules ----------------


@dataclass
class ModerationRules:
    """Settings from resources/moderation.json."""

    action: str = "delete"
    timeout_seconds: int = 60
    flag_notice: bool = False
    links_enabled: bool = True
    link_allowlist: list[str] = field(
        default_factory=lambda: ["twitch.tv", "youtube.com", "youtu.be"]
    )
    caps_enabled: bool = True
    caps_min_length: int = 15
    caps_max_percent: float = 70
    repeats_enabled: bool = True
    max_repeats: int = 3
    repeat_window_seconds: float = 60
    blocked_words: list[str] = field(default_factory=list)


def _section(data: dict, name: str, path: str) -> dict:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise CustomizationError(f'{path}: "{name}" must be an object.')
    return value


def load_moderation_rules(path: Path = MODERATION_PATH) -> ModerationRules:
    """Return rules from moderation.json, or the defaults if there is no file."""
    if not path.exists():
        return ModerationRules()
    return parse_moderation_rules(_read_json(path), str(path))


def rules_to_json(rules: ModerationRules) -> dict[str, Any]:
    """Return `rules` in the moderation.json format."""
    return {
        "action": rules.action,
        "timeout_seconds": rules.timeout_seconds,
        "flag_notice": rules.flag_notice,
        "links": {"enabled": rules.links_enabled, "allow": list(rules.link_allowlist)},
        "caps": {
            "enabled": rules.caps_enabled,
            "min_length": rules.caps_min_length,
            "max_percent": rules.caps_max_percent,
        },
        "repeats": {
            "enabled": rules.repeats_enabled,
            "max_repeats": rules.max_repeats,
            "window_seconds": rules.repeat_window_seconds,
        },
        "blocked_words": list(rules.blocked_words),
    }


def parse_moderation_rules(data: Any, path: str = "moderation.json") -> ModerationRules:
    """Check moderation rules loaded from JSON; missing settings use the defaults.

    Raises:
        CustomizationError: saying what to fix; `path` names the source.
    """
    rules = ModerationRules()
    if not isinstance(data, dict):
        raise CustomizationError(f"{path} must be a JSON object.")

    try:
        action = str(data.get("action", rules.action)).lower()
        if action not in ACTIONS:
            raise CustomizationError(f'{path}: "action" must be "delete" or "timeout".')
        rules.action = action
        rules.timeout_seconds = int(data.get("timeout_seconds", rules.timeout_seconds))
        if not 1 <= rules.timeout_seconds <= MAX_TIMEOUT_SECONDS:
            raise CustomizationError(
                f'{path}: "timeout_seconds" must be 1 to {MAX_TIMEOUT_SECONDS}.'
            )
        rules.flag_notice = bool(data.get("flag_notice", rules.flag_notice))

        links = _section(data, "links", path)
        rules.links_enabled = bool(links.get("enabled", rules.links_enabled))
        allow = links.get("allow", rules.link_allowlist)
        if not isinstance(allow, list) or not all(isinstance(d, str) for d in allow):
            raise CustomizationError(f'{path}: "links.allow" must be a list of domains.')
        rules.link_allowlist = [d.strip().lower().lstrip(".") for d in allow if d.strip()]

        caps = _section(data, "caps", path)
        rules.caps_enabled = bool(caps.get("enabled", rules.caps_enabled))
        rules.caps_min_length = int(caps.get("min_length", rules.caps_min_length))
        rules.caps_max_percent = float(caps.get("max_percent", rules.caps_max_percent))

        repeats = _section(data, "repeats", path)
        rules.repeats_enabled = bool(repeats.get("enabled", rules.repeats_enabled))
        rules.max_repeats = int(repeats.get("max_repeats", rules.max_repeats))
        rules.repeat_window_seconds = float(
            repeats.get("window_seconds", rules.repeat_window_seconds)
        )
        if rules.caps_min_length < 1 or not 0 <= rules.caps_max_percent <= 100:
            raise CustomizationError(
                f'{path}: "caps.min_length" must be at least 1 and '
                '"caps.max_percent" 0 to 100.'
            )
        if rules.max_repeats < 1:
            raise CustomizationError(f'{path}: "repeats.max_repeats" must be at least 1.')

        words = data.get("blocked_words", [])
        if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
            raise CustomizationError(f'{path}: "blocked_words" must be a list of text.')
        rules.blocked_words = [w.strip() for w in words if w.strip()]
    except (TypeError, ValueError) as e:
        raise CustomizationError(
            f"{path}: a number setting isn't a number ({e})."
        ) from None
    return rules


# ---------------- checking messages ----------------


def badges_from_event(event: dict) -> frozenset[str]:
    """Return the chatter's badge set IDs, adding "broadcaster" for the channel owner."""
    badges = {b.get("set_id", "") for b in event.get("badges") or []}
    if str(event.get("chatter_user_id", "")) == str(event.get("broadcaster_user_id")):
        badges.add("broadcaster")
    badges.discard("")
    return frozenset(badges)


def _text_without_emotes(event: dict) -> str:
    """Message text with emotes removed (so emote names don't count as caps)."""
    fragments = (event.get("message") or {}).get("fragments")
    if not fragments:
        return (event.get("message") or {}).get("text", "")
    return " ".join(f.get("text", "") for f in fragments if f.get("type") == "text")


def _host(link: str) -> str:
    host = re.sub(r"^https?://", "", link, flags=re.IGNORECASE)
    return host.split("/")[0].split(":")[0].lower().rstrip(".")


@dataclass
class Violation:
    rule: str  # "blocked word", "link", "repeated message", "caps"
    detail: str = ""

    def __str__(self) -> str:
        return f"{self.rule} ({self.detail})" if self.detail else self.rule


class Moderator:
    """Checks chat messages against the rules and acts according to the mode.

    Args:
        rules: Rules from moderation.json.
        state: Per-channel settings (holds each channel's moderation mode).
        log_dir: Root folder for logs; flags go to <log_dir>/<channel>/moderation.txt.
        clock: Time source in seconds, for the repeated-message rule.
    """

    def __init__(
        self,
        rules: ModerationRules,
        state: ChannelState,
        log_dir: str | Path = "logs",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.state = state
        self.log_dir = Path(log_dir)
        self._clock = clock
        self._recent: dict[tuple[str, str], deque[tuple[float, str]]] = {}
        self._warned_permission: set[str] = set()
        self.set_rules(rules)

    def set_rules(self, rules: ModerationRules) -> None:
        """Use new rules from now on (used when moderation.json is reloaded)."""
        self.rules = rules
        self._blocked = [
            re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.IGNORECASE)
            for w in rules.blocked_words
        ]

    # ----- pure checks -----

    def _is_allowed_host(self, host: str) -> bool:
        return any(host == d or host.endswith("." + d) for d in self.rules.link_allowlist)

    def _repeat_count(self, channel: str, user: str, text: str) -> int:
        """Record `text` and return how many times the user sent it in the window."""
        norm = " ".join(text.lower().split())
        now = self._clock()
        q = self._recent.setdefault((channel, user), deque(maxlen=20))
        while q and now - q[0][0] > self.rules.repeat_window_seconds:
            q.popleft()
        q.append((now, norm))
        return sum(1 for _, t in q if t == norm)

    def check(self, channel: str, user: str, event: dict) -> Violation | None:
        """Return the first rule the message breaks, or None. Updates repeat history."""
        r = self.rules
        text = (event.get("message") or {}).get("text", "")

        for pattern in self._blocked:
            if pattern.search(text):
                return Violation("blocked word")

        if r.links_enabled:
            for link in _LINK.findall(text):
                host = _host(link)
                if not self._is_allowed_host(host):
                    return Violation("link", host)

        if r.repeats_enabled and text.strip():
            if self._repeat_count(channel, user, text) > r.max_repeats:
                return Violation("repeated message")

        if r.caps_enabled:
            letters = [c for c in _text_without_emotes(event) if c.isalpha()]
            if len(letters) >= r.caps_min_length:
                upper = sum(c.isupper() for c in letters)
                if upper * 100 / len(letters) > r.caps_max_percent:
                    return Violation("caps")
        return None

    # ----- review & act -----

    def review(self, event: dict, bot_user_id: str) -> Violation | None:
        """Check a chat event if moderation is on for its channel.

        Returns the violation (if any) so the caller can skip command handling
        when the message is being removed. Exempt users always return None.
        """
        channel = event.get("broadcaster_user_login", "")
        if self.state.settings(channel).moderation_mode == "off":
            return None
        if str(event.get("chatter_user_id", "")) == str(bot_user_id):
            return None
        if badges_from_event(event) & PRIVILEGED_BADGES:
            return None
        return self.check(channel, event.get("chatter_user_login", ""), event)

    def acts_in(self, channel: str) -> bool:
        """True if the channel is in "on" mode (messages get removed)."""
        return self.state.settings(channel).moderation_mode == "on"

    async def handle(self, event: dict, violation: Violation, actions: Any) -> None:
        """Log the violation and, depending on the mode, act on it.

        Args:
            actions: Object with blocking `delete_message(broadcaster_id, message_id)`,
                `timeout_user(broadcaster_id, user_id, seconds, reason)` and
                `send_message(broadcaster_id, sender_id, text)` methods, plus
                `bot_user_id` (the EventSubChatBot).
        """
        channel = event.get("broadcaster_user_login", "")
        user = event.get("chatter_user_login", "")
        bid = event.get("broadcaster_user_id", "")
        text = (event.get("message") or {}).get("text", "")
        mode = self.state.settings(channel).moderation_mode

        outcome = "flagged"
        if mode == "on":
            try:
                if self.rules.action == "timeout":
                    await asyncio.to_thread(
                        actions.timeout_user,
                        bid,
                        event.get("chatter_user_id", ""),
                        self.rules.timeout_seconds,
                        f"Auto-moderation: {violation}",
                    )
                    outcome = f"timed out {self.rules.timeout_seconds}s"
                else:
                    await asyncio.to_thread(
                        actions.delete_message, bid, event.get("message_id", "")
                    )
                    outcome = "deleted"
            except PermissionError as e:
                outcome = "flagged (action failed: no permission)"
                if channel not in self._warned_permission:
                    self._warned_permission.add(channel)
                    print(f"[moderation] #{channel}: {e}")
            except Exception as e:
                outcome = f"flagged (action failed: {e!r})"
        elif self.rules.flag_notice:
            notice = (
                f"🛡️ Heads up mods: a message from {user} looks like {violation.rule}."
            )
            try:
                await asyncio.to_thread(
                    actions.send_message, bid, actions.bot_user_id, notice
                )
            except Exception as e:
                print(f"[moderation] Couldn't post notice in #{channel}: {e!r}")

        print(f"[moderation] #{channel} {outcome}: {user} - {violation}")
        await asyncio.to_thread(self._log, channel, user, text, violation, outcome)

    def _log(
        self, channel: str, user: str, text: str, violation: Violation, outcome: str
    ) -> None:
        folder = self.log_dir / channel
        folder.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with (folder / "moderation.txt").open("a", encoding="utf-8") as f:
            f.write(f"{stamp} [{outcome}] {user} - {violation}: {text}\n")
