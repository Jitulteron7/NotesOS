import { DEFAULTS, checkServer, settings } from "./api.js";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

async function load() {
  const s = await settings();
  $("server").value = s.server;
  $("token").value = s.token;
  renderSites();
}

$("save").onclick = async () => {
  await chrome.storage.sync.set({
    server: $("server").value.trim() || DEFAULTS.server,
    token: $("token").value.trim(),
  });
  $("result").textContent = "Testing…";
  const r = await checkServer();
  $("result").innerHTML = `<span class="dot ${r.state === "ok" ? "ok" : "bad"}"></span>${esc(r.message)}`;
};

async function renderSites() {
  const { sitePrefs = {} } = await chrome.storage.sync.get("sitePrefs");
  const hosts = Object.keys(sitePrefs).sort();
  $("sites").innerHTML = hosts.length
    ? hosts.map((h) => `<li><span>${esc(h)} · <span class="muted">${sitePrefs[h] === "always" ? "always record" : "never ask"}</span></span>
        <button data-h="${esc(h)}">Remove</button></li>`).join("")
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
