from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from bot.channel_state import (
    ACCESS_MODES,
    MODERATION_MODES,
    ChannelSettings,
    ChannelState,
)
from bot.commands import (
    CommandRegistry,
    RecapCommand,
    register_builtins,
    register_mod_commands,
    register_recap,
)
from bot.customization import TimedMessagesConfig
from bot.customizer import Customizations
from bot.moderation import ModerationRules, Moderator
from bot.services.llm_service import LLMService
from bot.timed_messages import TimedMessenger

# Public exports for other modules
__all__ = [
    "ENV_PATH",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "RUN_WHEN_LIVE",
    "DASHBOARD_PORT",
    "DASHBOARD_TOKEN",
    "DASHBOARD_LAN",
    "CLIENT_ID",
    "ACCESS_TOKEN",
    "REFRESH_TOKEN",
    "CLIENT_SECRET",
    "BOT_USER_ID",
    "INITIAL_CHANNELS",
    "LOG_DIR",
    "PREFIXES",
    "registry",
    "channel_state",
    "llm_service",
    "timed_messenger",
    "recap_command",
    "moderator",
    "customizations",
    "require_settings",
]


# -------- configuration loading --------

ENV_PATH: str = "resources/appSettings.env"


def _split_list(val: str | None) -> list[str]:
    """Split a comma/semicolon separated env value into a clean list of strings."""
    raw = (val or "").replace(";", ",")
    return [s.strip().lstrip("#").lower() for s in raw.split(",") if s.strip()]


def _require(keys: list[tuple[str, str]]) -> None:
    """Raise SystemExit if any required env variable is missing."""
    missing = [k for k, v in keys if not v]
    if missing:
        raise SystemExit(
            "Missing required environment variables: "
            + ", ".join(missing)
            + f"\n(Load from {ENV_PATH} or your shell env)"
        )


def _parse_bool(val: str | None, default: bool = False) -> bool:
    """Parse a true/false env value; return `default` when unset or unrecognized."""
    v = (val or "").strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return default


def _parse_seconds(val: str | None, default: float) -> float:
    """Parse a non-negative number of seconds; return `default` if unset or invalid."""
    try:
        n = float((val or "").strip())
    except ValueError:
        return default
    return n if n >= 0 else default


def _parse_access_mode(val: str | None, default: str = "off") -> str:
    """Parse an off/on/mods setting; anything else means `default`."""
    v = (val or "").strip().lower()
    return v if v in ACCESS_MODES else default


def _parse_port(val: str | None) -> int:
    """Parse a port number (1-65535). Blank or 0 means off (0)."""
    v = (val or "").strip()
    if not v:
        return 0
    try:
        port = int(v)
    except ValueError:
        port = -1
    if not 0 <= port <= 65535:
        print(
            f"bootstrap: WARNING: DASHBOARD_PORT={v!r} isn't a port number; page is off."
        )
        return 0
    return port


MIN_DASHBOARD_TOKEN_LENGTH = 16


def _parse_dashboard_token(val: str | None) -> str:
    """Return DASHBOARD_TOKEN if it's long enough to be hard to guess, else ""."""
    v = (val or "").strip()
    if v and len(v) < MIN_DASHBOARD_TOKEN_LENGTH:
        print(
            f"bootstrap: WARNING: DASHBOARD_TOKEN is shorter than "
            f"{MIN_DASHBOARD_TOKEN_LENGTH} characters, so it's ignored and a new "
            "key is made on each start."
        )
        return ""
    return v


def _parse_images_mode(val: str | None) -> str:
    """Parse IMAGES_MODE (off, on, mods); anything else means off."""
    return _parse_access_mode(val, default="off")


def _load_env(env_path: str | os.PathLike = ENV_PATH) -> None:
    """Load environment variables from the given .env path if it exists."""
    p = Path(env_path)
    if not p.exists():
        # Not fatal—`load_dotenv` is a no-op if the file doesn't exist.
        # We still allow variables to come from the shell environment.
        print(
            f"bootstrap: WARNING: env file not found at {p.resolve()}; using shell env only."
        )
    load_dotenv(p)


# Actually load configuration from env/files
_load_env(ENV_PATH)

# AI provider: any server that speaks the /v1/chat/completions API.
LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "") or ""
LLM_MODEL: str = os.getenv("LLM_MODEL", "") or ""
LLM_API_KEY: str = os.getenv("LLM_API_KEY", "") or ""  # blank for local servers
# Short personality line; resources/personality.txt takes precedence if it exists
BOT_PERSONALITY: str = (os.getenv("BOT_PERSONALITY", "") or "").strip()
# $image: off, on (everyone), or mods (mods, VIPs and broadcaster)
IMAGES_MODE: str = _parse_images_mode(os.getenv("IMAGES_MODE"))
# $recap: off, on (default) or mods; window in minutes; seconds between recaps
RECAP_MODE: str = _parse_access_mode(os.getenv("RECAP_MODE"), default="on")
RECAP_MINUTES: float = _parse_seconds(os.getenv("RECAP_MINUTES"), 15) or 15
RECAP_COOLDOWN_SECONDS: float = _parse_seconds(os.getenv("RECAP_COOLDOWN_SECONDS"), 300)
# Moderation: off (default), flag (log only) or on (delete/timeout)
_mod_mode = (os.getenv("MODERATION_MODE") or "").strip().lower()
MODERATION_MODE: str = _mod_mode if _mod_mode in MODERATION_MODES else "off"
# Seconds after a bot reply before the channel / the same viewer can trigger another
COOLDOWN_SECONDS: float = _parse_seconds(os.getenv("COOLDOWN_SECONDS"), 10)
USER_COOLDOWN_SECONDS: float = _parse_seconds(os.getenv("USER_COOLDOWN_SECONDS"), 30)
CLIENT_ID: str = os.getenv("TWITCH_CLIENT_ID", "") or ""
ACCESS_TOKEN: str = os.getenv("TWITCH_ACCESS_TOKEN", "") or ""
# Used to get a new access token when the current one expires
REFRESH_TOKEN: str = os.getenv("TWITCH_REFRESH_TOKEN", "") or ""
CLIENT_SECRET: str = os.getenv("TWITCH_CLIENT_SECRET", "") or ""  # confidential apps only
BOT_USER_ID: str = os.getenv("TWITCH_BOT_ID", "") or ""  # numeric string
INITIAL_CHANNELS: tuple[str, ...] = tuple(_split_list(os.getenv("INITIAL_CHANNELS")))
LOG_DIR: str = os.getenv("LOG_DIRECTORY", "logs")
# Respond to commands while the channel is live (default: yes).
RUN_WHEN_LIVE: bool = _parse_bool(os.getenv("RUN_WHEN_LIVE"), default=True)
PREFIXES: tuple[str, ...] = tuple(_split_list(os.getenv("PREFIX")) or ["$"])
# Port for the settings page on this computer; 0 (or blank) turns it off.
DASHBOARD_PORT: int = _parse_port(os.getenv("DASHBOARD_PORT"))
# Fixed secret key for the page's link, so a bookmark keeps working; blank = new
# key on each start.
DASHBOARD_TOKEN: str = _parse_dashboard_token(os.getenv("DASHBOARD_TOKEN"))
# Let other devices on the network open the page (the link is still required).
DASHBOARD_LAN: bool = _parse_bool(os.getenv("DASHBOARD_LAN"), default=False)


def require_settings() -> None:
    """Exit with a clear message if a required setting is missing.

    Called when the bot starts rather than on import, so the modules (and the
    tests) can be imported without real Twitch or LLM settings.
    """
    _require(
        [
            ("TWITCH_CLIENT_ID", CLIENT_ID),
            ("TWITCH_ACCESS_TOKEN", ACCESS_TOKEN),
            ("TWITCH_BOT_ID", BOT_USER_ID),
            ("LLM_BASE_URL", LLM_BASE_URL),
            ("LLM_MODEL", LLM_MODEL),
        ]
    )


# -------- shared, process-wide services --------

# Command registry + LLM service (initialized once per process)
registry: CommandRegistry = CommandRegistry(prefixes=PREFIXES)
channel_state: ChannelState = ChannelState(
    ChannelSettings(
        images_mode=IMAGES_MODE,
        cooldown_seconds=COOLDOWN_SECONDS,
        user_cooldown_seconds=USER_COOLDOWN_SECONDS,
        recap_mode=RECAP_MODE,
        recap_cooldown_seconds=RECAP_COOLDOWN_SECONDS,
        moderation_mode=MODERATION_MODE,
    )
)
llm_service: LLMService = LLMService(
    base_url=LLM_BASE_URL,
    model=LLM_MODEL,
    api_key=LLM_API_KEY,
    log_dir=LOG_DIR,
)
register_builtins(registry, llm_service, channel_state)
recap_command: RecapCommand = register_recap(
    registry,
    RecapCommand(
        llm_service,
        channel_state,
        log_dir=LOG_DIR,
        default_minutes=RECAP_MINUTES,
        prefixes=PREFIXES,
    ),
)
timed_messenger: TimedMessenger = TimedMessenger(TimedMessagesConfig(), channel_state)
moderator: Moderator = Moderator(ModerationRules(), channel_state, LOG_DIR)
# The files in resources/: personality, text commands, timed messages and
# moderation rules. $reload and the settings page reload them while running.
customizations: Customizations = Customizations(
    registry,
    llm_service,
    timed_messenger,
    moderator,
    recap_command,
    env_personality=BOT_PERSONALITY,
)
register_mod_commands(registry, channel_state, reload=customizations.reload)
# Loaded after the built-in and mod commands so text commands can't replace them.
customizations.load_all()
