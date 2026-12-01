"""Apply the streamer customization files to the running bot, and reload them.

The four files in resources/ (personality, text commands, timed messages and
moderation rules) are read when the bot starts. This module also lets them
change while it runs:

- `reload()` reads the files again ($reload in chat, or the page's reload
  button). A file with a mistake is reported and the old version kept, so a typo
  never takes the bot down mid-stream.
- `save_*()` checks what was typed on the settings page with the same rules as
  the files, then writes the file and applies it. Nothing is written if it isn't
  valid.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bot.commands.custom import register_custom_commands
from bot.commands.recap import RecapCommand
from bot.commands.registry import CommandRegistry
from bot.customization import (
    COMMANDS_PATH,
    PERSONALITY_PATH,
    TIMED_MESSAGES_PATH,
    CustomizationError,
    TimedMessagesConfig,
    load_custom_commands,
    load_personality,
    load_timed_messages,
    parse_custom_commands,
    parse_timed_messages,
    timed_messages_to_json,
    write_json,
    write_text,
)
from bot.moderation import (
    MODERATION_PATH,
    ModerationRules,
    Moderator,
    load_moderation_rules,
    parse_moderation_rules,
    rules_to_json,
)
from bot.services.llm_service import LLMService
from bot.timed_messages import TimedMessenger

# Longest personality the page accepts. It's sent with every AI request, so a
# long one costs tokens on every command.
MAX_PERSONALITY_CHARS = 2000


@dataclass
class CustomizationPaths:
    """Where each customization file lives (tests point these at a temp folder)."""

    personality: Path = PERSONALITY_PATH
    commands: Path = COMMANDS_PATH
    timed_messages: Path = TIMED_MESSAGES_PATH
    moderation: Path = MODERATION_PATH


@dataclass
class ReloadResult:
    """What happened to each file on reload: a summary, or an error per file."""

    loaded: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    def chat_message(self) -> str:
        """A one-line summary for chat."""
        parts = []
        if self.loaded:
            parts.append("🔄 Reloaded: " + ", ".join(self.loaded) + ".")
        for name, error in self.errors.items():
            parts.append(f"⚠️ {name} kept as before: {error}")
        return " ".join(parts) or "🔄 Nothing to reload."


class Customizations:
    """Owns the live customization and applies changes to the bot's services.

    Args:
        registry: Command registry; text commands are added to and removed from it.
        llm: The AI service; its personality is updated.
        timed: Timed messages; its messages and timing are updated.
        moderator: Auto-moderation; its rules are updated.
        recap: $recap, which leaves timed messages out of summaries.
        env_personality: BOT_PERSONALITY, used when there is no personality file.
        paths: File locations.
    """

    def __init__(
        self,
        registry: CommandRegistry,
        llm: LLMService,
        timed: TimedMessenger,
        moderator: Moderator,
        recap: RecapCommand | None = None,
        env_personality: str = "",
        paths: CustomizationPaths | None = None,
    ) -> None:
        self.registry = registry
        self.llm = llm
        self.timed = timed
        self.moderator = moderator
        self.recap = recap
        self.env_personality = env_personality.strip()
        self.paths = paths or CustomizationPaths()
        self.commands: dict[str, str] = {}
        self._custom_names: list[str] = []

    # ---- applying ----

    def _set_personality(self, text: str) -> None:
        self.llm.personality = text.strip()

    def _set_commands(self, commands: dict[str, str]) -> None:
        for name in self._custom_names:
            self.registry.unregister(name)
        self._custom_names = register_custom_commands(self.registry, commands)
        self.commands = dict(commands)

    def _set_timed(self, config: TimedMessagesConfig) -> None:
        self.timed.config = config
        if self.recap is not None:
            self.recap.skip_bot_texts = list(config.messages)

    def _set_rules(self, rules: ModerationRules) -> None:
        self.moderator.set_rules(rules)

    # ---- loading from the files ----

    def load_all(self) -> None:
        """Load every file at startup.

        Raises:
            CustomizationError: if a file has a mistake (this stops the bot).
        """
        p = self.paths
        self._set_personality(load_personality(self.env_personality, p.personality))
        self._set_commands(load_custom_commands(p.commands))
        self._set_timed(load_timed_messages(p.timed_messages))
        self._set_rules(load_moderation_rules(p.moderation))

    def reload(self) -> ReloadResult:
        """Read every file again; a file with a mistake keeps its old version."""
        p = self.paths
        result = ReloadResult()

        personality = _try_load(
            result, "personality", load_personality, self.env_personality, p.personality
        )
        if personality is not None:
            self._set_personality(personality)
            result.loaded.append("personality")

        commands = _try_load(result, "commands.json", load_custom_commands, p.commands)
        if commands is not None:
            self._set_commands(commands)
            result.loaded.append(_count(len(commands), "text command"))

        timed = _try_load(
            result, "timed_messages.json", load_timed_messages, p.timed_messages
        )
        if timed is not None:
            self._set_timed(timed)
            result.loaded.append(_count(len(timed.messages), "timed message"))

        rules = _try_load(result, "moderation.json", load_moderation_rules, p.moderation)
        if rules is not None:
            self._set_rules(rules)
            result.loaded.append("moderation rules")

        print(f"[customization] {result.chat_message()}")
        return result

    # ---- the settings page ----

    def snapshot(self) -> dict[str, Any]:
        """The customization in use, in the shape the settings page edits."""
        if self.paths.personality.exists():
            source = "file"
        elif self.env_personality:
            source = "env"
        else:
            source = "none"
        return {
            "personality": {
                "text": self.llm.personality,
                "source": source,
                "env_text": self.env_personality,
                "max_chars": MAX_PERSONALITY_CHARS,
            },
            "commands": dict(self.commands),
            "timed_messages": timed_messages_to_json(self.timed.config),
            "moderation": rules_to_json(self.moderator.rules),
        }

    def save_personality(self, text: Any) -> None:
        """Save the personality. Empty text deletes the file (BOT_PERSONALITY is used).

        Raises:
            CustomizationError: if `text` isn't valid.
        """
        if not isinstance(text, str):
            raise CustomizationError("The personality must be text.")
        text = text.strip()
        if len(text) > MAX_PERSONALITY_CHARS:
            raise CustomizationError(
                f"Keep the personality under {MAX_PERSONALITY_CHARS} characters; "
                "it's sent with every AI command."
            )
        if text:
            write_text(self.paths.personality, text + "\n")
            self._set_personality(text)
        else:
            self.paths.personality.unlink(missing_ok=True)
            self._set_personality(self.env_personality)

    def save_commands(self, data: Any) -> None:
        """Save text commands ({name: reply}).

        Raises:
            CustomizationError: if a name or reply isn't valid, or a name is taken
                by a built-in or mod command.
        """
        commands = parse_custom_commands(data, "Text commands")
        taken = [
            n for n in commands if self.registry.has(n) and n not in self._custom_names
        ]
        if taken:
            p = self.registry.prefixes[0]
            names = ", ".join(p + n for n in taken)
            what = (
                "is already a built-in command"
                if len(taken) == 1
                else "are built-in commands"
            )
            raise CustomizationError(f"{names} {what}. Pick another name.")
        write_json(self.paths.commands, commands)
        self._set_commands(commands)

    def save_timed_messages(self, data: Any) -> None:
        """Save timed messages and their timing.

        Raises:
            CustomizationError: if the settings aren't valid.
        """
        config = parse_timed_messages(data, "Timed messages")
        write_json(self.paths.timed_messages, timed_messages_to_json(config))
        self._set_timed(config)

    def save_moderation(self, data: Any) -> None:
        """Save the moderation rules.

        Raises:
            CustomizationError: if the rules aren't valid.
        """
        rules = parse_moderation_rules(data, "Moderation rules")
        write_json(self.paths.moderation, rules_to_json(rules))
        self._set_rules(rules)


def _try_load[T](
    result: ReloadResult, name: str, load: Callable[..., T], *args: Any
) -> T | None:
    """Call `load(*args)`; on a mistake in the file, note it in `result` and return None."""
    try:
        return load(*args)
    except CustomizationError as e:
        result.errors[name] = str(e)
    except (OSError, UnicodeDecodeError) as e:
        result.errors[name] = f"couldn't read the file ({e})."
    return None


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"
