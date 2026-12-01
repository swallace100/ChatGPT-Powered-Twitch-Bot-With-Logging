"""Post messages on a timer, only while chat is active.

Each channel has its own timer. A message is posted when both:
  - at least `interval_minutes` have passed since the last timed message, and
  - viewers have sent at least `min_chat_messages` since then.
Messages rotate in order. Nothing is posted while a mod has paused the bot.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from bot.channel_state import ChannelState
from bot.customization import TimedMessagesConfig

# How often the timer checks whether a message is due.
CHECK_EVERY_SECONDS = 30


@dataclass
class _ChannelTimer:
    last_post: float
    chat_count: int = 0
    next_index: int = 0


class TimedMessenger:
    """Decides when each channel gets its next timed message.

    Args:
        config: Messages and timing from timed_messages.json.
        state: Per-channel settings (to respect `$bot off`).
        clock: Time source in seconds (replaceable in tests).
    """

    def __init__(
        self,
        config: TimedMessagesConfig,
        state: ChannelState,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.state = state
        self._clock = clock
        self._timers: dict[str, _ChannelTimer] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.config.messages)

    def _timer(self, channel: str) -> _ChannelTimer:
        # The first message waits a full interval after the bot starts.
        if channel not in self._timers:
            self._timers[channel] = _ChannelTimer(last_post=self._clock())
        return self._timers[channel]

    def record_chat(self, channel: str) -> None:
        """Count one viewer chat message in `channel`."""
        self._timer(channel).chat_count += 1

    def due_message(self, channel: str) -> str | None:
        """Return the message to post now in `channel`, or None if not due.

        Calling this when a message is due also resets that channel's timer.
        """
        if not self.enabled or not self.state.settings(channel).enabled:
            return None
        t = self._timer(channel)
        if self._clock() - t.last_post < self.config.interval_minutes * 60:
            return None
        if t.chat_count < self.config.min_chat_messages:
            return None

        msg = self.config.messages[t.next_index % len(self.config.messages)]
        t.next_index += 1
        t.chat_count = 0
        t.last_post = self._clock()
        return msg

    async def run(
        self,
        channels: Callable[[], Mapping[str, str]],
        send: Callable[[str, str], None],
    ) -> None:
        """Check every channel periodically and post due messages.

        Args:
            channels: Returns {channel login: broadcaster id}.
            send: Blocking function (broadcaster_id, message) that posts to chat.
        """
        # Keeps running with no messages, so messages added later (by $reload
        # or the settings page) start posting without a restart.
        while True:
            await asyncio.sleep(CHECK_EVERY_SECONDS)
            for login, broadcaster_id in list(channels().items()):
                msg = self.due_message(login)
                if not msg:
                    continue
                try:
                    await asyncio.to_thread(send, broadcaster_id, msg)
                except Exception as e:
                    print(f"[timed] Failed to post in #{login}: {e!r}")
