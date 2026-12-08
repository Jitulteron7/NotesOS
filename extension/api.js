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

/** Server health: { state: "ok" | "offline" | "token", message } */
export async function checkServer() {
  try {
    const h = await api("/health");
    if (h.app !== "notesos") return { state: "offline", message: "Something else is running at that address." };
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
