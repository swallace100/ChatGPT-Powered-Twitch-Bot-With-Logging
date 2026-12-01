"""Load streamer customization files from resources/.

- personality.txt      : the bot's personality, used in every AI command
- commands.json        : simple text commands such as $discord or $socials
- timed_messages.json  : messages posted on a timer while chat is active

All three are optional. Each has an `_example` copy in resources/ to start from.
A file that exists but can't be read stops the bot with a message saying what
to fix, rather than silently ignoring it.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PERSONALITY_PATH = Path("resources/personality.txt")
COMMANDS_PATH = Path("resources/commands.json")
TIMED_MESSAGES_PATH = Path("resources/timed_messages.json")

# Command names: letters, digits, underscore or dash, up to 25 characters.
_COMMAND_NAME = re.compile(r"^[a-z0-9_-]{1,25}$")

# Timed messages can't be posted more often than this.
MIN_INTERVAL_MINUTES = 1.0


class CustomizationError(SystemExit):
    """Raised when a customization file is invalid; stops the bot with a message."""


@dataclass
class TimedMessagesConfig:
    """Settings from timed_messages.json.

    Attributes:
        messages: Messages to post, in rotation.
        interval_minutes: Minimum time between timed messages in a channel.
        min_chat_messages: Chat messages from viewers needed since the last
            timed message, so the bot doesn't post into an empty chat.
    """

    messages: list[str] = field(default_factory=list)
    interval_minutes: float = 15
    min_chat_messages: int = 5


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise CustomizationError(
            f"{path} is not valid JSON (line {e.lineno}, column {e.colno}): {e.msg}"
        ) from None


def load_personality(env_value: str = "", path: Path = PERSONALITY_PATH) -> str:
    """Return the personality text: the file if it exists, else BOT_PERSONALITY."""
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return env_value.strip()


def load_custom_commands(path: Path = COMMANDS_PATH) -> dict[str, str]:
    """Return {command name: reply} from commands.json, or {} if there is no file."""
    if not path.exists():
        return {}
    data = _read_json(path)
    if not isinstance(data, dict):
        raise CustomizationError(
            f'{path} must be an object like {{"discord": "Join us at ..."}}'
        )

    commands: dict[str, str] = {}
    for raw_name, reply in data.items():
        name = str(raw_name).strip().lower().lstrip("$!")
        if not _COMMAND_NAME.match(name):
            raise CustomizationError(
                f"{path}: '{raw_name}' isn't a valid command name. Use letters, "
                "numbers, '_' or '-' (up to 25 characters)."
            )
        if not isinstance(reply, str) or not reply.strip():
            raise CustomizationError(f"{path}: the reply for '{raw_name}' must be text.")
        commands[name] = reply.strip()
    return commands


def load_timed_messages(path: Path = TIMED_MESSAGES_PATH) -> TimedMessagesConfig:
    """Return the timed-message settings, or an empty config if there is no file."""
    if not path.exists():
        return TimedMessagesConfig()
    data = _read_json(path)
    if not isinstance(data, dict):
        raise CustomizationError(f'{path} must be an object with a "messages" list.')

    messages = data.get("messages", [])
    if not isinstance(messages, list) or not all(
        isinstance(m, str) and m.strip() for m in messages
    ):
        raise CustomizationError(f'{path}: "messages" must be a list of text messages.')

    try:
        interval = float(data.get("interval_minutes", 15))
        min_chat = int(data.get("min_chat_messages", 5))
    except (TypeError, ValueError):
        raise CustomizationError(
            f'{path}: "interval_minutes" and "min_chat_messages" must be numbers.'
        ) from None
    if interval < MIN_INTERVAL_MINUTES:
        raise CustomizationError(
            f'{path}: "interval_minutes" must be at least {MIN_INTERVAL_MINUTES:g}.'
        )
    if min_chat < 0:
        raise CustomizationError(f'{path}: "min_chat_messages" can\'t be negative.')

    return TimedMessagesConfig(
        messages=[m.strip() for m in messages],
        interval_minutes=interval,
        min_chat_messages=min_chat,
    )
