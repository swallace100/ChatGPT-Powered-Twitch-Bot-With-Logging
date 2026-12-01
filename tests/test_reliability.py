import asyncio
import json

import pytest

import bot.eventsub_bot as eb
from bot.eventsub_bot import WS_URL, EventSubChatBot
from bot.twitch_auth import REFRESH_MARGIN_SECONDS, TOKEN_URL, TwitchAuth

# ---------------- token handling ----------------


class Resp:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data or {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeHttp:
    """Stands in for `requests`: answers 401 to the old token, 200 to the new one."""

    def __init__(self, refresh_status=200, validate=None):
        self.refresh_status = refresh_status
        self.validate = validate  # (status, expires_in) for /validate
        self.requests = []
        self.refreshes = 0

    def request(self, method, url, headers=None, **kwargs):
        self.requests.append((method, url, headers))
        if "validate" in url:
            status, expires = self.validate
            return Resp(status, {"expires_in": expires})
        if headers["Authorization"] == "Bearer old":
            return Resp(401)
        return Resp(200, {"data": []})

    def post(self, url, data=None, timeout=None):
        assert url == TOKEN_URL
        self.refreshes += 1
        if self.refresh_status != 200:
            return Resp(self.refresh_status)
        return Resp(200, {"access_token": "new", "refresh_token": "new-refresh"})


def test_request_refreshes_on_401_and_retries():
    http = FakeHttp()
    auth = TwitchAuth("cid", "old", refresh_token="r", http=http)

    r = auth.request("GET", "https://api.twitch.tv/helix/users")

    assert r.status_code == 200
    assert http.refreshes == 1
    assert auth.access_token == "new" and auth.refresh_token == "new-refresh"
    assert [h["Authorization"] for _, _, h in http.requests] == [
        "Bearer old",
        "Bearer new",
    ]


def test_refresh_saves_tokens_and_keeps_other_settings(tmp_path):
    env = tmp_path / "appSettings.env"
    env.write_text(
        "LLM_MODEL=llama3.2\nTWITCH_ACCESS_TOKEN=old\nTWITCH_REFRESH_TOKEN=r\n",
        encoding="utf-8",
    )
    auth = TwitchAuth("cid", "old", refresh_token="r", env_path=env, http=FakeHttp())

    assert auth.refresh()

    text = env.read_text(encoding="utf-8")
    assert "LLM_MODEL=llama3.2" in text
    assert "TWITCH_ACCESS_TOKEN=new" in text
    assert "TWITCH_REFRESH_TOKEN=new-refresh" in text


def test_without_refresh_token_401_is_returned():
    http = FakeHttp()
    auth = TwitchAuth("cid", "old", http=http)
    assert auth.request("GET", "https://x").status_code == 401
    assert http.refreshes == 0


def test_failed_refresh_keeps_old_token():
    auth = TwitchAuth("cid", "old", refresh_token="r", http=FakeHttp(refresh_status=400))
    assert auth.refresh() is False
    assert auth.access_token == "old"


def test_no_second_refresh_if_token_already_replaced():
    http = FakeHttp()
    auth = TwitchAuth("cid", "new", refresh_token="r", http=http)
    assert auth.refresh(stale_token="old") is True
    assert http.refreshes == 0


@pytest.mark.parametrize(
    ("validate", "refreshes"),
    [
        ((401, 0), 1),  # rejected
        ((200, 100), 1),  # about to expire
        ((200, REFRESH_MARGIN_SECONDS + 600), 0),  # plenty of time left
        ((200, 0), 0),  # token that doesn't expire
    ],
)
def test_ensure_fresh(validate, refreshes):
    http = FakeHttp(validate=validate)
    auth = TwitchAuth("cid", "tok", refresh_token="r", http=http)
    assert auth.ensure_fresh()
    assert http.refreshes == refreshes


# ---------------- websocket reconnects ----------------


def _frame(mtype, payload=None):
    return json.dumps({"metadata": {"message_type": mtype}, "payload": payload or {}})


def _welcome(keepalive=10):
    return _frame(
        "session_welcome",
        {"session": {"id": "s1", "keepalive_timeout_seconds": keepalive}},
    )


def _chat(text):
    return _frame(
        "notification",
        {
            "subscription": {"type": "channel.chat.message"},
            "event": {
                "broadcaster_user_login": "chan",
                "broadcaster_user_id": "1",
                "chatter_user_login": "viewer",
                "message": {"text": text},
            },
        },
    )


class FakeWS:
    """Plays back a script. Items are frames to return or exceptions to raise;
    once the script runs out, recv() waits forever (a silent connection)."""

    def __init__(self, script):
        self.script = list(script)
        self.closed = False

    async def recv(self):
        if not self.script:
            await asyncio.Event().wait()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def close(self):
        self.closed = True


class FakeConnect:
    def __init__(self, sockets):
        self.sockets = list(sockets)  # (expected_url, FakeWS)
        self.urls = []

    async def __call__(self, url, **kwargs):
        expected, ws = self.sockets.pop(0)
        assert url == expected
        self.urls.append(url)
        return ws


def _make_bot(tmp_path, connect, monkeypatch):
    bot = EventSubChatBot(
        client_id="cid",
        access_token="tok",
        bot_user_id="42",
        channel_logins=["chan"],
        log_directory=str(tmp_path),
        connect=connect,
    )
    bot._login_to_id = {"chan": "1"}
    bot.subscribe_calls = 0
    bot.seen = []

    async def fake_subscribe_all():
        bot.subscribe_calls += 1

    async def record_and_stop(event):
        bot.seen.append(event["message"]["text"])
        bot._stopping = True

    bot._subscribe_all = fake_subscribe_all
    bot._on_chat_message = record_and_stop

    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(eb.asyncio, "sleep", fake_sleep)
    return bot, sleeps


@pytest.mark.asyncio
async def test_session_reconnect_switches_server_without_resubscribing(
    tmp_path, monkeypatch
):
    old = FakeWS(
        [
            _welcome(),
            _frame(
                "session_reconnect",
                {"session": {"reconnect_url": "wss://new.example/ws"}},
            ),
        ]
    )
    new = FakeWS([_welcome(), _chat("hi from new server")])
    connect = FakeConnect([(WS_URL, old), ("wss://new.example/ws", new)])
    bot, sleeps = _make_bot(tmp_path, connect, monkeypatch)

    await asyncio.wait_for(bot._run_forever(), timeout=2)

    assert bot.seen == ["hi from new server"]
    assert old.closed
    assert bot.subscribe_calls == 1  # subscriptions carry over
    assert sleeps == []


@pytest.mark.asyncio
async def test_dropped_connection_reconnects_and_resubscribes(tmp_path, monkeypatch):
    first = FakeWS([_welcome(), ConnectionError("network down")])
    second = FakeWS([_welcome(), _chat("back online")])
    connect = FakeConnect([(WS_URL, first), (WS_URL, second)])
    bot, sleeps = _make_bot(tmp_path, connect, monkeypatch)

    await asyncio.wait_for(bot._run_forever(), timeout=2)

    assert bot.seen == ["back online"]
    assert bot.subscribe_calls == 2
    assert sleeps == [eb.RECONNECT_MIN_SECONDS]


@pytest.mark.asyncio
async def test_silent_connection_times_out_and_reconnects(tmp_path, monkeypatch):
    monkeypatch.setattr(eb, "KEEPALIVE_GRACE_SECONDS", 0.01)
    silent = FakeWS([_welcome(keepalive=0.01)])  # then nothing
    second = FakeWS([_welcome(), _chat("hello again")])
    connect = FakeConnect([(WS_URL, silent), (WS_URL, second)])
    bot, _ = _make_bot(tmp_path, connect, monkeypatch)

    await asyncio.wait_for(bot._run_forever(), timeout=2)

    assert bot.seen == ["hello again"]
    assert silent.closed


@pytest.mark.asyncio
async def test_backoff_grows_while_connections_keep_failing(tmp_path, monkeypatch):
    sockets = [(WS_URL, FakeWS([ConnectionError("refused")])) for _ in range(4)]
    sockets.append((WS_URL, FakeWS([_welcome(), _chat("finally")])))
    bot, sleeps = _make_bot(tmp_path, FakeConnect(sockets), monkeypatch)

    await asyncio.wait_for(bot._run_forever(), timeout=2)

    assert sleeps == [1, 2, 4, 8]
    assert bot.seen == ["finally"]
