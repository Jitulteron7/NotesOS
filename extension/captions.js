// WebVTT / SRT -> [{ start, end, text }] in seconds. Skips non-caption tracks (thumbnail sprites,
// chapters with image links) and VTT styling tags.

const TIME = /(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})/;
const CUE_LINE = new RegExp(`(${TIME.source})\\s*-->\\s*(${TIME.source})`);

function seconds(m, i) {
  // groups: h, m, s, ms starting at index i
  const h = Number(m[i] || 0);
  const mi = Number(m[i + 1]);
  const s = Number(m[i + 2]);
  const ms = Number((m[i + 3] || "0").padEnd(3, "0"));
  return h * 3600 + mi * 60 + s + ms / 1000;
}

export function parseCaptions(text, maxCues = 20000) {
  const out = [];
  const blocks = text.replace(/\r\n?/g, "\n").split(/\n{2,}/);
  for (const block of blocks) {
    const lines = block.split("\n");
    const i = lines.findIndex((l) => CUE_LINE.test(l));
    if (i < 0) continue;
    const m = lines[i].match(CUE_LINE);
    const start = seconds(m, 2);
    const end = seconds(m, 7);
    const body = lines.slice(i + 1).join(" ");
    if (/#xywh=|\.(jpe?g|png|webp)(\?|\s|$)/i.test(body)) continue; // thumbnail sprite, not speech
    const clean = body
      .replace(/<[^>]+>/g, "")
      .replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
      .replace(/\s+/g, " ")
      .trim();
    if (!clean || !(end >= start)) continue;
    out.push({ start, end, text: clean });
    if (out.length >= maxCues) break;
  }
  return out;
}

// YouTube's own caption format ("json3", from /api/timedtext): events with start/duration in ms and
// text pieces. Auto-captions send each word once, plus empty "append a line break" events.
export function parseYouTubeJson3(text, maxCues = 20000) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return [];
  }
  const events = (data?.events || []).filter((e) => Array.isArray(e.segs) && Number.isFinite(e.tStartMs));
  const out = [];
  for (let i = 0; i < events.length && out.length < maxCues; i++) {
    const e = events[i];
    const clean = e.segs.map((s) => s.utf8 || "").join("").replace(/\s+/g, " ").trim();
    if (!clean) continue;
    const start = e.tStartMs / 1000;
    let end = (e.tStartMs + (e.dDurationMs || 0)) / 1000;
    const next = events.slice(i + 1).find((n) => n.segs.some((s) => (s.utf8 || "").trim()));
    if (next && next.tStartMs / 1000 > start) end = Math.min(end, next.tStartMs / 1000); // auto-captions overlap
    out.push({ start, end: Math.max(start, end), text: clean });
  }
  return out;
}

// A chapters track (or file) looks like captions but holds section titles: a few words spread
// over tens of seconds. Speech captions carry 2-3 words per second.
export function looksLikeChapters(cues) {
  const seconds = cues.reduce((n, c) => n + Math.max(0, c.end - c.start), 0);
  const words = cues.reduce((n, c) => n + c.text.split(/\s+/).filter(Boolean).length, 0);
  return seconds >= 20 && words / seconds < 0.6;
}
