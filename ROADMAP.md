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
- [ ] Later: a mod command to reload these files without restarting

## ✅ Phase 5 – `$recap`

- [x] Summarize the last N minutes of the channel's chat log (default 15, up to 120)
- [x] Separate, longer cooldown (`RECAP_COOLDOWN_SECONDS`, `$cooldown recap`)
- [x] `RECAP_MODE=off|on|mods` and `$recapmode` to limit it to mods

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
