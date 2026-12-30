// Talking to `notesos serve`. Shared by the service worker, popup and options page.

export const DEFAULTS = { server: "http://127.0.0.1:8765", token: "" };

export async function settings() {
  return { ...DEFAULTS, ...(await chrome.storage.sync.get(["server", "token"])) };
}

export class ApiError extends Error {
  constructor(kind, message) {
    super(message);
    this.kind = kind; // offline | token | http
  }
}

export async function api(path, { method = "GET", json, form } = {}) {
  const { server, token } = await settings();
  const headers = { "X-Notesos-Token": token };
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form) {
    body = form;
  }
  let res;
  try {
    res = await fetch(baseUrl(server) + path, { method, headers, body });
  } catch {
    throw new ApiError("offline", "The Notes OS server isn't running. Start it with: notesos serve");
  }
  if (res.status === 401) {
    throw new ApiError("token", "Wrong or missing token. Paste it in the extension's options.");
  }
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw new ApiError("http", typeof detail === "string" ? detail : `Server error ${res.status}`);
  }
  return res.json();
}

export function baseUrl(server) {
  return (server || DEFAULTS.server).replace(/\/+$/, "");
}

const OLD_SERVER = "This Notes OS is too old for the extension: it would make notes without asking. Run: notesos update";

/** Ask the server to get a lesson ready and work out its cost (free). Notes are made after approve(). */
export async function prepare(jobId, redo = false) {
  const h = await api("/health");
  if (!h.asks_first) throw new ApiError("old", OLD_SERVER);
  return api(`/sessions/${jobId}/finish${redo ? "?redo=true" : ""}`, { method: "POST" });
}

/** The user's yes to the estimate they were shown. */
export function approve(jobId, id) {
  return api(`/sessions/${jobId}/approve`, { method: "POST", json: { id } });
}

/** Lessons waiting for a yes, and the number of them on the toolbar icon. */
export async function waitingLessons() {
  const list = (await api("/sessions")).filter((s) => s.state === "waiting" && s.estimate);
  await chrome.action.setBadgeText({ text: list.length ? String(list.length) : "" });
  await chrome.action.setBadgeBackgroundColor({ color: "#2563eb" });
  return list;
}

/** Server health: { state: "ok" | "offline" | "token" | "old", message } */
export async function checkServer() {
  try {
    const h = await api("/health");
    if (h.app !== "notesos") return { state: "offline", message: "Something else is running at that address." };
    if (h.authorized && !h.asks_first) return { state: "old", message: OLD_SERVER };
    return h.authorized
      ? { state: "ok", message: "Connected to Notes OS" }
      : { state: "token", message: "Connected, but the token is wrong or missing." };
  } catch (e) {
    return { state: e.kind || "offline", message: e.message };
  }
}

/** The note defaults saved on the server: { summary, settings: [...] }. */
export function getSettings() {
  return api("/settings");
}

/** Save note defaults. A value equal to the server's config.yaml is dropped, not stored. */
export function saveSettings(settings) {
  return api("/settings", { method: "PUT", json: settings });
}

export async function notesLink(status) {
  if (!status?.notes_url) return null;
  return baseUrl((await settings()).server) + status.notes_url;
}
