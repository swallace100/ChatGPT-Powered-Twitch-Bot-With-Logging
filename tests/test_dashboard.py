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
async def client(state):
    dashboard = Dashboard(state, lambda: ["chan", "Other"], port=0, token=TOKEN)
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


async def test_start_and_stop_on_a_real_port(state):
    dashboard = Dashboard(state, lambda: ["chan"], port=0)
    await dashboard.start()
    await dashboard.stop()
    assert dashboard.token and dashboard.token in dashboard.url
