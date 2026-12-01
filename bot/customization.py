"""Load streamer customization files from resources/.

- personality.txt      : the bot's personality, used in every AI command
- commands.json        : simple text commands such as $discord or $socials
- timed_messages.json  : messages posted on a timer while chat is active

All three are optional. Each has an `_example` copy in resources/ to start from.
A file that exists but can't be read stops the bot with a message saying what
to fix, rather than silently ignoring it. ($reload and the settings page reload
the files while the bot runs; see bot/customizer.py.)

Each file has a `parse_*` function that checks already-loaded data, so the
settings page can check what was typed with the same rules before saving it.
"""

from __future__ import annotations

import json
import os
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


def write_json(path: Path, data: Any) -> None:
    """Save `data` as readable JSON, replacing the file in one step."""
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def write_text(path: Path, text: str) -> None:
    """Save `text` to `path`, replacing the file in one step.

    Writing a temporary file first means a crash can't leave half a file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def load_personality(env_value: str = "", path: Path = PERSONALITY_PATH) -> str:
    """Return the personality text: the file if it exists, else BOT_PERSONALITY."""
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return env_value.strip()


def load_custom_commands(path: Path = COMMANDS_PATH) -> dict[str, str]:
    """Return {command name: reply} from commands.json, or {} if there is no file."""
    if not path.exists():
        return {}
    return parse_custom_commands(_read_json(path), str(path))


def parse_custom_commands(data: Any, path: str = "commands.json") -> dict[str, str]:
    """Check text commands loaded from JSON and return {command name: reply}.

    Raises:
        CustomizationError: saying what to fix; `path` names the source.
    """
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
    return parse_timed_messages(_read_json(path), str(path))


def parse_timed_messages(
    data: Any, path: str = "timed_messages.json"
) -> TimedMessagesConfig:
    """Check timed-message settings loaded from JSON.

    Raises:
        CustomizationError: saying what to fix; `path` names the source.
    """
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


def timed_messages_to_json(config: TimedMessagesConfig) -> dict[str, Any]:
    """Return `config` in the timed_messages.json format."""
    return {
        "interval_minutes": config.interval_minutes,
        "min_chat_messages": config.min_chat_messages,
        "messages": list(config.messages),
    }
