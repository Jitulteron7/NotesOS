// Records a lesson tab's sound when the lesson has no captions (M5). Service workers can't use
// getUserMedia or MediaRecorder, so this hidden page does it. Only the tab's own audio is recorded,
// never the microphone, and the tab keeps playing its sound to you while it's recorded.
//
// One "piece" per stretch of continuous playing. Each piece is uploaded to `notesos serve` with the
// video time it starts at and the playback speed, so Whisper's times can be put back on the video.

const tabs = new Map(); // tabId -> { stream, ctx, rec, chunks, meta }
const retry = []; // pieces whose upload failed (server not running); sent with the next upload
const MAX_RETRY = 20;

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg?.target !== "offscreen") return;
  handle(msg).then(reply, (e) => reply({ error: e.message || String(e) }));
  return true;
});

async function handle(msg) {
  const e = tabs.get(msg.tabId);
  switch (msg.type) {
    case "has":
      return { has: !!e };
    case "start":
      return start(msg, e);
    case "stop":
      return e?.rec ? stopAndUpload(e) : { ok: true, empty: true };
    case "release":
      if (e) release(msg.tabId, e);
      return { ok: true };
    default:
      throw new Error(`Unknown recorder message ${msg.type}`);
  }
}

async function start({ tabId, streamId, jobId, t, rate, sentAt, server, token }, e) {
  if (!e) {
    if (!streamId) throw new Error("No tab audio stream");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } },
      video: false,
    });
    // Capturing a tab's audio silences it; play it back so you still hear the lesson.
    const ctx = new AudioContext();
    ctx.createMediaStreamSource(stream).connect(ctx.destination);
    e = { stream, ctx, rec: null, chunks: [], meta: null };
    tabs.set(tabId, e);
    stream.getAudioTracks()[0]?.addEventListener("ended", () => release(tabId, e));
  }
  if (e.rec) await stopAndUpload(e);

  const rec = new MediaRecorder(e.stream, { mimeType: "audio/webm;codecs=opus", audioBitsPerSecond: 48000 });
  e.chunks = [];
  e.meta = { jobId, t, rate, server, token };
  rec.ondataavailable = (ev) => ev.data.size && e.chunks.push(ev.data);
  await new Promise((resolve, reject) => {
    rec.onstart = () => {
      // The page asked at `sentAt` with the video at `t`; recording really began a little later.
      e.meta.t = t + (Math.max(0, Date.now() - sentAt) / 1000) * rate;
      resolve();
    };
    rec.onerror = (ev) => reject(ev.error || new Error("Recorder error"));
    rec.start();
  });
  e.rec = rec;
  return { ok: true, t: e.meta.t };
}

async function stopAndUpload(e) {
  const rec = e.rec;
  e.rec = null;
  const blob = await new Promise((resolve) => {
    rec.onstop = () => resolve(new Blob(e.chunks, { type: "audio/webm" }));
    rec.stop();
  });
  const piece = { ...e.meta, blob };
  if (blob.size < 1000) return { ok: true, empty: true };
  // Send anything left over from earlier first, then this piece.
  const todo = [...retry.splice(0), piece];
  let failed = null;
  for (const p of todo) {
    try {
      await upload(p);
    } catch (err) {
      failed = err.message;
      retry.push(p);
    }
  }
  if (retry.length > MAX_RETRY) retry.splice(0, retry.length - MAX_RETRY);
  return failed ? { queued: true, error: failed } : { ok: true };
}

async function upload({ jobId, t, rate, server, token, blob }) {
  const form = new FormData();
  form.append("t", String(t));
  form.append("rate", String(rate));
  form.append("audio", blob, "piece.webm");
  let res;
  try {
    res = await fetch(`${server}/sessions/${jobId}/audio`, { method: "POST", headers: { "X-Notesos-Token": token }, body: form });
  } catch {
    throw new Error("The Notes OS server isn't running. Start it with: notesos serve");
  }
  if (!res.ok) throw new Error(`Server error ${res.status}`);
}

function release(tabId, e) {
  if (e.rec) {
    e.rec.ondataavailable = null;
    if (e.rec.state !== "inactive") e.rec.stop(); // discard the unfinished piece
  }
  e.stream.getTracks().forEach((tr) => tr.stop());
  e.ctx.close().catch(() => {});
  tabs.delete(tabId);
}
