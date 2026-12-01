from __future__ import annotations

import asyncio
import random
from collections import deque
from typing import Optional, Deque, Iterable

from bot.channel_state import ChannelState

from .registry import CommandRegistry, CommandContext, CommandHandler

# Expected service interface:
#   - llm_service.chat(prompt: str) -> Optional[str]
#   - llm_service.image(prompt: str, size: str) -> tuple[Optional[str], Optional[str]]


# Public command names, in the order `inputs` lists them.
BUILTIN_COMMANDS: tuple[str, ...] = (
    "about",
    "inputs",
    "joke",
    "nickname",
    "story",
    "touchgrass",
    "trivia",
    "image",
)


class BuiltinCommands:
    """Holds ephemeral state (recent outputs) and implements built-in command handlers.

    Args:
        llm_service: Object that provides `chat()` and `image()` methods.
        max_history: Max number of recent outputs to keep for de-duplication.
        prefix: Command prefix shown in help text (e.g. "$" or "!").
        state: Per-channel settings (used for the image mode).
    """

    def __init__(
        self,
        llm_service,
        max_history: int = 10,
        prefix: str = "$",
        state: ChannelState | None = None,
    ):
        self.ai = llm_service
        self.prefix = prefix
        self.state = state or ChannelState()
        # Set by register_builtins so `inputs` can include custom commands.
        self.registry: CommandRegistry | None = None
        self.recent_jokes: Deque[str] = deque(maxlen=max_history)
        self.recent_stories: Deque[str] = deque(maxlen=max_history)
        self.recent_trivia: Deque[str] = deque(maxlen=max_history)
        self.recent_nicknames: Deque[str] = deque(maxlen=max_history)

    # ----- helpers -----

    async def _chat(self, prompt: str) -> Optional[str]:
        """Call the (blocking) AI service in a worker thread."""
        return await asyncio.to_thread(self.ai.chat, prompt)

    def _cmds(self, *names: str) -> str:
        """Format command names with the configured prefix."""
        return ", ".join(f"{self.prefix}{n}" for n in names)

    @staticmethod
    def _join_recent(items: Iterable[str]) -> str:
        """Return a newline-joined string of recent items (or empty string)."""
        return "\n".join(items) if items else ""

    # ----- handlers (all async, return Optional[str]) -----

    async def about(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Describe the bot and its purpose."""
        return (
            "HeyGuys 👋 I’m an AI-powered chatbot. "
            "I hang out in chat to keep things lively — ask me for "
            f"{self._cmds('joke', 'trivia', 'story', 'nickname', 'image')}. ✨"
        )

    async def inputs(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """List available commands."""
        names = self.registry.public_commands() if self.registry else BUILTIN_COMMANDS
        return "📋 Commands: " + self._cmds(*names)

    async def touchgrass(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Encourage a brief wellness break."""
        return (
            "🌱 Touch grass break: breathe, stretch, and look at something far away. "
            "Your brain will thank you. 😎"
        )

    async def joke(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Generate one short, original, Twitch-friendly joke."""
        banlist = self._join_recent(self.recent_jokes)
        prompt = (
            "You are a stand-up comic performing for Twitch chat. "
            "Deliver one fresh, original, Twitch-friendly joke (1–2 lines). "
            "Avoid stock jokes and anything mean-spirited. "
            "Do not repeat any of these recent jokes:\n" + banlist
        )
        joke = await self._chat(prompt)
        if joke:
            self.recent_jokes.append(joke)
        return joke

    async def nickname(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Generate a playful nickname; return a formatted response."""
        banlist = self._join_recent(self.recent_nicknames)
        prompt = (
            "You are a playful nickname generator for Twitch chat. "
            "Output ONE short, creative, positive nickname only—no extra text. "
            "Avoid generic terms (buddy, pal) and anything rude. "
            "Do not repeat any of these recent nicknames:\n" + banlist
        )
        name = await self._chat(prompt)
        if name:
            self.recent_nicknames.append(name)
            return f"🎭 Your new nickname: {name}"
        return None

    async def story(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Generate a wholesome micro-story under 150 characters."""
        banlist = self._join_recent(self.recent_stories)
        prompt = (
            "Write an original micro-story under 150 characters. "
            "Make it a complete moment (not advice or a quote). "
            "Avoid clichés. "
            "Do not repeat any of these recent stories:\n" + banlist
        )
        story = await self._chat(prompt)
        if story:
            self.recent_stories.append(story)
            return f"📖 {story}"
        return None

    async def trivia(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Return a punchy, surprising trivia fact (≤150 chars)."""
        banlist = self._join_recent(self.recent_trivia)
        topic = arg.strip() or random.choice(
            [
                "history",
                "internet",
                "culture",
                "movies",
                "Twitch",
                "science",
                "nature",
                "space",
                "technology",
                "music",
                "games",
            ]
        )
        prompt = (
            f"Give ONE surprising {topic} trivia fact in ≤150 characters. "
            "Keep it Twitch-friendly and punchy. "
            "Make chat say 'Whoa!'. "
            "Do not repeat any of these:\n" + banlist
        )
        fact = await self._chat(prompt)
        if fact:
            self.recent_trivia.append(fact)
            return f"🤓 {fact}"
        return None

    async def image(self, ctx: CommandContext, arg: str) -> Optional[str]:
        """Create an image via the configured AI service and return a shareable message."""
        mode = self.state.settings(ctx.channel_login).images_mode
        if mode == "off":
            return "🖼️ Images are turned off in this channel."
        if mode == "mods" and not ctx.is_privileged:
            return "🖼️ Images are for mods and VIPs in this channel."
        desc = arg.strip()
        if not desc:
            return (
                "🖼️ Please provide a description! Example: "
                f"{self.prefix}image a cyberpunk ramen shop at night"
            )
        url_or_path, err = await asyncio.to_thread(self.ai.image, desc, size="1024x1024")
        if err:
            return f"⚠️ {err}"
        if url_or_path and url_or_path.startswith("http"):
            return f"🖼️ Here’s your creation: {url_or_path}"
        if url_or_path:
            return f"🖼️ Image saved locally: {url_or_path}"
        return "⚠️ No image returned."


def register_builtins(
    registry: CommandRegistry, llm_service, state: ChannelState | None = None
) -> BuiltinCommands:
    """Register all built-in command handlers on a registry.

    Args:
        registry: CommandRegistry instance to populate.
        llm_service: Service that implements `chat()` and `image()`.
        state: Per-channel settings shared with the rest of the bot.

    Returns:
        BuiltinCommands: The stateful command provider instance.
    """
    cmds = BuiltinCommands(llm_service, prefix=registry.prefixes[0], state=state)
    cmds.registry = registry

    # map names to handlers
    mapping: dict[str, CommandHandler] = {
        name: getattr(cmds, name) for name in BUILTIN_COMMANDS
    }
    for name, fn in mapping.items():
        registry.register(name, fn)

    # optional aliases
    registry.add_alias("help", "inputs")
    registry.add_alias("commands", "inputs")

    return cmds
