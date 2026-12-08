// M5 check: a lesson with sound but no captions. The extension should record the tab's audio in
// pieces (one per stretch of continuous playing) and send them with the right video times.
// No Claude calls: capture is left unfinished; check_audio.py then transcribes the pieces with Whisper.
//
//   AUDIO_DIR=<folder with clip.webm> CHROME=... node tests/extension/audio.js
const { chromium } = require("playwright");
const fs = require("fs"), os = require("os"), path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const DIR = process.env.AUDIO_DIR;
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const URL_ = "https://lessons.example.test/course/audio-only/lesson/1";
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const PAGE = `<!doctype html><title>Audio only lesson</title>
<body style="margin:0;background:#111"><h1 style="color:#eee;font-family:sans-serif">Audio only lesson</h1>
<video id="v" controls style="width:960px;height:540px" src="/clip.webm"></video></body>`;

// Byte ranges, so the player can seek (route.fulfill({ path }) always sends the whole file).
const clipCache = {};
function serveRange(route, file, type) {
  const buf = (clipCache[file] ||= fs.readFileSync(file));
  const m = /bytes=(\d+)-(\d*)/.exec(route.request().headers()["range"] || "");
  if (!m) return route.fulfill({ body: buf, headers: { "content-type": type, "accept-ranges": "bytes" } });
  const start = Number(m[1]);
  const end = m[2] ? Math.min(Number(m[2]), buf.length - 1) : buf.length - 1;
  return route.fulfill({ status: 206, body: buf.subarray(start, end + 1), headers: {
    "content-type": type, "accept-ranges": "bytes", "content-range": `bytes ${start}-${end}/${buf.length}` } });
}

(async () => {
  if (!DIR) throw new Error("Set AUDIO_DIR to a folder with clip.webm (video with Opus audio)");
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  sw.on("console", (m) => console.log("[sw]", m.text()));
  await sw.evaluate(([s, t]) => chrome.storage.sync.set({ server: s, token: t }), [SERVER, TOKEN]);
  await ctx.route("https://lessons.example.test/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname === "/clip.webm") return serveRange(r, path.join(DIR, "clip.webm"), "video/webm");
    return r.fulfill({ body: PAGE, headers: { "content-type": "text/html" } });
  });

  const page = await ctx.newPage();
  page.on("console", (m) => /error|warn/.test(m.type()) && console.log(`[page ${m.type()}]`, m.text()));
  await page.goto(URL_);
  const v = (js) => page.evaluate(`(() => { const v = document.getElementById("v"); ${js} })()`);
  await v("return v.play()");
  const card = page.locator("notesos-ui .card");
  await card.waitFor({ timeout: 10000 });
  await card.getByText("Start", { exact: true }).click();
  const pill = page.locator("notesos-ui .pill .msg");
  await v("v.playbackRate = 1.5");

  // Piece 1: from ~8 s of no captions, at 1.5x, until the pause.
  await sleep(22000);
  const pillText = await pill.innerText();
  console.log("pill:", pillText);
  await v("v.pause()");
  await sleep(2500);
  // Piece 2: resume at 1.5x for a while, then jump ahead.
  await v("return v.play()");
  await sleep(12000);
  // Piece 3: after a seek, at normal speed.
  await v("v.currentTime = 95; v.playbackRate = 1");
  await sleep(20000);
  await v("v.pause()"); // ends (and uploads) the last piece
  await sleep(3000);

  const sess = (await api("/sessions")).find((x) => x.url === URL_);
  const dir = path.join(ROOT, "jobs", sess.job_id, "audio");
  const pieces = (fs.existsSync(dir) ? fs.readdirSync(dir) : []).filter((f) => f.endsWith(".json")).sort()
    .map((f) => ({ f, ...JSON.parse(fs.readFileSync(path.join(dir, f), "utf8")), kb: Math.round(fs.statSync(path.join(dir, f.replace(".json", ".webm"))).size / 1024) }));
  console.log("job", sess.job_id, "| frames", sess.frames, "| captions", sess.caption_segments, "| audio pieces", sess.audio_chunks);
  for (const p of pieces) console.log(`  piece t=${p.t.toFixed(2)}s rate=${p.rate} ${p.kb} KB`);

  const problems = [];
  if (!/recording the sound/.test(pillText)) problems.push(`pill="${pillText}"`);
  if (pieces.length !== 3) problems.push(`${pieces.length} pieces (want 3)`);
  if (pieces.length === 3) {
    if (!(pieces[0].t > 5 && pieces[0].t < 20 && pieces[0].rate === 1.5)) problems.push("piece 1 start/rate");
    if (!(pieces[2].t >= 95 && pieces[2].t < 97 && pieces[2].rate === 1)) problems.push("piece 3 start/rate");
  }
  console.log(problems.length ? `FAIL ${problems.join("; ")}` : "ok   audio pieces");
  console.log(`JOB=${sess.job_id}`);
  await ctx.close();
  process.exit(problems.length ? 1 : 0);
})().catch((e) => {
  console.error("FAILED", e);
  process.exit(1);
});
