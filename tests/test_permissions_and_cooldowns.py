import pytest

from bot.channel_state import ChannelSettings, ChannelState
from bot.commands import (
    CommandContext,
    CommandRegistry,
    register_builtins,
    register_mod_commands,
)
from bot.handlers import handle_chat_message

MOD = frozenset({"moderator"})
VIP = frozenset({"vip"})


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _ctx(badges=frozenset(), channel="chan", user="viewer"):
    return CommandContext(
        broadcaster_id="1", channel_login=channel, user_login=user, badges=badges
    )


def _setup(fake_ai, **settings):
    state = ChannelState(ChannelSettings(**settings))
    reg = CommandRegistry(prefixes=("$",))
    register_builtins(reg, fake_ai, state)
    register_mod_commands(reg, state)
    return reg, state


# ---- badges ----


def test_context_roles():
    assert _ctx(frozenset({"broadcaster"})).is_mod
    assert _ctx(MOD).is_mod and _ctx(MOD).is_privileged
    assert not _ctx(VIP).is_mod and _ctx(VIP).is_privileged
    assert not _ctx(frozenset({"subscriber"})).is_privileged


# ---- images mode ----


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "badges", "allowed"),
    [
        ("off", MOD, False),
        ("on", frozenset(), True),
        ("mods", frozenset(), False),
        ("mods", VIP, True),
        ("mods", MOD, True),
    ],
)
async def test_images_mode(fake_ai, mode, badges, allowed):
    reg, _ = _setup(fake_ai, images_mode=mode)
    out = await reg.dispatch(_ctx(badges), "$image a cat")
    assert ("http://img" in out) is allowed


# ---- mod commands ----


@pytest.mark.asyncio
async def test_mod_commands_ignore_viewers_and_vips(fake_ai):
    reg, state = _setup(fake_ai)
    assert await reg.dispatch(_ctx(), "$bot off") is None
    assert await reg.dispatch(_ctx(VIP), "$images on") is None
    assert state.settings("chan").enabled is True
    assert state.settings("chan").images_mode == "off"


@pytest.mark.asyncio
async def test_bot_on_off(fake_ai):
    reg, state = _setup(fake_ai)
    assert "paused" in await reg.dispatch(_ctx(MOD), "$bot off")
    assert state.settings("chan").enabled is False
    assert "resumed" in await reg.dispatch(_ctx(MOD), "$bot on")
    assert state.settings("chan").enabled is True


@pytest.mark.asyncio
async def test_cooldown_command(fake_ai):
    reg, state = _setup(fake_ai)
    await reg.dispatch(_ctx(MOD), "$cooldown 45")
    await reg.dispatch(_ctx(MOD), "$cooldown user 90")
    s = state.settings("chan")
    assert (s.cooldown_seconds, s.user_cooldown_seconds) == (45, 90)

    out = await reg.dispatch(_ctx(MOD), "$cooldown 99999")
    assert "0 to" in out and s.cooldown_seconds == 45
    assert "Cooldown 45s" in await reg.dispatch(_ctx(MOD), "$cooldown")


@pytest.mark.asyncio
async def test_images_command(fake_ai):
    reg, state = _setup(fake_ai)
    await reg.dispatch(_ctx(MOD), "$images mods")
    assert state.settings("chan").images_mode == "mods"
    assert "mods" in await reg.dispatch(_ctx(MOD), "$images")


@pytest.mark.asyncio
async def test_settings_are_per_channel(fake_ai):
    reg, state = _setup(fake_ai)
    await reg.dispatch(_ctx(MOD, channel="a"), "$bot off")
    assert state.settings("a").enabled is False
    assert state.settings("b").enabled is True


# ---- cooldowns ----


def test_channel_and_user_cooldowns():
    clock = FakeClock()
    state = ChannelState(
        ChannelSettings(cooldown_seconds=10, user_cooldown_seconds=30), clock=clock
    )
    assert state.is_ready("chan", "alice")
    state.mark_used("chan", "alice")

    clock.now += 5
    assert not state.is_ready("chan", "bob")  # channel cooldown
    assert state.is_ready("other", "bob")  # other channels unaffected

    clock.now += 6  # 11s later
    assert state.is_ready("chan", "bob")
    assert not state.is_ready("chan", "alice")  # still on per-user cooldown

    clock.now += 20  # 31s later
    assert state.is_ready("chan", "alice")


# ---- handler integration ----


async def _send(text, state, badges=(), user="viewer"):
    sent = []

    async def not_live(_):
        return False

    await handle_chat_message(
        broadcaster_id="1",
        channel_login="chan",
        user_login=user,
        text=text,
        api_send=lambda bid, sid, msg: sent.append(msg),
        suppress_when_live=False,
        is_live_fn=not_live,
        badges=badges,
        state=state,
    )
    return sent


@pytest.fixture
def wired(monkeypatch, fake_ai):
    """Point the shared registry at a fresh state with a controllable clock."""
    from bot import handlers

    clock = FakeClock()
    state = ChannelState(
        ChannelSettings(cooldown_seconds=10, user_cooldown_seconds=30), clock=clock
    )
    reg = CommandRegistry(prefixes=("$",))
    register_builtins(reg, fake_ai, state)
    register_mod_commands(reg, state)
    monkeypatch.setattr(handlers, "registry", reg)
    return state, clock


@pytest.mark.asyncio
async def test_handler_applies_cooldown_after_reply(wired):
    state, clock = wired
    assert await _send("$joke", state) == ["ok"]
    assert await _send("$joke", state, user="other") == []  # channel cooldown
    clock.now += 11
    assert await _send("$joke", state, user="other") == ["ok"]
    assert await _send("$joke", state) == []  # alice-style per-user cooldown


@pytest.mark.asyncio
async def test_unknown_commands_do_not_start_cooldown(wired):
    state, _ = wired
    assert await _send("$notacommand", state) == []
    assert await _send("$joke", state) == ["ok"]


@pytest.mark.asyncio
async def test_paused_bot_ignores_viewers_but_mods_can_resume(wired):
    state, _ = wired
    await _send("$bot off", state, badges=MOD)
    assert await _send("$joke", state) == []
    # Mod commands work while paused and don't start a cooldown
    assert await _send("$bot on", state, badges=MOD) == ["✅ Bot resumed."]
    assert await _send("$joke", state) == ["ok"]


@pytest.mark.asyncio
async def test_mod_commands_bypass_cooldown(wired):
    state, _ = wired
    await _send("$joke", state)
    out = await _send("$cooldown 5", state, badges=MOD)
    assert out and "5s" in out[0]
