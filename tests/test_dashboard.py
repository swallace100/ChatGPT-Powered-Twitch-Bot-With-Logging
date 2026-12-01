"""The settings page: access control and the JSON API."""

import json

import pytest
from aiohttp import CookieJar
from aiohttp.test_utils import TestClient, TestServer

from bot.channel_state import ChannelState
from bot.dashboard import COOKIE_NAME, Dashboard

TOKEN = "test-token"


@pytest.fixture
def state(tmp_path):
    return ChannelState(save_path=tmp_path / "channel_settings.json")


@pytest.fixture
async def client(state, custom):
    dashboard = Dashboard(
        state, lambda: ["chan", "Other"], port=0, token=TOKEN, customizations=custom
    )
    # unsafe=True lets the test cookie jar keep cookies set by 127.0.0.1
    async with TestClient(
        TestServer(dashboard.make_app()), cookie_jar=CookieJar(unsafe=True)
    ) as c:
        yield c


async def sign_in(client):
    r = await client.get(f"/?token={TOKEN}", allow_redirects=False)
    assert r.status == 302 and r.headers["Location"] == "/"
    assert r.cookies[COOKIE_NAME]["httponly"]
    assert r.cookies[COOKIE_NAME]["samesite"] == "Strict"


async def test_everything_needs_the_key(client):
    page = await client.get("/")
    assert page.status == 401
    assert "link the bot printed" in await page.text()

    api = await client.get("/api/settings")
    assert api.status == 401

    wrong = await client.get("/?token=nope", allow_redirects=False)
    assert wrong.status == 401
    assert COOKIE_NAME not in wrong.cookies


async def test_link_signs_in_and_serves_the_page(client):
    await sign_in(client)
    page = await client.get("/")
    assert page.status == 200
    assert "<title>Bot settings</title>" in await page.text()
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    for asset in ("/app.js", "/style.css"):
        assert (await client.get(asset)).status == 200


async def test_other_host_names_are_refused(client):
    await sign_in(client)
    r = await client.get("/api/settings", headers={"Host": "evil.example:8080"})
    assert r.status == 403


async def test_lists_channels_with_settings(client):
    await sign_in(client)
    data = await (await client.get("/api/settings")).json()

    assert [c["name"] for c in data["channels"]] == ["chan", "other"]
    assert data["channels"][0]["settings"]["cooldown_seconds"] == 10
    assert data["channels"][0]["changed"] == []
    assert data["defaults"]["recap_mode"] == "on"
    assert data["options"]["moderation_modes"] == ["off", "flag", "on"]


async def test_change_is_applied_and_saved(client, state, tmp_path):
    await sign_in(client)
    r = await client.patch("/api/channels/chan", json={"enabled": False})
    assert r.status == 200
    body = await r.json()
    assert body["settings"]["enabled"] is False
    assert body["changed"] == ["enabled"]

    assert state.settings("chan").enabled is False
    saved = json.loads((tmp_path / "channel_settings.json").read_text())
    assert saved == {"chan": {"enabled": False}}


async def test_bad_value_is_refused_with_a_reason(client, state):
    await sign_in(client)
    r = await client.patch("/api/channels/chan", json={"cooldown_seconds": 99999})
    assert r.status == 400
    assert "0 to 3600" in (await r.json())["error"]
    assert state.settings("chan").cooldown_seconds == 10


async def test_unknown_channel_is_404(client):
    await sign_in(client)
    r = await client.patch("/api/channels/stranger", json={"enabled": False})
    assert r.status == 404


async def test_changes_must_be_json(client, state):
    await sign_in(client)
    r = await client.patch(
        "/api/channels/chan",
        data="enabled=false",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status == 415
    assert state.settings("chan").enabled is True


async def test_reset(client, state):
    await sign_in(client)
    state.update("chan", {"images_mode": "mods"})
    r = await client.post("/api/channels/chan/reset", json={})
    assert r.status == 200
    assert (await r.json())["changed"] == []
    assert state.settings("chan").images_mode == "off"


# ---------------- customization files ----------------


async def test_customization_needs_the_key(client):
    assert (await client.get("/api/customization")).status == 401
    r = await client.put("/api/customization/commands", json={"x": "y"})
    assert r.status == 401


async def test_customization_lists_what_is_in_use(client, custom):
    custom.save_commands({"discord": "Join us"})
    await sign_in(client)
    data = await (await client.get("/api/customization")).json()

    assert data["available"] is True
    assert data["prefix"] == "$"
    assert data["commands"] == {"discord": "Join us"}
    assert data["personality"]["source"] == "env"
    assert data["moderation"]["action"] == "delete"


async def test_customization_hidden_without_customizations(state):
    dashboard = Dashboard(state, lambda: ["chan"], port=0, token=TOKEN)
    async with TestClient(
        TestServer(dashboard.make_app()), cookie_jar=CookieJar(unsafe=True)
    ) as c:
        await sign_in(c)
        assert await (await c.get("/api/customization")).json() == {"available": False}


async def test_save_text_commands(client, custom, custom_paths):
    await sign_in(client)
    r = await client.put("/api/customization/commands", json={"hug": "{user} hugs"})
    assert r.status == 200
    assert (await r.json())["commands"] == {"hug": "{user} hugs"}
    assert json.loads(custom_paths.commands.read_text()) == {"hug": "{user} hugs"}


async def test_save_refuses_mistakes_with_a_reason(client, custom_paths):
    await sign_in(client)
    r = await client.put("/api/customization/commands", json={"joke": "mine"})
    assert r.status == 400
    assert "built-in" in (await r.json())["error"]
    assert not custom_paths.commands.exists()

    r = await client.put("/api/customization/timed_messages", json={"messages": [""]})
    assert r.status == 400


async def test_save_personality(client, custom):
    await sign_in(client)
    r = await client.put("/api/customization/personality", json={"text": "Be kind."})
    assert r.status == 200
    assert (await r.json())["personality"]["source"] == "file"
    assert custom.llm.personality == "Be kind."


async def test_unknown_customization_file(client):
    await sign_in(client)
    r = await client.put("/api/customization/secrets", json={})
    assert r.status == 404


async def test_reload_from_the_page(client, custom, custom_paths):
    await sign_in(client)
    custom_paths.commands.write_text('{"so": "hand-edited"}')
    custom_paths.moderation.write_text("{oops")
    r = await client.post("/api/customization/reload", json={})
    body = await r.json()

    assert r.status == 200
    assert body["customization"]["commands"] == {"so": "hand-edited"}
    assert list(body["errors"]) == ["moderation.json"]
    assert "kept as before" in body["message"]


async def test_save_is_refused_if_the_file_changed_since_it_was_loaded(client, custom):
    await sign_in(client)
    data = await (await client.get("/api/customization")).json()
    loaded = data["versions"]["commands"]

    custom.save_commands({"discord": "changed by $reload"})  # someone else's change
    r = await client.put(
        "/api/customization/commands",
        json={"hug": "mine"},
        headers={"If-Match": loaded},
    )
    assert r.status == 409
    assert (await r.json())["conflict"] is True
    assert custom.commands == {"discord": "changed by $reload"}

    fresh = await (await client.get("/api/customization")).json()
    r = await client.put(
        "/api/customization/commands",
        json={"hug": "mine"},
        headers={"If-Match": fresh["versions"]["commands"]},
    )
    assert r.status == 200
    assert (await r.json())["versions"]["commands"] != fresh["versions"]["commands"]


# ---------------- joining and leaving channels ----------------


class FakeManager:
    def __init__(self, channels):
        self.channels = channels

    async def add_channel(self, login):
        if login == "nobody":
            raise ValueError("There's no Twitch channel named nobody.")
        if login == "offline":
            raise ConnectionError("network down")
        self.channels.append(login)
        return f"Joined #{login}."

    async def remove_channel(self, login):
        self.channels.remove(login)
        return f"Left #{login}."


@pytest.fixture
async def managed(state):
    channels = ["chan", "other"]
    dashboard = Dashboard(
        state,
        lambda: channels,
        port=0,
        token=TOKEN,
        manager=FakeManager(channels),
    )
    async with TestClient(
        TestServer(dashboard.make_app()), cookie_jar=CookieJar(unsafe=True)
    ) as c:
        await sign_in(c)
        yield c, channels


async def test_add_and_remove_channels(managed):
    client, channels = managed
    assert (await (await client.get("/api/settings")).json())["can_manage_channels"]

    r = await client.post("/api/channels", json={"name": "newchan"})
    assert r.status == 200 and (await r.json())["message"] == "Joined #newchan."
    assert channels == ["chan", "other", "newchan"]

    r = await client.delete("/api/channels/other", json={})
    assert r.status == 200
    assert channels == ["chan", "newchan"]


async def test_add_channel_errors(managed):
    client, _ = managed
    r = await client.post("/api/channels", json={"name": "nobody"})
    assert r.status == 400 and "no Twitch channel" in (await r.json())["error"]
    r = await client.post("/api/channels", json={"name": "offline"})
    assert r.status == 502 and "Couldn't reach Twitch" in (await r.json())["error"]
    r = await client.post("/api/channels", json={"name": "  "})
    assert r.status == 400


async def test_channels_cant_be_managed_without_a_manager(client):
    await sign_in(client)
    assert not (await (await client.get("/api/settings")).json())["can_manage_channels"]
    assert (await client.post("/api/channels", json={"name": "x"})).status == 404


# ---------------- network access and the key ----------------


async def test_lan_mode_allows_other_addresses_but_still_needs_the_key(state):
    dashboard = Dashboard(state, lambda: ["chan"], port=8080, token=TOKEN, lan=True)
    assert dashboard.host == "0.0.0.0"  # noqa: S104
    async with TestClient(
        TestServer(dashboard.make_app()), cookie_jar=CookieJar(unsafe=True)
    ) as c:
        other_device = {"Host": "192.168.1.20:8080"}
        assert (await c.get("/api/settings", headers=other_device)).status == 401
        await sign_in(c)
        assert (await c.get("/api/settings", headers=other_device)).status == 200


def test_lan_links_only_when_lan_is_on(state, monkeypatch):
    monkeypatch.setattr("bot.dashboard.lan_addresses", lambda: ["192.168.1.20"])
    off = Dashboard(state, lambda: [], port=8080, token=TOKEN)
    on = Dashboard(state, lambda: [], port=8080, token=TOKEN, lan=True)
    assert off.host == "127.0.0.1" and off.lan_urls() == []
    assert on.lan_urls() == [f"http://192.168.1.20:8080/?token={TOKEN}"]


def test_dashboard_token_setting():
    from bot.bootstrap import _parse_dashboard_token

    assert _parse_dashboard_token("") == ""
    assert _parse_dashboard_token("too-short") == ""
    assert _parse_dashboard_token("  a-long-enough-secret  ") == "a-long-enough-secret"


async def test_start_and_stop_on_a_real_port(state):
    dashboard = Dashboard(state, lambda: ["chan"], port=0)
    await dashboard.start()
    await dashboard.stop()
    assert dashboard.token and dashboard.token in dashboard.url
