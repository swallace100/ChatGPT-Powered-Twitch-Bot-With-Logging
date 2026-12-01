"""Checking, saving and loading per-channel settings."""

import json

import pytest

from bot.channel_state import ChannelSettings, ChannelState, check_setting
from bot.commands import CommandContext, CommandRegistry, register_mod_commands


@pytest.mark.parametrize(
    "name, value",
    [
        ("enabled", "yes"),
        ("enabled", 1),
        ("images_mode", "sometimes"),
        ("moderation_mode", "mods"),
        ("cooldown_seconds", -1),
        ("cooldown_seconds", 3601),
        ("cooldown_seconds", True),
        ("cooldown_seconds", "10"),
        ("cooldown_seconds", float("nan")),
        ("not_a_setting", 1),
    ],
)
def test_check_setting_rejects_bad_values(name, value):
    with pytest.raises(ValueError):
        check_setting(name, value)


def test_check_setting_accepts_good_values():
    assert check_setting("enabled", False) is False
    assert check_setting("recap_mode", "mods") == "mods"
    assert check_setting("moderation_mode", "flag") == "flag"
    assert check_setting("user_cooldown_seconds", 45) == 45.0


def test_update_applies_nothing_if_any_value_is_bad():
    state = ChannelState()
    with pytest.raises(ValueError):
        state.update("chan", {"cooldown_seconds": 20, "images_mode": "nope"})
    assert state.settings("chan").cooldown_seconds == 10


def test_without_a_save_file_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ChannelState().update("chan", {"enabled": False})
    assert list(tmp_path.iterdir()) == []


def test_only_changed_settings_are_saved(tmp_path):
    path = tmp_path / "channel_settings.json"
    state = ChannelState(save_path=path)
    state.update("chan", {"cooldown_seconds": 30, "images_mode": "off"})  # off = default
    state.update("other", {"enabled": True})  # also the default

    assert json.loads(path.read_text()) == {"chan": {"cooldown_seconds": 30.0}}


def test_saved_settings_load_on_next_start(tmp_path):
    path = tmp_path / "channel_settings.json"
    ChannelState(save_path=path).update(
        "chan", {"enabled": False, "moderation_mode": "flag"}
    )

    reloaded = ChannelState(save_path=path)
    s = reloaded.settings("chan")
    assert s.enabled is False and s.moderation_mode == "flag"
    assert reloaded.changed("chan") == {"enabled": False, "moderation_mode": "flag"}


def test_unchanged_settings_follow_new_env_defaults(tmp_path):
    path = tmp_path / "channel_settings.json"
    ChannelState(save_path=path).update("chan", {"cooldown_seconds": 30})

    # The env file's per-viewer cooldown changed between runs.
    reloaded = ChannelState(ChannelSettings(user_cooldown_seconds=90), save_path=path)
    s = reloaded.settings("chan")
    assert s.cooldown_seconds == 30
    assert s.user_cooldown_seconds == 90


def test_reset_goes_back_to_defaults_and_saves(tmp_path):
    path = tmp_path / "channel_settings.json"
    state = ChannelState(save_path=path)
    state.update("chan", {"recap_mode": "off"})
    state.reset("chan")

    assert state.settings("chan").recap_mode == "on"
    assert json.loads(path.read_text()) == {}


def test_unreadable_file_falls_back_to_defaults(tmp_path, capsys):
    path = tmp_path / "channel_settings.json"
    path.write_text("{not json")
    state = ChannelState(save_path=path)

    assert state.settings("chan") == ChannelSettings()
    assert "using the env defaults" in capsys.readouterr().out


def test_bad_entries_are_skipped_and_good_ones_kept(tmp_path, capsys):
    path = tmp_path / "channel_settings.json"
    path.write_text(
        json.dumps(
            {
                "Chan": {"cooldown_seconds": 99999, "images_mode": "mods", "bogus": 1},
                "other": "not an object",
            }
        )
    )
    state = ChannelState(save_path=path)

    s = state.settings("chan")  # channel names are lowercased
    assert s.images_mode == "mods"
    assert s.cooldown_seconds == 10
    assert capsys.readouterr().out.count("[settings]") == 3


async def test_mod_commands_are_saved(tmp_path):
    path = tmp_path / "channel_settings.json"
    state = ChannelState(save_path=path)
    reg = CommandRegistry(prefixes=("$",))
    register_mod_commands(reg, state)
    ctx = CommandContext(
        broadcaster_id="1",
        channel_login="chan",
        user_login="mod",
        badges=frozenset({"moderator"}),
    )

    await reg.dispatch(ctx, "$cooldown user 45")
    await reg.dispatch(ctx, "$bot off")

    assert json.loads(path.read_text()) == {
        "chan": {"enabled": False, "user_cooldown_seconds": 45.0}
    }
