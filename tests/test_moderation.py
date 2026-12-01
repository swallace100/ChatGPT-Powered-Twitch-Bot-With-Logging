import asyncio
import json
from pathlib import Path

import pytest
import responses

from bot.channel_state import ChannelSettings, ChannelState
from bot.commands import CommandContext, CommandRegistry, register_mod_commands
from bot.customization import CustomizationError
from bot.eventsub_bot import HELIX, EventSubChatBot
from bot.moderation import (
    ModerationRules,
    Moderator,
    badges_from_event,
    load_moderation_rules,
)

RESOURCES = Path(__file__).resolve().parent.parent / "resources"


def _event(text, user="viewer", user_id="7", badges=(), fragments=None, msg_id="m1"):
    message = {"text": text}
    if fragments is not None:
        message["fragments"] = fragments
    return {
        "broadcaster_user_login": "chan",
        "broadcaster_user_id": "1",
        "chatter_user_login": user,
        "chatter_user_id": user_id,
        "message_id": msg_id,
        "message": message,
        "badges": [{"set_id": b, "id": "1", "info": ""} for b in badges],
    }


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _moderator(tmp_path, mode="flag", **rules):
    clock = Clock()
    state = ChannelState(ChannelSettings(moderation_mode=mode))
    m = Moderator(ModerationRules(**rules), state, tmp_path, clock=clock)
    return m, clock, state


def _rule(m, text, **kw):
    v = m.review(_event(text, **kw), bot_user_id="42")
    return v.rule if v else None


# ---------------- rules ----------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("check out https://free-followers.example.com/now", "link"),
        ("go to www.spam.site", "link"),
        ("cheap-viewers.xyz is legit", "link"),
        ("clip: https://clips.twitch.tv/abc", None),  # allowlisted subdomain
        ("youtu.be/dQw4w9WgXcQ", None),
        ("e.g. this is fine lol.jk", None),  # not links
        ("version 1.2.3 is out", None),
    ],
)
def test_links(tmp_path, text, expected):
    m, _, _ = _moderator(tmp_path)
    assert _rule(m, text) == expected


def test_caps_ignores_short_messages_and_emotes(tmp_path):
    m, _, _ = _moderator(tmp_path)
    assert _rule(m, "LOL OK") is None  # too short
    assert _rule(m, "WHY IS EVERYONE YELLING IN HERE") == "caps"
    assert _rule(m, "this is fine but I LOVE IT") is None
    emote_spam = _event(
        "KEKW KEKW KEKW KEKW that was funny",
        fragments=[
            {"type": "emote", "text": "KEKW KEKW KEKW KEKW"},
            {"type": "text", "text": " that was funny"},
        ],
    )
    assert m.review(emote_spam, "42") is None


def test_repeats_within_window(tmp_path):
    m, clock, _ = _moderator(tmp_path, max_repeats=3, repeat_window_seconds=60)
    for _ in range(3):
        assert _rule(m, "first!") is None
    assert _rule(m, "  FIRST! ") == "repeated message"  # 4th, normalized
    assert _rule(m, "first!", user="someone_else", user_id="8") is None
    clock.now += 61
    assert _rule(m, "first!") is None  # window passed


def test_blocked_words_match_whole_words_only(tmp_path):
    m, _, _ = _moderator(tmp_path, blocked_words=["badword", "two words"])
    assert _rule(m, "that's a BadWord!") == "blocked word"
    assert _rule(m, "say two  words") is None  # spacing differs
    assert _rule(m, "say two words now") == "blocked word"
    assert _rule(m, "notabadwordhere") is None


def test_exempt_users_and_off_mode(tmp_path):
    m, _, state = _moderator(tmp_path)
    spam = "BUY FOLLOWERS AT https://spam.example.com NOW"
    assert _rule(m, spam, badges=["moderator"]) is None
    assert _rule(m, spam, badges=["vip"]) is None
    assert _rule(m, spam, user_id="1") is None  # broadcaster
    assert _rule(m, spam, user_id="42") is None  # the bot itself
    assert _rule(m, spam, badges=["subscriber"]) == "link"
    state.settings("chan").moderation_mode = "off"
    assert _rule(m, spam) is None


def test_badges_from_event():
    assert badges_from_event(_event("x", badges=["vip"])) == {"vip"}
    assert "broadcaster" in badges_from_event(_event("x", user_id="1"))


# ---------------- actions ----------------


class FakeActions:
    bot_user_id = "42"

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def delete_message(self, bid, msg_id):
        if self.fail:
            raise self.fail
        self.calls.append(("delete", bid, msg_id))

    def timeout_user(self, bid, uid, seconds, reason):
        self.calls.append(("timeout", bid, uid, seconds, reason))

    def send_message(self, bid, sid, text):
        self.calls.append(("send", bid, text))


async def _handle(m, text, actions):
    ev = _event(text)
    v = m.review(ev, "42")
    await m.handle(ev, v, actions)
    return v


def _modlog(tmp_path):
    return (tmp_path / "chan" / "moderation.txt").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_flag_mode_only_logs(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="flag")
    actions = FakeActions()
    await _handle(m, "visit spam.xyz", actions)
    assert actions.calls == []
    assert "[flagged] viewer - link (spam.xyz): visit spam.xyz" in _modlog(tmp_path)


@pytest.mark.asyncio
async def test_flag_notice_posts_to_chat(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="flag", flag_notice=True)
    actions = FakeActions()
    await _handle(m, "visit spam.xyz", actions)
    assert actions.calls[0][0] == "send"
    assert "viewer" in actions.calls[0][2] and "link" in actions.calls[0][2]


@pytest.mark.asyncio
async def test_on_mode_deletes(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="on")
    actions = FakeActions()
    await _handle(m, "visit spam.xyz", actions)
    assert actions.calls == [("delete", "1", "m1")]
    assert "[deleted]" in _modlog(tmp_path)


@pytest.mark.asyncio
async def test_on_mode_timeout(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="on", action="timeout", timeout_seconds=120)
    actions = FakeActions()
    await _handle(m, "visit spam.xyz", actions)
    kind, bid, uid, secs, reason = actions.calls[0]
    assert (kind, bid, uid, secs) == ("timeout", "1", "7", 120)
    assert "link" in reason
    assert "[timed out 120s]" in _modlog(tmp_path)


@pytest.mark.asyncio
async def test_missing_permission_is_logged_once(tmp_path, capsys):
    m, _, _ = _moderator(tmp_path, mode="on")
    actions = FakeActions(fail=PermissionError("make the bot a moderator"))
    await _handle(m, "visit spam.xyz", actions)
    await _handle(m, "visit other.xyz", actions)
    out = capsys.readouterr().out
    assert out.count("make the bot a moderator") == 1
    assert _modlog(tmp_path).count("no permission") == 2


# ---------------- bot integration ----------------


def _bot(tmp_path, moderator):
    bot = EventSubChatBot("cid", "tok", "42", ["chan"], log_directory=str(tmp_path))
    bot.moderator = moderator
    bot.dispatched = []
    bot.counted = []

    async def bridge(event):
        bot.dispatched.append(event["message"]["text"])

    bot._command_bridge = bridge
    bot.chat_listeners.append(bot.counted.append)
    bot.delete_message = lambda bid, mid: None
    return bot


@pytest.mark.asyncio
async def test_removed_messages_skip_commands_but_are_still_logged(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="on")
    bot = _bot(tmp_path, m)

    await bot._on_chat_message(_event("$joke spam.xyz"))
    await asyncio.gather(*bot._tasks)

    assert bot.dispatched == [] and bot.counted == []
    chat_log = next(tmp_path.glob("chan/*/*.txt")).read_text(encoding="utf-8")
    assert "$joke spam.xyz" in chat_log


@pytest.mark.asyncio
async def test_flagged_messages_still_run_commands(tmp_path):
    m, _, _ = _moderator(tmp_path, mode="flag")
    bot = _bot(tmp_path, m)

    await bot._on_chat_message(_event("$joke spam.xyz"))
    await asyncio.gather(*bot._tasks)

    assert bot.dispatched == ["$joke spam.xyz"]


@responses.activate
def test_delete_message_reports_missing_permission():
    bot = EventSubChatBot("cid", "tok", "42", ["chan"])
    bot.bot_login = "sprocketbot"
    responses.add(responses.DELETE, f"{HELIX}/moderation/chat", status=403)
    with pytest.raises(PermissionError, match="/mod sprocketbot"):
        bot.delete_message("1", "m1")


@responses.activate
def test_timeout_user_sends_duration():
    bot = EventSubChatBot("cid", "tok", "42", ["chan"])
    responses.add(responses.POST, f"{HELIX}/moderation/bans", json={"data": []})
    bot.timeout_user("1", "7", 60, "Auto-moderation: link")
    body = json.loads(responses.calls[0].request.body)
    assert body == {
        "data": {"user_id": "7", "duration": 60, "reason": "Auto-moderation: link"}
    }
    assert "moderator_id=42" in responses.calls[0].request.url


# ---------------- config & mod command ----------------


def test_example_rules_load():
    rules = load_moderation_rules(RESOURCES / "moderation.json_example")
    assert rules.action == "delete" and "twitch.tv" in rules.link_allowlist


def test_missing_rules_file_uses_defaults(tmp_path):
    assert load_moderation_rules(tmp_path / "nope.json") == ModerationRules()


@pytest.mark.parametrize(
    "content",
    [
        {"action": "ban"},
        {"timeout_seconds": 0},
        {"links": {"allow": "twitch.tv"}},
        {"caps": {"max_percent": 150}},
        {"repeats": {"max_repeats": 0}},
        {"blocked_words": "word"},
        {"timeout_seconds": "soon"},
    ],
)
def test_bad_rules_file_stops_with_message(tmp_path, content):
    p = tmp_path / "moderation.json"
    p.write_text(json.dumps(content), encoding="utf-8")
    with pytest.raises(CustomizationError, match="moderation.json"):
        load_moderation_rules(p)


@pytest.mark.asyncio
async def test_modmode_command():
    state = ChannelState()
    reg = CommandRegistry(prefixes=("$",))
    register_mod_commands(reg, state)
    mod = CommandContext("1", "chan", "m", badges=frozenset({"moderator"}))
    viewer = CommandContext("1", "chan", "v")

    assert await reg.dispatch(viewer, "$modmode on") is None
    assert "flagging only" in await reg.dispatch(mod, "$modmode flag")
    assert state.settings("chan").moderation_mode == "flag"
    assert "is flag" in await reg.dispatch(mod, "$modmode")
