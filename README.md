# 🎥 AI-Powered Twitch Bot with Logging

![Python](https://img.shields.io/badge/Python-3.13+-blue)
![Twitch API](https://img.shields.io/badge/Twitch-EventSub-purple)
![OpenAI](https://img.shields.io/badge/OpenAI-API-orange)
![Ollama](https://img.shields.io/badge/Ollama-local-black)
![LM Studio](https://img.shields.io/badge/LM%20Studio-local-blueviolet)
![llama.cpp](https://img.shields.io/badge/llama.cpp-local-lightgrey)
![License: MIT](https://img.shields.io/badge/License-MIT-green)
![Build](https://img.shields.io/badge/Status-Ready--to--Run-success)

> An **AI-powered Twitch chatbot** built with Python 3.13+, EventSub WebSockets, and the LLM of your choice.

This bot keeps **Twitch chats lively**, live or offline, by telling jokes, sharing trivia, generating nicknames, and creating AI-generated images while **logging every message** in neatly organized per-channel folders for later review or analytics.

---

## ✨ Features

- **Modern EventSub listener** (no deprecated IRC)
- **Bring your own LLM**: run free on a local model (Ollama, LM Studio, llama.cpp) or use any hosted provider with a compatible API
- **Built-in fun commands**:
  | Command | Description |
  |----------|-------------|
  | `$about` | Introductory message |
  | `$inputs` | List available commands |
  | `$joke` | Generates a fresh, original Twitch-friendly joke |
  | `$nickname` | Suggests a quirky nickname |
  | `$story` | Tiny wholesome micro-stories |
  | `$touchgrass` | Gentle self-care reminders |
  | `$trivia` | Surprising trivia facts |
  | `$image <desc>` | AI-generated images (off, on, or mods/VIPs only) |
  | `$recap [minutes]` | AI summary of recent chat for people who just arrived |
- **Mod controls**: pause the bot, change cooldowns, and control who can use images and recaps from chat
- **Settings page**: change channel settings, the personality, text commands, timed messages and moderation rules in your browser, saved across restarts
- **Auto-moderation** (off by default): flag or remove links, spam, caps and blocked words
- **Make it yours**: give the bot a personality, add text commands like `$discord`, and post timed messages while chat is active; change them without restarting
- **Structured chat logging** to `logs/<channel>/<date>/`
- **Per-channel and per-viewer cooldowns** to avoid spam
- **Clean modular architecture** (LLM service, Twitch API helper, command registry)

---

## 🏗️ Architecture

```bash
bot/
  __init__.py
  bootstrap.py         # Loads settings from .env and builds shared services
  eventsub_bot.py      # WebSocket session, subscriptions and Helix calls
  commands/
    __init__.py
    registry.py        # CommandRegistry + CommandContext
    builtins.py        # about, inputs, joke, nickname, story, trivia, image
    mod.py             # mod-only controls: bot, cooldown, images, recapmode, modmode, reload, modhelp
    recap.py           # $recap: summarize recent chat from the logs
    custom.py          # text commands from resources/commands.json
  services/
    llm_service.py     # Text + image generation via any compatible LLM server
  handlers.py          # Message dispatch bridge
  twitch_auth.py       # Token validation, refresh and authenticated Helix requests
  channel_state.py     # Per-channel settings (checked and saved) and cooldowns
  dashboard.py         # Settings page server (localhost only)
  static/              # The settings page: index.html, app.js, style.css
  customization.py     # Reads and checks personality, custom commands and timed messages
  customizer.py        # Applies those files (and moderation rules); reloads and saves them
  timed_messages.py    # Posts timed messages while chat is active
  moderation.py        # Rule-based auto-moderation (flag, delete, timeout)
  app.py               # Wire everything together and run
resources/
  appSettings.env_example
  personality.txt_example
  commands.json_example
  timed_messages.json_example
  moderation.json_example
tests/
  test_*.py
```

## Requirements

- Python 3.13+
- Dependencies:

```bash
make install
```

or for development

```bash
make install-dev
```

- Accounts
  - Twitch Dev account: [Twitch Dev Console](https://dev.twitch.tv/console/apps)
  - An LLM: either a local server such as [Ollama](https://ollama.com) (free), or an API key from a hosted provider

## 🔑 Configuration

Copy and edit the example environment file:

```bash
cp resources/appSettings.env_example resources/appSettings.env
```

Populate it with your Twitch credentials and LLM settings:

```env
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.2
LLM_API_KEY=
TWITCH_CLIENT_ID=your_client_id
TWITCH_CLIENT_SECRET=your_secret
TWITCH_ACCESS_TOKEN=
TWITCH_REFRESH_TOKEN=
TWITCH_BOT_ID=your_numeric_id
INITIAL_CHANNELS=riotgames
PREFIX=$
RUN_WHEN_LIVE=true
IMAGES_MODE=off
COOLDOWN_SECONDS=10
USER_COOLDOWN_SECONDS=30
LOG_DIRECTORY=logs
```

Bot behavior settings:

| Setting | Default | What it does |
|---|---|---|
| `RUN_WHEN_LIVE` | `true` | Answer commands during a stream. `false` = only while offline. Chat is logged either way. |
| `IMAGES_MODE` | `off` | Who can use `$image`: `off`, `on` (everyone), or `mods` (mods, VIPs and the broadcaster). Only turn it on if your LLM server supports image generation. |
| `COOLDOWN_SECONDS` | `10` | After the bot replies, how long before anyone in that channel can trigger another command. |
| `USER_COOLDOWN_SECONDS` | `30` | How long before the same viewer can use a command again. |
| `RECAP_MODE` | `on` | Who can use `$recap`: `off`, `on` (everyone), or `mods` (mods, VIPs and the broadcaster). |
| `RECAP_MINUTES` | `15` | Minutes of chat `$recap` summarizes when no number is given (max 120). |
| `RECAP_COOLDOWN_SECONDS` | `300` | Time between recaps in a channel. |
| `MODERATION_MODE` | `off` | Auto-moderation: `off`, `flag` (log only) or `on` (delete or time out). See [Auto-moderation](#-auto-moderation). |
| `DASHBOARD_PORT` | blank (off) | Port for the [settings page](#%EF%B8%8F-settings-page), e.g. `8080`. |
| `DASHBOARD_TOKEN` | blank (new each start) | A fixed secret for the settings page's link (16+ characters), so bookmarks keep working. |
| `DASHBOARD_LAN` | `false` | Let other devices on your network open the settings page. See [Opening it from another device](#opening-it-from-another-device). |

Then run the helper to obtain a valid Twitch access token:

```bash
python get_tokens.py
```

The script will guide you through Twitch’s Device Code flow, open your browser, and update `resources/appSettings.env` automatically.

Keep the `TWITCH_REFRESH_TOKEN` it saves. Twitch access tokens expire after a few hours; the bot uses the refresh token to get a new one automatically and writes the new tokens back to `resources/appSettings.env`. If refreshing ever fails (for example, after you change your Twitch password), run `python get_tokens.py` again.

### 🔌 Staying connected

The bot is built to run unattended through a whole stream:

- If the connection to Twitch drops or goes quiet, it reconnects on its own, waiting 1s, 2s, 4s… (up to 60s) between attempts, and re-subscribes to chat.
- When Twitch asks it to move to another server, it switches without missing chat.
- It checks its Twitch token every hour and refreshes it before it expires, or immediately if Twitch rejects it.

### 🖥️ Choosing an LLM

The bot works with any server that implements the common `/v1/chat/completions` API. Three settings control it:

| Setting | Required | What it is |
|---|---|---|
| `LLM_BASE_URL` | Yes | The server's API address |
| `LLM_MODEL` | Yes | The model name on that server |
| `LLM_API_KEY` | Hosted only | Your provider's API key; leave blank for a local server |

The bot won't start until `LLM_BASE_URL` and `LLM_MODEL` are set.

**Local with Ollama (free).** Install [Ollama](https://ollama.com), then pull a model:

```bash
ollama pull llama3.2
```

```env
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.2
LLM_API_KEY=
```

**Local with LM Studio (free).** Load a model in [LM Studio](https://lmstudio.ai), start its local server, and use the model name it shows:

```env
LLM_BASE_URL=http://localhost:1234/v1
LLM_MODEL=<model name from LM Studio>
LLM_API_KEY=
```

**Hosted, e.g. OpenAI (paid per command).** OpenAI also supports image generation, so `$image` can be turned on with `IMAGES_MODE`:

```env
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_API_KEY=sk-...
IMAGES_MODE=mods
```

Other hosted providers work the same way: use their API base URL, a model they offer, and your key.

Notes:

- Leave `IMAGES_MODE=off` unless your server supports image generation; `$image` then replies that images are turned off.
- Replies are only as good as the model you pick, and a large model on a slow machine may hit the 30-second request timeout. Small instruction-tuned models (3B–8B) are a good starting point.
- **Upgrading from an older version?** Rename `OPENAI_API_KEY` to `LLM_API_KEY` and add `LLM_BASE_URL=https://api.openai.com/v1` and `LLM_MODEL=gpt-4o-mini` to keep the same behavior as before. Replace `IMAGES_ENABLED=true` with `IMAGES_MODE=on` (or `mods`) to keep `$image`.

### 🛡️ Mod commands

Moderators and the broadcaster can control the bot from chat. Viewers and VIPs can't use these; the bot ignores them. Mod commands work even while the bot is paused or on cooldown.

| Command | What it does |
|---|---|
| `$bot off` / `$bot on` | Pause or resume the bot's regular commands. Chat is still logged while paused. |
| `$cooldown <seconds>` | Set the channel cooldown (0–3600). With no number, shows the current cooldowns. |
| `$cooldown user <seconds>` | Set the per-viewer cooldown (0–3600). |
| `$cooldown recap <seconds>` | Set the time between recaps (0–3600). |
| `$recapmode off\|on\|mods` | Change who can use `$recap`. |
| `$modmode off\|flag\|on` | Change auto-moderation for this channel. |
| `$images off\|on\|mods` | Change who can use `$image`. |
| `$reload` | Reload the [customization files](#-customizing-the-bot) after editing them, without restarting. |
| `$modhelp` | List the mod commands. |

Changes apply only to the channel they're typed in, and are saved so they still apply after a restart. You can also make them on the [settings page](#%EF%B8%8F-settings-page). (`$reload` applies to every channel.)

### 🎛️ Settings page

The person running the bot can change the same settings as the mod commands in a browser instead of typing them in chat. Set a port in `appSettings.env`:

```env
DASHBOARD_PORT=8080
```

When the bot starts, it prints a link:

```text
[dashboard] Settings page (only from this computer): http://localhost:8080/?token=...
```

Open it to see a card for each channel in `INITIAL_CHANNELS`, with the bot on/off switch, the three cooldowns, who can use images and recaps, and the auto-moderation mode. Each change saves as soon as you make it, and the card shows which settings differ from your env file. **Reset to defaults** puts a channel back on the env values. The page picks up changes mods make in chat every few seconds.

**Adding and removing channels.** Type a channel name under the cards and press **Join**: the bot joins right away and adds the channel to `INITIAL_CHANNELS` in `appSettings.env`, so it rejoins after a restart. **Remove** on a card makes the bot leave and takes the channel out of `INITIAL_CHANNELS`. Its chat logs and saved settings are kept, so adding it again brings them back. The bot always stays in at least one channel.

- **Only from this computer** unless you turn on `DASHBOARD_LAN` (below). By default the page listens on `127.0.0.1`.
- **The link is the key.** It contains a secret, and anyone without it gets "use the link the bot printed". The secret changes every time the bot starts, unless you set `DASHBOARD_TOKEN` to a fixed one (16 or more characters) so a bookmark keeps working. Treat a fixed token like a password.
- If the port is taken, the bot prints a warning and runs without the page.

Below the channels, the **Customization** section edits the personality, text commands, timed messages and moderation rules. These apply to every channel. Each one has its own **Save** button: the bot checks what you typed with the same rules as the files, and if something's wrong it says what to fix and saves nothing. Saved changes are written to the files in `resources/` and take effect right away. If you've edited the files by hand, press **Reload files** (or type `$reload` in chat) to load them.

If a file changes while the page is open (a mod runs `$reload`, or you save from another tab), a form you haven't touched updates on its own. A form with unsaved edits keeps them and shows a notice instead, and saving it is refused so the other change isn't overwritten. **Load the new version** brings in the change; then make your edit again.

#### Opening it from another device

To use the page from a phone or another computer on your network, set `DASHBOARD_LAN=true`. The bot then also prints a link with this computer's network address, such as `http://192.168.1.20:8080/?token=...`. The secret in the link is still required. The connection isn't encrypted, though, so anyone on the same network who can watch its traffic could see the secret. Only turn this on at home or on another network you trust, never on public Wi-Fi. If your computer's firewall asks whether to allow Python on private networks, allow it.

**Where changes are saved.** Changes from the page and from mod commands are written to `resources/channel_settings.json` (git-ignored) and loaded on the next start. Only settings that differ from `appSettings.env` are saved, so anything you haven't changed still follows the env file. To start over, use **Reset to defaults** or delete the file.

### 🚨 Auto-moderation

Off by default. Turn it on with `MODERATION_MODE` in `appSettings.env`, or per channel from chat with `$modmode`:

- **`flag`**: rule-breaking messages are written to `logs/<channel>/moderation.txt` and the console. Nothing is removed and nothing is posted in chat, so it's a safe way to see what the rules would catch before turning them on.
- **`on`**: the message is also deleted, or the user is timed out (set `"action"` in the rules file). Removed messages are still kept in the chat log, and don't trigger commands.

Mods, VIPs, the broadcaster and the bot itself are never moderated.

**Rules** live in `resources/moderation.json` (copy `moderation.json_example`; without the file, the defaults below apply):

```json
{
  "action": "delete",
  "timeout_seconds": 60,
  "flag_notice": false,
  "links": { "enabled": true, "allow": ["twitch.tv", "youtube.com", "youtu.be"] },
  "caps": { "enabled": true, "min_length": 15, "max_percent": 70 },
  "repeats": { "enabled": true, "max_repeats": 3, "window_seconds": 60 },
  "blocked_words": []
}
```

| Setting | What it does |
|---|---|
| `action` | In `on` mode: `delete` the message, or `timeout` the user. |
| `timeout_seconds` | How long a timeout lasts. |
| `flag_notice` | In `flag` mode, also post "Heads up mods: a message from … looks like …" in chat. Off by default. |
| `links` | Catches `http(s)://…`, `www.…` and common domains like `example.com`. Domains in `allow` (and their subdomains, e.g. `clips.twitch.tv`) are fine. |
| `caps` | Catches messages with at least `min_length` letters where more than `max_percent`% are capitals. Emotes don't count. |
| `repeats` | Catches a viewer sending the same message more than `max_repeats` times within `window_seconds`. |
| `blocked_words` | Words or phrases (whole words, any capitalization) that are never allowed. |

**Before using `on`:**

1. Make the bot a moderator in your channel: type `/mod yourbotname` in chat.
2. Re-run `python get_tokens.py`. It now asks for two extra permissions, to delete messages and to time users out.

If either is missing, the bot keeps flagging, logs "no permission" in `moderation.txt`, and prints how to fix it once.

### 📝 Chat recaps

`$recap` summarizes the last 15 minutes of chat (or `$recap 30` for 30, up to 120) in two or three sentences, so viewers who just arrived can catch up. It reads the bot's own chat logs, so it only covers time the bot was running. Commands are left out. The bot's own replies are kept, labelled as the bot, because chat often reacts to them (a joke everyone's laughing at makes no sense without the joke); its earlier recaps and timed messages are left out.

Each recap is one AI request with up to about 6,000 characters of chat, more than other commands use. That's free on a local model; on a paid provider, keep `RECAP_COOLDOWN_SECONDS` high or set `RECAP_MODE=mods`.

### 🎨 Customizing the bot

Three optional files in `resources/` let you make the bot your own (a fourth, `moderation.json`, holds the [moderation rules](#-auto-moderation)). Copy an `_example` file, drop `_example` from the name, and edit it, or edit them all on the [settings page](#%EF%B8%8F-settings-page). Your copies are git-ignored.

After editing a file by hand, type `$reload` in chat (or press **Reload files** on the settings page) to apply it without restarting. If a file has a mistake, `$reload` says what to fix and keeps using the previous version. At startup, a file with a mistake stops the bot with the same message.

**Personality** (`resources/personality.txt`). Describes how the bot talks; it's included in every AI command (`$joke`, `$story`, `$trivia`, `$nickname`). For a one-liner, set `BOT_PERSONALITY=` in `appSettings.env` instead; the file wins if both exist.

```text
You are Sprocket, a cheerful robot sidekick who loves retro games.
You speak with upbeat energy, make the occasional gaming pun, and never punch down.
```

**Text commands** (`resources/commands.json`). Fixed replies that don't use the AI, so they're free and instant. `{user}` becomes the name of the viewer who asked. They follow the same cooldowns and `$bot off` as other commands, show up in `$inputs`, and can't replace built-in or mod commands.

```json
{
  "discord": "Join the community Discord: https://discord.gg/your-invite",
  "hug": "{user} sends a big hug to chat! 🤗"
}
```

**Timed messages** (`resources/timed_messages.json`). Posted in rotation in each channel, but only when at least `interval_minutes` have passed **and** viewers have sent at least `min_chat_messages` since the last one, so the bot never talks to an empty room. Nothing is posted while the bot is paused with `$bot off`.

```json
{
  "interval_minutes": 15,
  "min_chat_messages": 5,
  "messages": [
    "Enjoying the stream? Hit follow so you don't miss the next one!",
    "Try $joke, $trivia or $story to chat with the bot."
  ]
}
```

## 🚀 Usage

```bash
make install-dev
make run
```

Or manually:

```bash
python main.py
```

Once running, the bot:

1. Connects to Twitch's EventSub WebSocket (`wss://eventsub.wss.twitch.tv/ws`).
2. Subscribes to `channel.chat.message` events for each channel listed in `INITIAL_CHANNELS`.
3. Logs every chat message to disk, and runs the matching command when a message starts with a command prefix.
4. Sends replies through `POST /helix/chat/messages` (needs the `user:write:chat` scope).

Example:

```text
[streamer678] user123: $joke
Bot: Why did the GPU go to therapy? It couldn't handle the parallel stress.
```

## 🧪 Testing

Lightweight test suite using `pytest` and `pytest-asyncio`. The tests don't need real Twitch or LLM settings, and they run on every pull request through GitHub Actions, along with Ruff and Black.

```bash
make test
```

To run with coverage:

```bash
pytest --cov=bot
```

## 🧰 Tech Stack

- Python 3.13+
- Twitch EventSub API → [docs](https://dev.twitch.tv/docs/eventsub)
- Any `/v1/chat/completions`-compatible LLM server (local or hosted), via the `openai` Python client library
- dotenv for environment management
- Ruff + Black + pre-commit for linting/formatting
- pytest for testing

## 🧩 Development Workflow

```bash
make install-dev   # Install dev dependencies
make precommit     # Run lint + format hooks
make test          # Run unit tests
```

Hooks are configured in `.pre-commit-config.yaml` and installed by `make install-dev`.

## 🗂️ Logging Output

Each message is saved under:

```txt
logs/<channel>/<YYYY-MM-DD>/<YYYY-MM-DD>.txt
```

Example entry:

```txt
2025-10-07 21:15:34 user123: $story
```

## 🪪 License

This project is distributed under the MIT License — see [LICENSE](./LICENSE) for details.

## 🤝 Contributing

Pull requests are welcome!
Please lint and test before submitting:

```bash
make precommit && make test
```

## 🧠 Author

Steven Wallace
GitHub: https://www.github.com/swallace100
