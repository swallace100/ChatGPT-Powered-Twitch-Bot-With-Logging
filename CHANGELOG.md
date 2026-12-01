# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org).

## Unreleased

### Added

- Add and remove channels on the settings page. The bot joins or leaves right away and updates `INITIAL_CHANNELS` in `appSettings.env`.
- `DASHBOARD_TOKEN`: an optional fixed secret for the settings page's link, so a bookmark keeps working after a restart.
- `DASHBOARD_LAN`: an opt-in setting that lets phones and other computers on your network open the settings page. The link is still required.
- Browser tests for the settings page, run in CI with Chrome.

### Fixed

- A Customization form on the settings page no longer overwrites a file that changed after the page loaded it (from `$reload`, another tab, or a reloaded hand edit). Forms with no unsaved edits update on their own; forms with edits show a notice and offer to load the new version.

## 1.0.0

The first release, covering the work in the roadmap's Phases 1–7.

### Added

- **Any LLM, local or hosted**: Ollama, LM Studio, llama.cpp or any provider with a `/v1/chat/completions` API.
- **Commands**: `$joke`, `$trivia`, `$story`, `$nickname`, `$touchgrass`, `$image` and `$recap` (an AI summary of recent chat).
- **Permissions and cooldowns**: per-channel and per-viewer cooldowns; images and recaps can be limited to mods and VIPs.
- **Mod commands**: `$bot`, `$cooldown`, `$images`, `$recapmode`, `$modmode`, `$reload` and `$modhelp`.
- **Auto-moderation** (off by default): flag or remove links, repeated messages, shouting and blocked words.
- **Customization**: a personality, text commands like `$discord`, and timed messages posted only while chat is active. `$reload` applies edits without restarting.
- **Settings page**: change channel settings and edit the customization files in a browser. Changes are saved across restarts.
- **Reliability**: automatic reconnects, Twitch token refresh, and background command handling so chat is never missed.
- **Chat logging** per channel and day, under `logs/<channel>/<date>/`.
