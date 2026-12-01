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

## Phase 3 – Reliability

Recommended before long live streams: the bot runs during streams by default, so a dropped connection or expired token makes it go silent and stop logging.

- [ ] Reconnect the EventSub websocket automatically, with backoff, including Twitch's `session_reconnect` messages
- [ ] Refresh the Twitch access token with `TWITCH_REFRESH_TOKEN` and retry on 401 errors

## Phase 4 – Streamer customization

- [ ] Personality: `BOT_PERSONALITY` (or `resources/personality.txt`) used as the system prompt for AI commands
- [ ] Custom text commands from `resources/commands.json` (`$discord`, `$socials`, …), no AI call
- [ ] Timed messages posted every N minutes, only while chat is active

## Phase 5 – `$recap`

- [ ] Summarize the last N minutes of the channel's chat log (default 15)
- [ ] Separate, longer cooldown; option to limit it to mods

## Phase 6 – Moderation

- [ ] `MODERATION_MODE=off|flag|on` (default `off`)
- [ ] Rules: links (mods, VIPs and an allowlist exempt), repeated-message spam, excessive caps, blocked-words file
- [ ] `flag`: log to `logs/<channel>/moderation.txt` and the console
- [ ] `on`: delete the message or apply a short timeout (needs the bot to be a mod and extra Twitch scopes in `get_tokens.py`)
- [ ] Decide: should `flag` also post a short notice for mods in chat?

## Cleanup (any time)

- [ ] Remove unused modules: `bot/config.py`, `bot/twitch_api.py`, `bot/services/logger.py`
- [ ] Let tests run without real env settings (lighter `bot/__init__.py`)
- [ ] GitHub Actions workflow to run tests on pull requests
- [ ] Fix existing Ruff lint errors so `make precommit` passes
