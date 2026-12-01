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

async function api(method, path, body, extraHeaders = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...extraHeaders,
      },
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
  if (!res.ok) {
    const err = new Error(data.error || `Request failed (${res.status}).`);
    err.status = res.status;
    throw err;
  }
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
  card
    .querySelector("[data-remove-channel]")
    .addEventListener("click", () => onRemoveChannel(card));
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
  canManageChannels = data.can_manage_channels;
  $addChannel.hidden = !canManageChannels;

  if (data.channels.length === 0) {
    $channels.replaceChildren();
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "The bot isn't in any channels. Add them to INITIAL_CHANNELS in appSettings.env.";
    $channels.append(p);
    cards.clear();
    return;
  }

  // Add and remove cards without rebuilding the others, so nothing you're
  // typing in is lost when a channel is added or removed.
  const names = data.channels.map((c) => c.name);
  if (names.join() !== [...cards.keys()].join()) {
    for (const [name, card] of [...cards]) {
      if (!names.includes(name)) {
        card.remove();
        cards.delete(name);
      }
    }
    $channels.querySelector(":scope > p")?.remove();
    for (const name of names) {
      const card = cards.get(name) || buildCard(name);
      cards.delete(name);
      cards.set(name, card); // keep the map in the bot's order
      $channels.append(card); // moves an existing card to its place
    }
  }
  for (const channel of data.channels) {
    const card = cards.get(channel.name);
    card.querySelector("[data-remove-channel]").hidden = !canManageChannels || names.length < 2;
    fillCard(card, channel);
  }
}

// ---- joining and leaving channels ----

let canManageChannels = false;
const $addChannel = document.getElementById("add-channel");
const $addChannelState = $addChannel.querySelector("[data-save-state]");

$addChannel.addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $addChannel.elements.name;
  const name = input.value.trim().replace(/^#/, "");
  if (!name) return;
  const button = $addChannel.querySelector("button");
  button.disabled = true;
  setSaveState($addChannel, `Joining #${name}…`);
  try {
    const data = await api("POST", "/api/channels", { name });
    input.value = "";
    setSaveState($addChannel, data.message);
    await refresh();
  } catch (err) {
    setSaveState($addChannel, err.message, true);
  } finally {
    button.disabled = false;
  }
});
$addChannel.addEventListener("input", () => {
  if ($addChannelState.classList.contains("error")) setSaveState($addChannel, "");
});

async function onRemoveChannel(card) {
  const channel = card.dataset.channel;
  const question =
    `Make the bot leave #${channel}? It's also removed from INITIAL_CHANNELS. ` +
    "Its chat logs and saved settings are kept, so adding it again brings them back.";
  if (!confirm(question)) return;
  setSaveState(card, "Leaving…");
  try {
    const data = await api("DELETE", `/api/channels/${encodeURIComponent(channel)}`, {});
    setSaveState($addChannel, data.message);
    await refresh();
  } catch (err) {
    setSaveState(card, err.message, true);
  }
}

refresh();
// Pick up changes mods make from chat, and changes to the customization files.
setInterval(() => {
  if (document.visibilityState !== "visible") return;
  refresh();
  refreshCustomization();
}, REFRESH_MS);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  refresh();
  refreshCustomization();
});

// ======================= customization files =======================
// Each form saves when you press its Save button (it's several fields at once),
// unlike the channel settings above, which save as you change them.

const $customization = document.getElementById("customization");
const $reloadState = document.getElementById("reload-state");
const forms = {};
for (const form of $customization.querySelectorAll("form[data-kind]")) {
  forms[form.dataset.kind] = form;
}
const savedState = {}; // kind -> JSON of what's saved, to tell when a form has changes
const savedVersion = {}; // kind -> the bot's version of what the form was filled with

// A notice in each form for when the bot's copy changes while you have unsaved edits.
for (const form of Object.values(forms)) {
  const notice = document.createElement("div");
  notice.className = "stale";
  notice.hidden = true;
  notice.setAttribute("role", "status");
  const text = document.createElement("span");
  text.textContent =
    "This was changed since you opened it ($reload, another tab, or a hand edit that was reloaded), " +
    "so your edits can't be saved over it. Load the new version, then make your edit again.";
  const load = document.createElement("button");
  load.type = "button";
  load.className = "link-button";
  load.textContent = "Load the new version";
  load.addEventListener("click", () => loadLatest(form.dataset.kind));
  notice.append(text, load);
  form.querySelector(".card-head").after(notice);
}
let maxPersonality = 2000;
let currentPrefix = "$";

const lines = (text) =>
  text
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);

function numberOrText(input) {
  // Send a number when there is one; otherwise the text, so the bot says what's wrong.
  const v = input.value.trim();
  return v !== "" && Number.isFinite(Number(v)) ? Number(v) : v;
}

// ---- lists of rows (text commands, timed messages) ----

function addRow(form, values = {}) {
  const templateId = form.dataset.kind === "commands" ? "command-row" : "message-row";
  const row = document.getElementById(templateId).content.firstElementChild.cloneNode(true);
  for (const [name, value] of Object.entries(values)) {
    row.querySelector(`[name="${name}"]`).value = value;
  }
  for (const p of row.querySelectorAll("[data-prefix]")) p.textContent = currentPrefix;
  row.querySelector("[data-remove]").addEventListener("click", () => {
    row.remove();
    updateDirty(form);
  });
  form.querySelector("[data-list]").append(row);
  return row;
}

// ---- reading and filling each form ----

const readers = {
  personality: (f) => ({ text: f.elements.text.value }),
  commands: (f) => {
    const out = {};
    for (const row of f.querySelectorAll(".list-row")) {
      const name = row.querySelector('[name="name"]').value.trim().replace(/^[$!]/, "").toLowerCase();
      out[name] = row.querySelector('[name="reply"]').value;
    }
    return out;
  },
  timed_messages: (f) => ({
    interval_minutes: numberOrText(f.elements.interval_minutes),
    min_chat_messages: numberOrText(f.elements.min_chat_messages),
    messages: [...f.querySelectorAll('[name="message"]')].map((i) => i.value),
  }),
  moderation: (f) => {
    const el = f.elements;
    return {
      action: el.action.value,
      timeout_seconds: numberOrText(el.timeout_seconds),
      flag_notice: el.flag_notice.checked,
      links: { enabled: el["links.enabled"].checked, allow: lines(el["links.allow"].value) },
      caps: {
        enabled: el["caps.enabled"].checked,
        min_length: numberOrText(el["caps.min_length"]),
        max_percent: numberOrText(el["caps.max_percent"]),
      },
      repeats: {
        enabled: el["repeats.enabled"].checked,
        max_repeats: numberOrText(el["repeats.max_repeats"]),
        window_seconds: numberOrText(el["repeats.window_seconds"]),
      },
      blocked_words: lines(el.blocked_words.value),
    };
  },
};

const PERSONALITY_SOURCES = {
  file: "Saved in resources/personality.txt. Clear it and save to use BOT_PERSONALITY from appSettings.env instead.",
  env: "From BOT_PERSONALITY in appSettings.env. Saving here creates resources/personality.txt, which is used instead.",
  none: "No personality set. Saving here creates resources/personality.txt.",
};

const fillers = {
  personality: (f, p) => {
    f.elements.text.value = p.text;
    maxPersonality = p.max_chars;
    f.querySelector("[data-personality-source]").textContent = PERSONALITY_SOURCES[p.source];
  },
  commands: (f, commands) => {
    f.querySelector("[data-list]").replaceChildren();
    for (const [name, reply] of Object.entries(commands)) addRow(f, { name, reply });
  },
  timed_messages: (f, t) => {
    f.elements.interval_minutes.value = t.interval_minutes;
    f.elements.min_chat_messages.value = t.min_chat_messages;
    f.querySelector("[data-list]").replaceChildren();
    for (const message of t.messages) addRow(f, { message });
  },
  moderation: (f, r) => {
    const el = f.elements;
    el.action.value = r.action;
    el.timeout_seconds.value = r.timeout_seconds;
    el.flag_notice.checked = r.flag_notice;
    el["links.enabled"].checked = r.links.enabled;
    el["links.allow"].value = r.links.allow.join("\n");
    el["caps.enabled"].checked = r.caps.enabled;
    el["caps.min_length"].value = r.caps.min_length;
    el["caps.max_percent"].value = r.caps.max_percent;
    el["repeats.enabled"].checked = r.repeats.enabled;
    el["repeats.max_repeats"].value = r.repeats.max_repeats;
    el["repeats.window_seconds"].value = r.repeats.window_seconds;
    el.blocked_words.value = r.blocked_words.join("\n");
  },
};

function fillForm(kind, value, version) {
  fillers[kind](forms[kind], value);
  savedState[kind] = JSON.stringify(readers[kind](forms[kind]));
  savedVersion[kind] = version;
  forms[kind].querySelector(".stale").hidden = true;
  updateDirty(forms[kind]);
}

function fillAll(data) {
  currentPrefix = data.prefix || "$";
  for (const el of document.querySelectorAll("[data-prefix]")) el.textContent = currentPrefix;
  for (const kind of Object.keys(forms)) fillForm(kind, data[kind], data.versions[kind]);
}

// Check whether the bot's copy changed since each form was filled. A form with
// no unsaved edits just updates; one with edits shows the notice instead.
async function refreshCustomization() {
  if ($customization.hidden) return;
  let data;
  try {
    data = await api("GET", "/api/customization");
  } catch {
    return;
  }
  if (!data.available) return;
  for (const kind of Object.keys(forms)) {
    if (data.versions[kind] === savedVersion[kind]) continue;
    if (isDirty(kind)) forms[kind].querySelector(".stale").hidden = false;
    else fillForm(kind, data[kind], data.versions[kind]);
  }
}

async function loadLatest(kind) {
  try {
    const data = await api("GET", "/api/customization");
    fillForm(kind, data[kind], data.versions[kind]);
    setSaveState(forms[kind], "Loaded the new version");
  } catch (err) {
    setSaveState(forms[kind], err.message, true);
  }
}

function isDirty(kind) {
  return savedState[kind] !== undefined && JSON.stringify(readers[kind](forms[kind])) !== savedState[kind];
}

function updateDirty(form) {
  const kind = form.dataset.kind;
  form.querySelector("[data-save]").disabled = !isDirty(kind);
  if (kind === "personality") {
    const n = form.elements.text.value.trim().length;
    const counter = form.querySelector("[data-counter]");
    counter.textContent = `${n} / ${maxPersonality}`;
    counter.classList.toggle("over", n > maxPersonality);
  }
}

// ---- saving ----

async function saveForm(form) {
  const kind = form.dataset.kind;
  if (!form.reportValidity()) return; // the browser points at the field to fix
  const body = readers[kind](form);
  if (kind === "commands") {
    const names = Object.keys(body);
    const rows = form.querySelectorAll(".list-row").length;
    if (names.length !== rows) {
      setSaveState(form, "Two commands have the same name.", true);
      return;
    }
  }
  setSaveState(form, "Saving…");
  try {
    // If-Match: the bot refuses the save if its copy changed since we loaded it.
    const data = await api("PUT", `/api/customization/${kind}`, body, {
      "If-Match": savedVersion[kind],
    });
    // Refill only this form, so unsaved changes in the others are kept.
    fillForm(kind, data[kind], data.versions[kind]);
    setSaveState(form, "Saved");
  } catch (err) {
    if (err.status === 409) form.querySelector(".stale").hidden = false;
    setSaveState(form, err.message, true);
  }
}

for (const form of Object.values(forms)) {
  form.addEventListener("input", () => {
    updateDirty(form);
    // An error from the last save no longer applies once something changes.
    const state = form.querySelector("[data-save-state]");
    if (state.classList.contains("error")) setSaveState(form, "");
  });
  form.addEventListener("change", () => updateDirty(form));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    saveForm(form);
  });
  const add = form.querySelector("[data-add]");
  if (add) {
    add.addEventListener("click", () => {
      addRow(form).querySelector("input").focus();
      updateDirty(form);
    });
  }
}

// ---- reloading the files ----

document.getElementById("reload-files").addEventListener("click", async () => {
  const unsaved = Object.keys(forms).some(isDirty);
  if (unsaved && !confirm("Reloading replaces the changes you haven't saved. Reload anyway?")) {
    return;
  }
  $reloadState.textContent = "Reloading…";
  $reloadState.classList.remove("error");
  try {
    const data = await api("POST", "/api/customization/reload", {});
    fillAll(data.customization);
    $reloadState.textContent = data.message;
    $reloadState.classList.toggle("error", Object.keys(data.errors).length > 0);
  } catch (err) {
    $reloadState.textContent = err.message;
    $reloadState.classList.add("error");
  }
});

window.addEventListener("beforeunload", (event) => {
  if (Object.keys(forms).some(isDirty)) event.preventDefault();
});

async function loadCustomization() {
  let data;
  try {
    data = await api("GET", "/api/customization");
  } catch {
    return; // the banner explains what went wrong
  }
  if (!data.available) return;
  $customization.hidden = false;
  document.getElementById("customization-link").hidden = false;
  fillAll(data);
}

loadCustomization();
