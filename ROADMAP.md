# Roadmap

Planned work, roughly in order. Each phase is its own branch and pull request.

## ✅ Phase 1 – Core bug fixes

- [x] Log chat during command cooldowns (messages were being dropped)
- [x] Keep reading chat while the AI is answering (commands run in the background)
- [x] Trim replies to Twitch's 500-character limit
- [x] Use the configured prefix in `$about` and `$inputs`

## ✅ Phase 2 – Permissions and cooldowns

- [x] Read chatter badges (mod, VIP, broadcaster) from chat events
- [x] `IMAGES_MODE=off|on|mods`
- [x] Per-channel cooldown (`COOLDOWN_SECONDS`) replacing the global one
- [x] Per-viewer cooldown (`USER_COOLDOWN_SECONDS`)
- [x] Mod-only controls: `$bot on|off`, `$cooldown`, `$images`, `$modhelp`

## ✅ Phase 3 – Reliability

- [x] Reconnect the EventSub websocket automatically, with backoff, including Twitch's `session_reconnect` messages and silent connections
- [x] Refresh the Twitch access token with `TWITCH_REFRESH_TOKEN`, retry on 401 errors, and save new tokens to the env file
- [x] Validate the token hourly and refresh it before it expires

## ✅ Phase 4 – Streamer customization

- [x] Personality: `BOT_PERSONALITY` (or `resources/personality.txt`) used as the system prompt for AI commands
- [x] Custom text commands from `resources/commands.json` (`$discord`, `$socials`, …), no AI call
- [x] Timed messages posted every N minutes, only while chat is active
- [x] Later: a mod command to reload these files without restarting (`$reload`)

## ✅ Phase 5 – `$recap`

- [x] Summarize the last N minutes of the channel's chat log (default 15, up to 120)
- [x] Separate, longer cooldown (`RECAP_COOLDOWN_SECONDS`, `$cooldown recap`)
- [x] `RECAP_MODE=off|on|mods` and `$recapmode` to limit it to mods

## ✅ Phase 6 – Moderation

- [x] `MODERATION_MODE=off|flag|on` (default `off`) and `$modmode` per channel
- [x] Rules in `resources/moderation.json`: links (with an allowlist), repeated messages, excessive caps (emotes ignored), blocked words; mods, VIPs and the broadcaster are exempt
- [x] `flag`: log to `logs/<channel>/moderation.txt` and the console; optional chat notice for mods (`flag_notice`, off by default)
- [x] `on`: delete the message or time the user out (needs the bot to be a mod; `get_tokens.py` now requests the moderator scopes)

## ✅ Phase 7 – Settings page

- [x] Save changed channel settings to `resources/channel_settings.json` and load them on start (only values that differ from the env file); mod commands are saved too
- [x] Settings page at `http://localhost:<DASHBOARD_PORT>` with the same settings as the mod commands, saved as you change them, plus reset to defaults
- [x] Localhost only, with a secret link printed at startup
- [x] Later: edit the personality, text commands, timed messages and moderation rules on the page, and reload them without restarting

## ✅ Phase 8 – Settings page improvements

- [x] A Customization form doesn't overwrite a file that changed after the page loaded it; it shows a notice and offers the new version
- [x] Add and remove channels on the page (saved to `INITIAL_CHANNELS`)
- [x] `DASHBOARD_TOKEN` for a link that stays the same across restarts
- [x] `DASHBOARD_LAN` to open the page from other devices on the network (opt-in, link still required)
- [x] Browser tests for the page in CI, and a `CHANGELOG.md`

## ✅ Cleanup

- [x] Remove unused modules: `bot/config.py`, `bot/twitch_api.py`, `bot/services/logger.py`
- [x] Let tests run without real env settings (lighter `bot/__init__.py`)
- [x] GitHub Actions workflow to run tests on pull requests
- [x] Fix existing Ruff lint errors so `make precommit` passes
