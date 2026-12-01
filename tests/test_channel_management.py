"""Joining and leaving channels while the bot runs."""

import pytest
import responses
from dotenv import dotenv_values

from bot.eventsub_bot import HELIX, EventSubChatBot

SUBS = f"{HELIX}/eventsub/subscriptions"


@pytest.fixture
def env_file(tmp_path):
    path = tmp_path / "appSettings.env"
    path.write_text("TWITCH_CLIENT_ID=cid\nINITIAL_CHANNELS=foo\n")
    return path


@pytest.fixture
def bot(env_file):
    b = EventSubChatBot(
        client_id="cid",
        access_token="token",
        bot_user_id="42",
        channel_logins=["foo"],
        env_path=str(env_file),
    )
    b._login_to_id = {"foo": "1"}
    b._sub_ids = {"foo": "sub-foo"}
    b._session_id = "session"
    b._session_ready = True
    return b


def saved_channels(env_file):
    return dotenv_values(env_file)["INITIAL_CHANNELS"]


async def test_add_channel_subscribes_and_saves(bot, env_file):
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{HELIX}/users", json={"data": [{"id": "2"}]})
        rsps.add(responses.POST, SUBS, json={"data": [{"id": "sub-bar"}]})
        message = await bot.add_channel("#Bar ")

    assert message == "Joined #bar."
    assert bot.channel_logins == ["foo", "bar"]
    assert bot._login_to_id["bar"] == "2"
    assert bot._sub_ids["bar"] == "sub-bar"
    assert saved_channels(env_file) == "foo,bar"
    assert dotenv_values(env_file)["TWITCH_CLIENT_ID"] == "cid"  # rest untouched


async def test_add_channel_while_reconnecting_waits_for_the_next_session(bot):
    bot._session_ready = False
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{HELIX}/users", json={"data": [{"id": "2"}]})
        await bot.add_channel("bar")  # no subscription request yet
    assert "bar" in bot._login_to_id  # _subscribe_all picks it up


@pytest.mark.parametrize(
    "name, error",
    [
        ("foo", "already in"),
        ("not a name", "letters, numbers or underscores"),
    ],
)
async def test_add_channel_refuses(bot, name, error):
    with pytest.raises(ValueError, match=error):
        await bot.add_channel(name)


async def test_add_unknown_channel(bot, env_file):
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{HELIX}/users", json={"data": []})
        with pytest.raises(ValueError, match="no Twitch channel named nobody"):
            await bot.add_channel("nobody")
    assert bot.channel_logins == ["foo"]
    assert saved_channels(env_file) == "foo"


async def test_add_channel_twitch_refuses_rolls_back(bot):
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{HELIX}/users", json={"data": [{"id": "2"}]})
        rsps.add(responses.POST, SUBS, json={"message": "nope"}, status=403)
        with pytest.raises(ValueError, match="wouldn't let the bot read #bar"):
            await bot.add_channel("bar")
    assert bot.channel_logins == ["foo"]
    assert "bar" not in bot._login_to_id


async def test_remove_channel_unsubscribes_and_saves(bot, env_file):
    bot.channel_logins.append("bar")
    bot._login_to_id["bar"] = "2"
    bot._sub_ids["bar"] = "sub-bar"
    with responses.RequestsMock() as rsps:
        rsps.add(responses.DELETE, f"{SUBS}?id=sub-bar", status=204)
        message = await bot.remove_channel("bar")

    assert message == "Left #bar."
    assert bot.channel_logins == ["foo"]
    assert "bar" not in bot._login_to_id and "bar" not in bot._sub_ids
    assert saved_channels(env_file) == "foo"


async def test_remove_refuses_the_last_or_unknown_channel(bot):
    with pytest.raises(ValueError, match="at least one channel"):
        await bot.remove_channel("foo")
    with pytest.raises(ValueError, match="isn't in #zed"):
        await bot.remove_channel("zed")


async def test_without_an_env_file_the_change_is_for_this_run_only(tmp_path):
    b = EventSubChatBot(
        client_id="cid", access_token="t", bot_user_id="42", channel_logins=["foo"]
    )
    b._session_ready = False
    with responses.RequestsMock() as rsps:
        rsps.add(responses.GET, f"{HELIX}/users", json={"data": [{"id": "2"}]})
        message = await b.add_channel("bar")
    assert "Add it to INITIAL_CHANNELS" in message
