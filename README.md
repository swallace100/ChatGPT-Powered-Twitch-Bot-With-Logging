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
  | `$image <desc>` | AI-generated images |
- **Structured chat logging** to `logs/<channel>/<date>/`
- **Command cooldowns** to avoid spam
- **Clean modular architecture** (LLM service, Twitch API helper, command registry)

---

## 🏗️ Architecture

```bash
bot/
  __init__.py
  config.py            # Loads .env, parses types, sets defaults
  twitch_api.py        # Helix REST calls (send_message, users, streams)
  eventsub_bot.py      # WebSocket session + subscriptions
  commands/
    __init__.py
    registry.py        # CommandRegistry + CommandContext
    builtins.py        # about, inputs, joke, nickname, story, trivia, image
  services/
    llm_service.py     # Text + image generation via any compatible LLM server
    logger.py          # File logging (path management & writes)
  handlers.py          # Message dispatch bridge
  app.py               # Wire everything together and run
resources/
  appSettings.env_example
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

- Acounts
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
LOG_DIRECTORY=logs
```

`RUN_WHEN_LIVE` controls whether the bot answers commands during a stream. It defaults to `true`. Set it to `false` to have the bot respond only while the channel is offline; chat is logged either way.

Then run the helper to obtain a valid Twitch access token:

```bash
python get_tokens.py
```

The script will guide you through Twitch’s Device Code flow, open your browser, and update `resources/appSettings.env` automatically.

### 🖥️ Choosing an LLM

The bot works with any server that implements the common `/v1/chat/completions` API. Three settings control it:

| Setting | Required | What it is |
|---|---|---|
| `LLM_BASE_URL` | Yes | The server's API address |
| `LLM_MODEL` | Yes | The model name on that server |
| `LLM_API_KEY` | Hosted only | Your provider's API key; leave blank for a local server |
| `IMAGES_ENABLED` | No | `true` to turn on `$image` (default `false`) |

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

**Hosted, e.g. OpenAI (paid per command).** OpenAI also supports image generation, so `$image` can be turned on:

```env
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_API_KEY=sk-...
IMAGES_ENABLED=true
```

Other hosted providers work the same way: use their API base URL, a model they offer, and your key.

Notes:

- Leave `IMAGES_ENABLED` off unless your server supports image generation; `$image` then replies that images aren't available.
- Replies are only as good as the model you pick, and a large model on a slow machine may hit the 30-second request timeout. Small instruction-tuned models (3B–8B) are a good starting point.
- **Upgrading from an older version?** Rename `OPENAI_API_KEY` to `LLM_API_KEY` and add `LLM_BASE_URL=https://api.openai.com/v1` and `LLM_MODEL=gpt-4o-mini` to keep the same behavior as before. Add `IMAGES_ENABLED=true` to keep `$image`.

## 🚀 Usage

- On startup, the bot connects to Twitch’s EventSub WebSocket (`wss://eventsub.wss.twitch.tv/ws`).
- Subscribes to `channel.chat.message` events for each channel in `INITIAL_CHANNELS`.
- On receiving a chat message:
  - Logs it to disk
  - Checks for command prefixes
  - Dispatches to the matching command handler
- Sends responses back via POST /helix/chat/messages (requires user:write:chat scope).

## Usage

```bash
make install-dev
make run
```

Or manually:

```bash
python main.py
```

Once running, the bot will:

1. Connect to the EventSub WebSocket (`wss://eventsub.wss.twitch.tv/ws`).

2. Subscribe to `channel.chat.message` events for each channel listed in `INITIAL_CHANNELS`.

3. Log all messages and respond when commands are invoked.

Example:

```text
[streamer678] user123: $joke
Bot: Why did the GPU go to therapy? It couldn't handle the parallel stress.
```

## 🧪 Testing

Lightweight test suite using `pytest` and `pytest-asyncio`.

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

Hooks are configured in `pyproject.toml` and automatically installed via `pre-commit`.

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
