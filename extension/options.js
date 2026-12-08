import { DEFAULTS, checkServer, getSettings, saveSettings, settings } from "./api.js";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

let spec = null; // last GET /settings body

async function load() {
  const s = await settings();
  $("server").value = s.server;
  $("token").value = s.token;
  renderSites();
  loadNotes();
}

$("save").onclick = async () => {
  await chrome.storage.sync.set({
    server: $("server").value.trim() || DEFAULTS.server,
    token: $("token").value.trim(),
  });
  $("result").textContent = "Testing…";
  const r = await checkServer();
  $("result").innerHTML = `<span class="dot ${r.state === "ok" ? "ok" : "bad"}"></span>${esc(r.message)}`;
  if (r.state === "ok") loadNotes();
  else showNotesError(r.message);
};

async function loadNotes() {
  try {
    spec = await getSettings();
    $("notes-error").hidden = true;
    renderForm();
  } catch (e) {
    showNotesError(e.message);
  }
}

function showNotesError(message) {
  spec = null;
  $("notes-form").innerHTML = "";
  $("notes-error").hidden = false;
  $("notes-error").innerHTML = `<span class="dot bad"></span>${esc(message)}`;
}

function shown(s, value) {
  if (value == null || value === "") return s.empty || "none";
  if (typeof value === "boolean") return value ? "on" : "off";
  if (Array.isArray(value)) return value.join(", ") || "none";
  return String(value);
}

function control(s) {
  if (s.control === "select") {
    const opts = s.choices.map((c) => `<option value="${esc(c)}"${c === s.value ? " selected" : ""}>${esc(c)}</option>`).join("");
    return `<select data-k="${s.key}">${opts}</select>`;
  }
  if (s.control === "checks") {
    const boxes = s.choices.map((c) => `<label><input type="checkbox" data-k="${s.key}" value="${esc(c)}"${
      (s.value || []).includes(c) ? " checked" : ""}> ${esc(c)}</label>`).join("");
    return `<div class="checks">${boxes}</div>`;
  }
  if (s.control === "checkbox") {
    return `<label class="toggle"><input type="checkbox" class="switch" data-k="${s.key}"${s.value ? " checked" : ""}>${esc(s.label)}</label>`;
  }
  if (s.control === "number") {
    const step = s.step == null ? "any" : s.step;
    return `<input type="number" data-k="${s.key}" step="${step}" value="${s.value == null ? "" : esc(s.value)}" placeholder="${esc(s.empty)}">`;
  }
  const list = s.suggestions
    ? `<datalist id="dl-${s.key}">${s.suggestions.map((m) => `<option value="${esc(m)}">`).join("")}</datalist>` : "";
  return `<input type="text" data-k="${s.key}" value="${s.value == null ? "" : esc(s.value)}" placeholder="${esc(s.empty)}"${
    s.suggestions ? ` list="dl-${s.key}"` : ""}>${list}`;
}

function field(s) {
  const tag = s.overridden ? `<span class="tag">changed</span>` : "";
  const hints = `<div class="hint">Server default: ${esc(shown(s, s.default))}</div>${
    s.hint ? `<div class="hint">${esc(s.hint)}</div>` : ""}`;
  const extra = s.key === "format" ? `<div class="warn" id="format-warn" hidden></div>`
    : s.key === "model" ? `<div class="hint" id="model-warn" hidden></div>` : "";
  if (s.control === "checkbox") {
    return `<div class="field${s.overridden ? " changed" : ""}"><div class="row">${control(s)}${tag}</div>${hints}</div>`;
  }
  return `<div class="field${s.overridden ? " changed" : ""}${s.key === "format" ? " full" : ""}">
    <label class="f">${esc(s.label)}${tag}</label>${control(s)}${hints}${extra}</div>`;
}

function renderForm() {
  const main = spec.settings.filter((s) => s.group === "main");
  const advanced = spec.settings.filter((s) => s.group === "advanced");
  $("notes-form").innerHTML = `<div class="fields">${main.map(field).join("")}</div>
    <details><summary>Advanced <span class="muted">· screenshots and cropping</span></summary>
      <div class="fields">${advanced.map(field).join("")}</div></details>
    <div class="savebar">
      <button class="primary" id="save-notes" type="button">Save</button>
      <button id="reset-notes" type="button">Reset to server defaults</button>
      <span class="muted" id="notes-result"></span>
    </div>`;
  $("save-notes").onclick = () => saveNotes(false);
  $("reset-notes").onclick = () => saveNotes(true);
  $("notes-form").oninput = refreshWarnings;
  refreshWarnings();
}

function currentValues() {
  const form = $("notes-form");
  const out = {};
  for (const s of spec.settings) {
    if (s.control === "checks") {
      out[s.key] = [...form.querySelectorAll(`input[data-k="${s.key}"]:checked`)].map((i) => i.value);
    } else if (s.control === "checkbox") {
      out[s.key] = form.querySelector(`[data-k="${s.key}"]`).checked;
    } else if (s.control === "number") {
      const raw = form.querySelector(`[data-k="${s.key}"]`).value.trim();
      out[s.key] = raw === "" ? null : Number(raw);
    } else if (s.control === "text") {
      const raw = form.querySelector(`[data-k="${s.key}"]`).value.trim();
      out[s.key] = raw === "" ? null : raw;
    } else {
      out[s.key] = form.querySelector(`[data-k="${s.key}"]`).value;
    }
  }
  return out;
}

function refreshWarnings() {
  if (!spec) return;
  const values = currentValues();
  const warn = $("format-warn");
  if (warn) {
    const html = (values.format || []).some((f) => f === "book" || f === "page");
    warn.hidden = html;
    warn.textContent = html ? "" : "No HTML book is selected, so Open notes shows the raw notes.md.";
  }
  const model = $("model-warn");
  const known = spec.settings.find((s) => s.key === "model")?.suggestions || [];
  if (model) {
    const unknown = values.model && !known.includes(values.model);
    model.hidden = !unknown;
    model.textContent = unknown ? "This model isn't in the price list, so cost estimates use Opus prices." : "";
  }
}

async function saveNotes(reset) {
  const values = reset ? null : currentValues();
  const body = {};
  for (const s of spec.settings) body[s.key] = reset ? s.default : values[s.key];
  $("notes-result").textContent = "Saving…";
  try {
    spec = await saveSettings(body);
    renderForm();
    $("notes-result").innerHTML = `<span class="dot ok"></span>${reset ? "Reset to server defaults" : "Saved · applies to the next lesson you finish"}`;
  } catch (e) {
    $("notes-result").textContent = e.message;
  }
}

async function renderSites() {
  const { sitePrefs = {} } = await chrome.storage.sync.get("sitePrefs");
  const hosts = Object.keys(sitePrefs).sort();
  $("sites").innerHTML = hosts.length
    ? hosts.map((h) => `<li><span>${esc(h)} · <span class="muted">${sitePrefs[h] === "always" ? "always record" : "never ask"}</span></span>
        <button class="ghost" data-h="${esc(h)}">Remove</button></li>`).join("")
    : `<li class="muted">None</li>`;
  $("sites").onclick = async (e) => {
    const h = e.target.closest("button")?.dataset.h;
    if (!h) return;
    delete sitePrefs[h];
    await chrome.storage.sync.set({ sitePrefs });
    renderSites();
  };
}

load();
