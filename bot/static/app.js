// Settings page: shows each channel's settings and saves changes as you make them.
"use strict";

const LABELS = {
  access: { off: "Off", on: "Everyone", mods: "Mods & VIPs" },
  moderation: { off: "Off", flag: "Flag only", on: "On" },
};
const MODERATION_HINTS = {
  off: "Rule-breaking messages are left alone.",
  flag: "Rule-breaking messages are logged to logs/<channel>/moderation.txt. Nothing is removed.",
  on: "Rule-breaking messages are deleted or the user is timed out. The bot must be a mod in this channel.",
};
const REFRESH_MS = 10000;

let options = null;
let defaults = null;
const cards = new Map(); // channel -> card element

const $channels = document.getElementById("channels");
const $banner = document.getElementById("banner");
const template = document.getElementById("channel-template");

function showBanner(text) {
  $banner.textContent = text;
  $banner.hidden = !text;
}

async function api(method, path, body) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    showBanner("Can't reach the bot. Is it still running?");
    throw new Error("offline");
  }
  if (res.status === 401) {
    showBanner(
      "This page's link has expired, usually because the bot restarted. " +
        "Open the new link the bot printed in its console."
    );
    throw new Error("signed out");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  showBanner("");
  return data;
}

function describe(name, value) {
  if (name === "enabled") return value ? "on" : "paused";
  if (name.endsWith("_seconds")) return `${value} sec`;
  const group = name === "moderation_mode" ? "moderation" : "access";
  return LABELS[group][value] || value;
}

// ---- building a channel card ----

function buildCard(channel) {
  const card = template.content.firstElementChild.cloneNode(true);
  card.dataset.channel = channel;
  card.querySelector("[data-name]").textContent = channel;

  for (const group of card.querySelectorAll("[data-choices]")) {
    const kind = group.dataset.choices;
    const values = kind === "moderation" ? options.moderation_modes : options.access_modes;
    const radioName = `${channel}-${group.closest("[data-setting]").dataset.setting}`;
    for (const value of values) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = radioName;
      input.value = value;
      const span = document.createElement("span");
      span.textContent = LABELS[kind][value] || value;
      label.append(input, span);
      group.append(label);
    }
  }

  for (const input of card.querySelectorAll('input[type="number"]')) {
    input.max = options.max_cooldown;
  }

  for (const row of card.querySelectorAll("[data-setting]")) {
    const name = row.dataset.setting;
    row.addEventListener("change", (event) => onChange(card, name, event.target));
  }

  card.querySelector("[data-reset]").addEventListener("click", () => onReset(card));
  return card;
}

function fillCard(card, data) {
  const s = data.settings;
  const changed = new Set(data.changed);

  const status = card.querySelector("[data-status]");
  status.textContent = s.enabled ? "Answering commands" : "Paused";
  status.classList.toggle("paused", !s.enabled);
  card.querySelector("[data-reset]").disabled = changed.size === 0;
  card.querySelector("[data-moderation-hint]").textContent =
    MODERATION_HINTS[s.moderation_mode] || "";

  for (const row of card.querySelectorAll("[data-setting]")) {
    const name = row.dataset.setting;
    const value = s[name];
    const isChanged = changed.has(name);
    row.classList.toggle("changed", isChanged);
    row.querySelector("[data-default]").textContent = isChanged
      ? `Changed · default is ${describe(name, defaults[name])}`
      : "Default";

    // Don't overwrite a field the person is typing in.
    if (row.contains(document.activeElement) && document.activeElement.type === "number") {
      continue;
    }
    if (name === "enabled") {
      row.querySelector("[data-input]").checked = value;
    } else if (name.endsWith("_seconds")) {
      const input = row.querySelector("[data-input]");
      input.value = value;
      input.parentElement.classList.remove("invalid");
    } else {
      for (const radio of row.querySelectorAll('input[type="radio"]')) {
        radio.checked = radio.value === value;
      }
    }
  }
}

// ---- saving ----

function setSaveState(card, text, isError = false) {
  const el = card.querySelector("[data-save-state]");
  el.textContent = text;
  el.classList.toggle("error", isError);
  clearTimeout(el._timer);
  if (text && !isError) el._timer = setTimeout(() => (el.textContent = ""), 2500);
}

async function onChange(card, name, input) {
  let value;
  if (name === "enabled") {
    value = input.checked;
  } else if (name.endsWith("_seconds")) {
    value = Number(input.value);
    const ok = input.value.trim() !== "" && value >= 0 && value <= options.max_cooldown;
    input.parentElement.classList.toggle("invalid", !ok);
    if (!ok) {
      setSaveState(card, `Use a number from 0 to ${options.max_cooldown}.`, true);
      return;
    }
  } else {
    value = input.value;
  }

  setSaveState(card, "Saving…");
  try {
    const data = await api("PATCH", `/api/channels/${encodeURIComponent(card.dataset.channel)}`, {
      [name]: value,
    });
    fillCard(card, data);
    setSaveState(card, "Saved");
  } catch (err) {
    setSaveState(card, err.message, true);
    refresh(); // put the controls back to what the bot has
  }
}

async function onReset(card) {
  const channel = card.dataset.channel;
  if (!confirm(`Put #${channel} back on the defaults from the env file?`)) return;
  setSaveState(card, "Saving…");
  try {
    fillCard(card, await api("POST", `/api/channels/${encodeURIComponent(channel)}/reset`, {}));
    setSaveState(card, "Reset");
  } catch (err) {
    setSaveState(card, err.message, true);
  }
}

// ---- loading ----

async function refresh() {
  let data;
  try {
    data = await api("GET", "/api/settings");
  } catch {
    return; // the banner explains what went wrong
  }
  options = data.options;
  defaults = data.defaults;

  if (data.channels.length === 0) {
    $channels.replaceChildren();
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "The bot isn't in any channels. Add them to INITIAL_CHANNELS in appSettings.env.";
    $channels.append(p);
    cards.clear();
    return;
  }

  const names = data.channels.map((c) => c.name);
  if (names.join() !== [...cards.keys()].join()) {
    cards.clear();
    $channels.replaceChildren();
    for (const name of names) {
      const card = buildCard(name);
      cards.set(name, card);
      $channels.append(card);
    }
  }
  for (const channel of data.channels) fillCard(cards.get(channel.name), channel);
}

refresh();
// Pick up changes mods make from chat.
setInterval(() => {
  if (document.visibilityState === "visible") refresh();
}, REFRESH_MS);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
});
