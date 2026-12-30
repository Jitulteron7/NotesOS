// Edge cases while watching: pause/resume, slow (0.5x) and fast speeds, going back 15 s, and
// playing the lesson again after it ended.
//   A. A lesson with no captions (sound is recorded): pieces must carry the right start time and speed.
//   B. A lesson with captions: screenshots and captions survive the same moves; the end makes notes
//      (real Claude calls, about $0.10-0.25) and playing it again must not make them a second time.
//
//   SITE_DIR=<folder from make_clip.py> AUDIO_DIR=<folder with clip.webm> CHROME=... node tests/extension/edge.js
const { chromium } = require("playwright");
const fs = require("fs"), os = require("os"), path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const SITE = process.env.SITE_DIR, AUDIO = process.env.AUDIO_DIR;
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const URL_A = "https://lessons.example.test/course/edge/lesson/no-captions";
const URL_B = "https://lessons.example.test/course/edge/lesson/with-captions";

const page = (src, track) => `<!doctype html><title>Edge lesson</title><body style="margin:0;background:#111">
<video id="v" controls style="width:960px;height:540px" src="${src}">${track ? '<track kind="subtitles" srclang="en" label="English" src="/clip.vtt">' : ""}</video></body>`;

const cache = {};
function serve(route, file, type) {
  const buf = (cache[file] ||= fs.readFileSync(file));
  const m = /bytes=(\d+)-(\d*)/.exec(route.request().headers()["range"] || "");
  if (!m) return route.fulfill({ body: buf, headers: { "content-type": type, "accept-ranges": "bytes" } });
  const start = +m[1], end = m[2] ? Math.min(+m[2], buf.length - 1) : buf.length - 1;
  return route.fulfill({ status: 206, body: buf.subarray(start, end + 1), headers: {
    "content-type": type, "accept-ranges": "bytes", "content-range": `bytes ${start}-${end}/${buf.length}` } });
}

const problems = [];
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) problems.push(what); };

(async () => {
  if (!SITE || !AUDIO) throw new Error("Set SITE_DIR (clip.mp4, clip.vtt) and AUDIO_DIR (clip.webm)");
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate(([s, t]) => chrome.storage.sync.set({ server: s, token: t }), [SERVER, TOKEN]);
  await ctx.route("https://lessons.example.test/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname === "/clip.webm") return serve(r, path.join(AUDIO, "clip.webm"), "video/webm");
    if (u.pathname === "/clip.mp4") return serve(r, path.join(SITE, "clip.mp4"), "video/mp4");
    if (u.pathname === "/clip.vtt") return r.fulfill({ path: path.join(SITE, "clip.vtt"), headers: { "content-type": "text/vtt" } });
    const b = u.pathname.endsWith("with-captions");
    return r.fulfill({ body: page(b ? "/clip.mp4" : "/clip.webm", b), headers: { "content-type": "text/html" } });
  });
  const tab = await ctx.newPage();
  tab.on("pageerror", (e) => problems.push("page error: " + e.message));
  const v = (js) => tab.evaluate(`(() => { const v = document.getElementById("v"); ${js} })()`);
  const pill = () => tab.locator("notesos-ui .pill .msg").innerText().catch(() => "");
  const session = async (url) => (await api("/sessions")).filter((x) => x.url === url);
  const start = async () => {
    await v("return v.play()");
    const card = tab.locator("notesos-ui .card");
    await card.waitFor({ timeout: 10000 });
    await card.getByText("Start", { exact: true }).click();
  };

  // ---------- A. No captions: sound pieces ----------
  console.log("== A. no captions (sound recorded)");
  await tab.goto(URL_A);
  await v("v.currentTime = 30"); // room to go back 15 s later
  await start();
  await v("v.playbackRate = 0.5");
  await sleep(14000); // sound starts after ~8 s; piece 1 at 0.5x
  await v("v.pause()"); await sleep(3000);
  await v("return v.play()"); await sleep(6000); // piece 2, still 0.5x
  const tBack = await v("const t = v.currentTime; v.currentTime = Math.max(0, t - 15); return t");
  await sleep(10000); // piece 3: after going back 15 s
  await v("v.playbackRate = 2"); await sleep(8000); // piece 4 at 2x
  await v("v.pause()"); await sleep(3000);
  const [a] = await session(URL_A);
  const dir = path.join(ROOT, "jobs", a.job_id, "audio");
  // In the order they were recorded (file names follow the video time).
  const pieces = fs.readdirSync(dir).filter((f) => f.endsWith(".json"))
    .map((f) => ({ ...JSON.parse(fs.readFileSync(path.join(dir, f), "utf8")), made: fs.statSync(path.join(dir, f)).mtimeMs }))
    .sort((x, y) => x.made - y.made);
  for (const p of pieces) console.log(`     piece t=${p.t.toFixed(2)} rate=${p.rate}`);
  check(pieces.length === 4, `4 sound pieces (got ${pieces.length})`);
  if (pieces.length === 4) {
    check(pieces[0].rate === 0.5 && pieces[1].rate === 0.5, "pieces 1-2 recorded at 0.5x");
    check(pieces[1].t > pieces[0].t, "piece 2 starts where the pause was");
    check(Math.abs(pieces[2].t - (tBack - 15)) < 1.5, `piece 3 starts 15 s back (${pieces[2].t.toFixed(1)} vs ${(tBack - 15).toFixed(1)})`);
    check(pieces[3].rate === 2, "piece 4 recorded at 2x");
  }
  await tab.locator("notesos-ui .pill").getByTitle("Stop without making notes").click();
  await sleep(1500);
  console.log(`JOB_A=${a.job_id}`);
  if (process.env.ONLY === "A") {
    await ctx.close();
    console.log(problems.length ? `\nFAILED: ${problems.join("; ")}` : "\nall edge cases ok");
    process.exit(problems.length ? 1 : 0);
  }

  // ---------- B. Captions: screenshots, captions, end, replay ----------
  console.log("== B. captions, then the end and a replay");
  await tab.goto(URL_B);
  await start();
  await sleep(8000); // 1x
  await v("v.pause()"); await sleep(3000);
  const pausedFrames = (await session(URL_B))[0].frames;
  await sleep(4000);
  check((await session(URL_B))[0].frames === pausedFrames, "no screenshots while paused");
  await v("v.playbackRate = 0.5; return v.play()"); await sleep(10000);
  await v("v.currentTime = Math.max(0, v.currentTime - 15)"); await sleep(8000);
  await v("v.playbackRate = 2"); await sleep(6000);
  let [b] = await session(URL_B);
  console.log(`     before the end: frames ${b.frames}, captions ${b.caption_segments}, audio ${b.audio_chunks}, pill "${await pill()}"`);
  check(b.caption_segments > 0 && b.audio_chunks === 0, "captions used, no sound recorded");
  const frames = fs.readdirSync(path.join(ROOT, "jobs", b.job_id, "frames_raw"));
  check(new Set(frames).size === frames.length, "no screenshot overwritten");

  // Jump near the end and let it finish: this makes the notes (Claude).
  await v("v.playbackRate = 2; v.currentTime = v.duration - 8; return v.play()");
  const t0 = Date.now();
  for (; Date.now() - t0 < 300000; await sleep(4000)) {
    [b] = await session(URL_B);
    if (b.state === "waiting") {
      await tab.locator("notesos-ui #ask .card").getByText("Make notes", { exact: true }).click({ timeout: 10000 }).catch(() => {});
    }
    if (["done", "error"].includes(b.state)) break;
  }
  console.log(`     after the end: state ${b.state} ${b.error || ""} in ${Math.round((Date.now() - t0) / 1000)} s, pill "${await pill()}"`);
  check(b.state === "done", "notes made when the video ended");
  const notesTime = b.notes_path && fs.statSync(b.notes_path).mtimeMs;

  // Watch it again from the start.
  await v("v.playbackRate = 1; v.currentTime = 0; return v.play()");
  await sleep(15000);
  const again = await session(URL_B);
  const card = await tab.locator("notesos-ui .card").count();
  console.log(`     replay: sessions ${again.length}, state ${again[0].state}, card ${card}, pill "${await pill()}"`);
  check(again.length === 1 && again[0].state === "done", "replay doesn't start another capture");
  check(!notesTime || fs.statSync(b.notes_path).mtimeMs === notesTime, "replay doesn't remake the notes");
  console.log(`JOB_B=${b.job_id} NOTES=${b.notes_path || ""}`);

  await ctx.close();
  console.log(problems.length ? `\nFAILED: ${problems.join("; ")}` : "\nall edge cases ok");
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error("FAILED", e); process.exit(1); });
