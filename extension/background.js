// Service worker: takes the screenshots (content scripts can't), crops them to the video,
// and sends everything to `notesos serve`. The content script decides *when*; this does the work.

import { api, ApiError, approve, baseUrl, notesLink, prepare, settings, waitingLessons } from "./api.js";
import { looksLikeChapters, parseCaptions, parseYouTubeJson3 } from "./captions.js";

const MIN_GAP_MS = 600; // Chrome allows ~2 tab screenshots per second
const BLACK_LIMIT = 4; // this many black screenshots in a row = the player blocks capture (DRM)
const MAX_QUEUE = 50; // screenshots kept while the server is unreachable
const OUT_MAX_WIDTH = 1920;

let lastShot = 0;
let shotChain = Promise.resolve();
const blackRuns = new Map(); // jobId -> consecutive black screenshots
const queue = []; // uploads waiting for the server: [{ path, fields, blob }]

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  handle(msg, sender).then(reply, (e) => reply({ error: e.message, kind: e.kind || "error" }));
  return true; // reply asynchronously
});

chrome.tabs.onRemoved.addListener((tabId) => {
  chrome.storage.session.remove([`tab:${tabId}`, `caps:${tabId}`]);
  releaseAudio(tabId);
});

async function handle(msg, sender) {
  const tab = sender.tab;
  switch (msg.type) {
    case "start": {
      const status = await api("/sessions", { method: "POST", json: msg.lesson });
      await chrome.storage.session.set({ [`tab:${tab.id}`]: {
        host: new URL(tab.url).host, capturing: true, jobId: status.job_id, lessonUrl: msg.lesson.url,
      } });
      setBadge(tab.id, "REC");
      flushQueue();
      readCaptionFiles(tab.id); // caption files the player loaded before Start was clicked
      return { status };
    }
    case "stop":
      releaseAudio(tab.id);
      await chrome.storage.session.remove(`tab:${tab.id}`);
      setBadge(tab.id, "");
      return { ok: true };
    case "paused":
      setBadge(tab.id, msg.paused ? "II" : "REC");
      return { ok: true };
    case "continuing": {
      // Did the user start capturing in this tab on this site? Then the next lesson continues by itself.
      const key = `tab:${tab.id}`;
      const st = (await chrome.storage.session.get(key))[key];
      return { continuing: !!st?.capturing && st.host === new URL(tab.url).host };
    }
    case "audioPiece":
      return uploadAudio(msg);
    case "audioStart":
      return audio(tab.id, () => startAudio(tab.id, msg));
    case "audioStop":
      return audio(tab.id, () => recorder({ type: "stop", tabId: tab.id }));
    case "frame":
      return captureFrame(tab, msg);
    case "scenes":
      return api(`/sessions/${msg.jobId}/scenes`, { method: "POST", json: { spans: msg.spans } });
    case "captionUrl":
      await noteCaptionFile(tab.id, msg.url);
      return { ok: true };
    case "captions":
      return api(`/sessions/${msg.jobId}/captions`, { method: "POST", json: { segments: msg.segments } });
    case "finish": {
      setBadge(tab.id, "");
      releaseAudio(tab.id);
      await flushQueue();
      const status = await prepare(msg.jobId);
      watchWaiting(msg.jobId);
      return { status };
    }
    case "approve": {
      const status = await approve(msg.jobId, msg.id);
      waitingLessons().catch(() => {});
      return { status };
    }
    case "decline": {
      const status = await api(`/sessions/${msg.jobId}/decline`, { method: "POST" });
      waitingLessons().catch(() => {});
      return { status };
    }
    case "status": {
      const status = await api(`/sessions/${msg.jobId}`);
      return { status, link: await notesLink(status) };
    }
    case "openNotes": {
      const link = await notesLink((await api(`/sessions/${msg.jobId}`)));
      if (link) await chrome.tabs.create({ url: link, index: tab ? tab.index + 1 : undefined });
      return { ok: !!link };
    }
    default:
      throw new Error(`Unknown message ${msg.type}`);
  }
}

// Once a lesson is ready for its question, count it on the icon: the user may have closed the lesson by then.
async function watchWaiting(jobId) {
  for (let i = 0; i < 300; i++) {
    await new Promise((r) => setTimeout(r, 4000));
    const st = await api(`/sessions/${jobId}`).catch(() => null);
    if (st && st.state !== "preparing") break;
  }
  waitingLessons().catch(() => {});
}

chrome.runtime.onStartup.addListener(() => waitingLessons().catch(() => {}));

function setBadge(tabId, text) {
  chrome.action.setBadgeText({ tabId, text: text || null }).catch(() => {}); // null: back to the waiting count
  if (text) chrome.action.setBadgeBackgroundColor({ tabId, color: text === "REC" ? "#dc2626" : "#6b7280" }).catch(() => {});
}

// ---------- Tab audio (lessons with no captions) ----------
// The recording itself happens in offscreen.html; this gets the tab's stream id and passes messages.
// Calls for one tab run one after another so a stop always lands after its start.

const audioChains = new Map();
function audio(tabId, fn) {
  const run = (audioChains.get(tabId) || Promise.resolve()).then(fn);
  audioChains.set(tabId, run.catch(() => {}));
  return run;
}

// Pieces recorded in the page itself (video.captureStream()): sent here as base64, uploaded like frames.
async function uploadAudio({ jobId, t, rate, data }) {
  const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
  const item = {
    path: `/sessions/${jobId}/audio`, fields: { t: String(t), rate: String(rate) },
    file: "audio", name: "piece.webm", blob: new Blob([bytes], { type: "audio/webm" }),
  };
  try {
    await send(item);
    flushQueue();
    return { ok: true };
  } catch (e) {
    if (e instanceof ApiError && e.kind === "offline") {
      queue.push(item);
      if (queue.length > MAX_QUEUE) queue.shift();
      return { queued: true, error: e.message, kind: e.kind };
    }
    throw e;
  }
}

let creating = null;
async function ensureRecorder() {
  if (await chrome.offscreen.hasDocument()) return;
  creating ||= chrome.offscreen
    .createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA"],
      justification: "Record the lesson tab's sound for a transcript when the lesson has no captions.",
    })
    .finally(() => (creating = null));
  await creating;
}

async function recorder(msg) {
  if (!(await chrome.offscreen.hasDocument())) return { ok: true, empty: true };
  return chrome.runtime.sendMessage({ target: "offscreen", ...msg });
}

async function startAudio(tabId, { jobId, t, rate, sentAt }) {
  await ensureRecorder();
  const { has } = await recorder({ type: "has", tabId });
  const streamId = has ? null : await chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
  const { server, token } = await settings();
  return recorder({ type: "start", tabId, streamId, jobId, t, rate, sentAt, server: baseUrl(server), token });
}

function releaseAudio(tabId) {
  audio(tabId, () => recorder({ type: "release", tabId })).catch(() => {});
}

// ---------- Screenshots ----------

function captureFrame(tab, msg) {
  // One screenshot at a time, spaced out to stay under Chrome's limit.
  const run = shotChain.then(() => shoot(tab, msg));
  shotChain = run.catch(() => {});
  return run;
}

async function shoot(tab, { jobId, t, rect, viewport, image, scene }) {
  if (image) return saveVideoFrame(jobId, t, image, scene);
  if (!tab.active) return { skipped: "hidden" };
  const wait = lastShot + MIN_GAP_MS - Date.now();
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  lastShot = Date.now();

  let dataUrl;
  try {
    dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "jpeg", quality: 92 });
  } catch (e) {
    return { skipped: "capture-failed", detail: e.message };
  }
  const bitmap = await createImageBitmap(await (await fetch(dataUrl)).blob());
  const scale = bitmap.width / viewport.width; // device pixels per CSS pixel (zoom, retina)
  const sx = Math.max(0, Math.round(rect.x * scale));
  const sy = Math.max(0, Math.round(rect.y * scale));
  const sw = Math.min(bitmap.width - sx, Math.round(rect.width * scale));
  const sh = Math.min(bitmap.height - sy, Math.round(rect.height * scale));
  if (sw < 80 || sh < 45) return { skipped: "too-small" };

  const outW = Math.min(sw, OUT_MAX_WIDTH);
  const outH = Math.round((sh * outW) / sw);
  const canvas = new OffscreenCanvas(outW, outH);
  const ctx = canvas.getContext("2d");
  ctx.drawImage(bitmap, sx, sy, sw, sh, 0, 0, outW, outH);
  bitmap.close();

  if (isBlack(canvas)) {
    const run = (blackRuns.get(jobId) || 0) + 1;
    blackRuns.set(jobId, run);
    return { skipped: "black", blocked: run >= BLACK_LIMIT };
  }
  return uploadFrame(jobId, t, await canvas.convertToBlob({ type: "image/jpeg", quality: 0.9 }));
}

async function uploadFrame(jobId, t, blob, scene = false) {
  blackRuns.set(jobId, 0);
  try {
    await send(framePiece(jobId, t, blob, scene));
    flushQueue();
    return { ok: true };
  } catch (e) {
    if (e instanceof ApiError && e.kind === "offline") {
      queue.push(framePiece(jobId, t, blob, scene));
      if (queue.length > MAX_QUEUE) queue.shift();
      return { queued: true, error: e.message, kind: e.kind };
    }
    throw e;
  }
}

// A frame the page read from the <video> itself (already the video's own size, nothing on top).
// `scene`: taken because the picture changed (the server then replaces only screenshots within a second).
async function saveVideoFrame(jobId, t, image, scene) {
  const bitmap = await createImageBitmap(await (await fetch(image)).blob());
  const outW = Math.min(bitmap.width, OUT_MAX_WIDTH);
  const outH = Math.round((bitmap.height * outW) / bitmap.width);
  const canvas = new OffscreenCanvas(outW, outH);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, outW, outH);
  bitmap.close();
  if (isBlack(canvas)) return { fallback: true }; // DRM players give black pixels: let the tab screenshot decide
  return uploadFrame(jobId, t, await canvas.convertToBlob({ type: "image/jpeg", quality: 0.9 }), scene);
}

function isBlack(canvas) {
  const small = new OffscreenCanvas(32, 18);
  const ctx = small.getContext("2d");
  ctx.drawImage(canvas, 0, 0, 32, 18);
  const px = ctx.getImageData(0, 0, 32, 18).data;
  let sum = 0;
  for (let i = 0; i < px.length; i += 4) sum += px[i] + px[i + 1] + px[i + 2];
  return sum / (px.length / 4) / 3 < 6;
}

function framePiece(jobId, t, blob, scene = false) {
  const fields = scene ? { t: String(t), scene: "true" } : { t: String(t) };
  return { path: `/sessions/${jobId}/frames`, fields, file: "image", name: "frame.jpg", blob };
}

function send(item) {
  const form = new FormData();
  for (const [k, v] of Object.entries(item.fields)) form.append(k, v);
  form.append(item.file, item.blob, item.name);
  return api(item.path, { method: "POST", form });
}

let flushing = false;
async function flushQueue() {
  if (flushing) return;
  flushing = true;
  try {
    while (queue.length) {
      await send(queue[0]);
      queue.shift();
    }
  } catch {
    // still offline; try again after the next successful call
  } finally {
    flushing = false;
  }
}

// ---------- Caption files the player loads ----------
// Many players (Udemy, Coursera, DeepLearning.AI's) fetch a WebVTT/SRT file to show subtitles.
// We note those requests per tab, and while that tab is capturing, read the same file and send
// its lines to the server: the whole lesson's timed transcript, even for players that draw
// subtitles themselves instead of using <track>.

const CAPTION_URL = /\.(vtt|srt|webvtt)(\?|#|$)|[?&](fileExtension|format|fmt)=(vtt|srt|webvtt)\b/i;
// YouTube draws captions itself from /api/timedtext, fetched only once CC is switched on (content.js does that).
const YOUTUBE_CAPTIONS = /^https:\/\/(www\.|m\.)?youtube\.com\/api\/timedtext\?/;
const CAPTION_TYPE = /^(text\/vtt|application\/x-subrip|text\/srt)/i;
const MAX_SEEN = 30;

chrome.webRequest.onCompleted.addListener(
  (d) => {
    if (d.tabId < 0 || d.statusCode >= 400) return;
    const type = d.responseHeaders?.find((h) => h.name.toLowerCase() === "content-type")?.value || "";
    if (!CAPTION_URL.test(d.url) && !CAPTION_TYPE.test(type) && !YOUTUBE_CAPTIONS.test(d.url)) return;
    noteCaptionFile(d.tabId, d.url);
  },
  { urls: ["http://*/*", "https://*/*"] },
  ["responseHeaders"],
);

// Same rule as content.js: drop the hash and position/tracking parameters (?start=30).
const NOISE = /^(start|t|time|autoplay|utm_.*|fbclid|gclid)$/i;
function lessonUrl(href) {
  const u = new URL(href);
  u.hash = "";
  for (const k of [...u.searchParams.keys()]) if (NOISE.test(k)) u.searchParams.delete(k);
  return u.href;
}

async function noteCaptionFile(tabId, url) {
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (!tab?.url) return;
  const key = `caps:${tabId}`;
  const seen = (await chrome.storage.session.get(key))[key] || [];
  if (seen.some((c) => c.url === url)) return;
  // Remember which lesson page asked for it: course sites change lessons without reloading.
  seen.push({ url, pageUrl: lessonUrl(tab.url) });
  await chrome.storage.session.set({ [key]: seen.slice(-MAX_SEEN) });
  readCaptionFiles(tabId);
}

const reading = new Set();

async function readCaptionFiles(tabId) {
  if (reading.has(tabId)) return;
  reading.add(tabId);
  try {
    const st = (await chrome.storage.session.get(`tab:${tabId}`))[`tab:${tabId}`];
    if (!st?.capturing || !st.jobId) return;
    const doneKey = `capsdone:${st.jobId}`;
    const done = new Set((await chrome.storage.session.get(doneKey))[doneKey] || []);
    const seen = (await chrome.storage.session.get(`caps:${tabId}`))[`caps:${tabId}`] || [];
    for (const { url, pageUrl } of seen) {
      if (pageUrl !== lessonUrl(st.lessonUrl) || done.has(url)) continue;
      done.add(url);
      if (YOUTUBE_CAPTIONS.test(url) ? !youtubeEnglish(url) : otherLanguage(url)) continue; // another language
      if (YOUTUBE_CAPTIONS.test(url) && !sameYouTubeVideo(url, st.lessonUrl)) continue; // an ad's captions
      if (/chapter|storyboard|thumb/i.test(url.replace(/[?#].*/, ""))) continue;
      const segments = await readCaptionUrl(tabId, url);
      if (!segments.length) continue; // not captions (e.g. a thumbnails track) or unreadable
      if (looksLikeChapters(segments)) continue; // section titles, not what's said
      await api(`/sessions/${st.jobId}/captions`, { method: "POST", json: { segments } }).catch(() => done.delete(url));
      chrome.tabs.sendMessage(tabId, { type: "captionsFound", jobId: st.jobId }).catch(() => {});
    }
    await chrome.storage.session.set({ [doneKey]: [...done] });
  } finally {
    reading.delete(tabId);
  }
}

// A subtitle URL naming a language other than English (".../subtitle/spa/...", "lang=ja").
// URLs that name no language are kept.
const EN_TOKEN = /(^|[/_.\-=])(en|eng|english)([/_.\-&?]|$)/i;
const OTHER_TOKEN =
  /(^|[/_.\-=])(es|spa|fr|fra|fre|de|deu|ger|ja|jp|jpn|ko|kr|kor|zh|chi|zho|cn|pt|por|ru|rus|ar|ara|hi|hin|tr|tur|vi|vie|pl|pol|nl|nld|th|tha)([/_.\-&?]|$)/i;
function otherLanguage(url) {
  const u = url.replace(/^https?:\/\/[^/]+/, "");
  return OTHER_TOKEN.test(u) && !EN_TOKEN.test(u);
}

// YouTube names the language in lang= (tlang= when translated); its other parameters are random-looking.
function youtubeEnglish(url) {
  const q = new URL(url).searchParams;
  return /^en\b/i.test(q.get("tlang") || q.get("lang") || "");
}

// Ads play in the same player and have captions of their own (with their own v=).
function sameYouTubeVideo(captionUrl, pageUrl) {
  const id = new URL(captionUrl).searchParams.get("v");
  return !!id && id === new URL(pageUrl).searchParams.get("v");
}

async function readCaptionUrl(tabId, url) {
  if (YOUTUBE_CAPTIONS.test(url)) {
    const u = new URL(url);
    u.searchParams.set("fmt", "json3"); // the player's own request is usually json3 already
    return parseYouTubeJson3((await fetchText(tabId, u.href)) || "");
  }
  const text = await fetchText(tabId, url);
  if (!text) return [];
  if (!text.trimStart().startsWith("#EXTM3U")) return parseCaptions(text);
  // HLS subtitle playlist: read every WebVTT piece it lists.
  const parts = text.split(/\r?\n/).filter((l) => l.trim() && !l.startsWith("#")).slice(0, 2000);
  const out = [];
  for (const p of parts) {
    const t = await fetchText(tabId, new URL(p.trim(), url).href);
    if (t) out.push(...parseCaptions(t));
  }
  return out;
}

async function fetchText(tabId, url) {
  // First as the page (same cookies/origin as the player), then from here.
  const r = await chrome.tabs.sendMessage(tabId, { type: "fetchText", url }).catch(() => null);
  if (r?.text) return r.text;
  try {
    const res = await fetch(url, { credentials: "include" });
    return res.ok ? (await res.text()).slice(0, 3_000_000) : null;
  } catch {
    return null;
  }
}
