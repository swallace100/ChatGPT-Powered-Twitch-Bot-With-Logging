"""The settings page in a real browser (Chrome, driven by Playwright).

These check the page's JavaScript: that controls save, errors show, and the
"changed since you opened it" notice appears. They use the installed Chrome, so
nothing extra is downloaded. Without Chrome they're skipped, except in CI
(GitHub Actions sets CI=true), where a missing browser is a failure.
"""

import asyncio
import os
import re
import socket
import threading

import pytest

from bot.channel_state import ChannelState
from bot.dashboard import Dashboard

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
ERROR = re.compile(r"\berror\b")

TOKEN = "browser-test-token"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """Runs the dashboard on its own event loop in a background thread."""

    def __init__(self, dashboard: Dashboard) -> None:
        self.dashboard = dashboard
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run() -> None:
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(dashboard.start())
            ready.set()
            self.loop.run_forever()

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        if not ready.wait(10):
            raise RuntimeError("settings page didn't start")

    def call(self, fn, *args):
        """Run `fn(*args)` on the server's thread (so it never races a request)."""

        async def wrapper():
            return fn(*args)

        return asyncio.run_coroutine_threadsafe(wrapper(), self.loop).result(5)

    def stop(self) -> None:
        asyncio.run_coroutine_threadsafe(self.dashboard.stop(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception as e:
            if os.environ.get("CI"):
                raise
            pytest.skip(f"Chrome isn't available: {e}")
        yield b
        b.close()


@pytest.fixture
def site(tmp_path, custom):
    state = ChannelState(save_path=tmp_path / "channel_settings.json")
    dashboard = Dashboard(
        state, lambda: ["chan"], _free_port(), token=TOKEN, customizations=custom
    )
    server = Server(dashboard)
    yield server, state
    server.stop()


@pytest.fixture
def page(browser, site):
    server, _ = site
    context = browser.new_context()
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"http://localhost:{server.dashboard.port}/?token={TOKEN}")
    pg.wait_for_selector(".card[data-channel='chan']")
    pg.wait_for_selector("#customization:not([hidden])")
    yield pg
    context.close()
    assert errors == [], f"JavaScript errors on the page: {errors}"


def save_state(pg, selector: str) -> str:
    return pg.locator(f"{selector} [data-save-state]").inner_text()


def test_channel_switch_saves_right_away(page, site):
    _, state = site
    page.locator(".card[data-channel='chan'] .switch").first.click()
    expect(page.locator(".card[data-channel='chan'] [data-status]")).to_have_text(
        "Paused"
    )
    assert state.settings("chan").enabled is False
    assert (
        "Changed" in page.locator("[data-setting='enabled'] [data-default]").inner_text()
    )


def test_add_a_text_command(page, custom):
    form = page.locator("form[data-kind='commands']")
    form.locator("[data-add]").click()
    row = form.locator(".list-row").last
    row.locator("[name='name']").fill("$Lurk")  # a typed prefix is fine
    row.locator("[name='reply']").fill("{user} is lurking")
    form.locator("[data-save]").click()
    expect(form.locator("[data-save-state]")).to_have_text("Saved")
    assert custom.commands == {"lurk": "{user} is lurking"}
    assert form.locator("[data-save]").is_disabled()  # nothing left to save


def test_built_in_name_shows_the_reason(page, custom):
    form = page.locator("form[data-kind='commands']")
    form.locator("[data-add]").click()
    row = form.locator(".list-row").last
    row.locator("[name='name']").fill("joke")
    row.locator("[name='reply']").fill("mine")
    form.locator("[data-save]").click()
    expect(form.locator("[data-save-state]")).to_have_class(ERROR)
    assert "$joke is already a built-in command" in save_state(
        page, "form[data-kind='commands']"
    )
    assert custom.commands == {}


def test_notice_when_the_file_changes_under_unsaved_edits(page, site, custom):
    server, _ = site
    form = page.locator("form[data-kind='commands']")
    form.locator("[data-add]").click()
    row = form.locator(".list-row").last
    row.locator("[name='name']").fill("mine")
    row.locator("[name='reply']").fill("my unsaved edit")

    # Meanwhile a mod runs $reload, or another tab saves.
    server.call(custom.save_commands, {"theirs": "saved elsewhere"})
    page.evaluate("refreshCustomization()")
    page.wait_for_selector("form[data-kind='commands'] .stale:not([hidden])")
    assert row.locator("[name='reply']").input_value() == "my unsaved edit"

    # Saving anyway is refused instead of overwriting their change.
    form.locator("[data-save]").click()
    expect(form.locator("[data-save-state]")).to_have_class(ERROR)
    assert custom.commands == {"theirs": "saved elsewhere"}

    # Loading the new version shows their change and clears the notice.
    form.locator(".stale .link-button").click()
    page.wait_for_selector("form[data-kind='commands'] .stale", state="hidden")
    assert form.locator("[name='name']").input_value() == "theirs"


def test_unchanged_form_updates_quietly(page, site, custom):
    server, _ = site
    server.call(custom.save_personality, "Updated elsewhere.")
    page.evaluate("refreshCustomization()")
    expect(page.locator("form[data-kind='personality'] textarea")).to_have_value(
        "Updated elsewhere."
    )
    assert page.locator("form[data-kind='personality'] .stale").is_hidden()


class FakeManager:
    def __init__(self, channels):
        self.channels = channels

    async def add_channel(self, login):
        self.channels.append(login.strip().lstrip("#").lower())
        return f"Joined #{login}."

    async def remove_channel(self, login):
        self.channels.remove(login)
        return f"Left #{login}."


def test_add_and_remove_a_channel(browser, tmp_path):
    channels = ["chan", "other"]
    state = ChannelState(save_path=tmp_path / "channel_settings.json")
    dashboard = Dashboard(
        state, lambda: channels, _free_port(), token=TOKEN, manager=FakeManager(channels)
    )
    server = Server(dashboard)
    context = browser.new_context()
    try:
        pg = context.new_page()
        pg.on("dialog", lambda d: d.accept())  # the "leave this channel?" question
        pg.goto(f"http://localhost:{dashboard.port}/?token={TOKEN}")

        form = pg.locator("#add-channel")
        expect(form).to_be_visible()
        form.locator("[name='name']").fill("#NewChan")
        form.locator("button").click()
        expect(pg.locator(".card[data-channel='newchan']")).to_be_visible()
        assert channels == ["chan", "other", "newchan"]

        pg.locator(".card[data-channel='other'] [data-remove-channel]").click()
        expect(pg.locator(".card[data-channel='other']")).to_have_count(0)
        assert channels == ["chan", "newchan"]
    finally:
        context.close()
        server.stop()
