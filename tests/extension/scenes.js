// Screenshots on change (Phase 2 of docs/design/screenshot-quality-plan.md), on the lesson made by
// make_scenes_clip.py (2:10 long; only the first 45 s are played): a 2 s slide, a crossfade, a new bullet, a scrolling code page and a talking head.
// Plays 0–20 s, pauses, goes back to 2 s and plays to the end, then checks which moments were taken
// and the timeline of changes sent to the server. No Claude calls: capture is stopped before the end,
// and the test lesson is deleted.
//
//   .venv/bin/python tests/extension/make_scenes_clip.py $SCENES_DIR/scenes.webm
//   SCENES_DIR=... CHROME=... node tests/extension/scenes.js
const { chromium } = require("playwright");
const { execFileSync } = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const DIR = process.env.SCENES_DIR;
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const URL_ = "https://lessons.example.test/course/scenes/lesson/changes";

const PAGE = `<!doctype html><title>Scenes lesson</title><body style="margin:0;background:#222">
<video id="v" muted style="width:480px;height:270px;margin:40px" src="/scenes.webm"></video></body>`;

/** Average colour of the top strip (the slide's title bar) as [r, g, b]. */
function titleColor(file) {
  const ppm = execFileSync("ffmpeg", ["-v", "error", "-i", file, "-vf", "crop=iw:ih/8:0:0,scale=1:1", "-f", "image2pipe", "-vcodec", "ppm", "-"]);
  return [...ppm.subarray(ppm.length - 3)];
}
/** Serve a file with byte ranges, like a real server, so the video can seek. */
function serveRange(route, file) {
  const data = fs.readFileSync(file);
  const m = /bytes=(\d*)-(\d*)/.exec(route.request().headers().range || "");
  if (!m) return route.fulfill({ body: data, headers: { "content-type": "video/webm", "accept-ranges": "bytes" } });
  const start = Number(m[1] || 0);
  const end = m[2] ? Math.min(Number(m[2]), data.length - 1) : data.length - 1;
  return route.fulfill({ status: 206, body: data.subarray(start, end + 1), headers: {
    "content-type": "video/webm", "accept-ranges": "bytes", "content-range": `bytes ${start}-${end}/${data.length}` } });
}
const widthOf = (file) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", file]).toString().trim());

(async () => {
  if (!DIR || !fs.existsSync(path.join(DIR, "scenes.webm"))) throw new Error("Set SCENES_DIR to a folder with scenes.webm from make_scenes_clip.py");
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate(([s, t]) => chrome.storage.sync.set({ server: s, token: t }), [SERVER, TOKEN]);
  await ctx.route("https://lessons.example.test/**", (r) => {
    if (new URL(r.request().url()).pathname === "/scenes.webm") return serveRange(r, path.join(DIR, "scenes.webm"));
    return r.fulfill({ body: PAGE, headers: { "content-type": "text/html" } });
  });

  const problems = [];
  const check = (ok, what) => {
    console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
    if (!ok) problems.push(what);
  };
  const tab = await ctx.newPage();
  tab.on("pageerror", (e) => problems.push(`page error ${e.message}`));
  await tab.goto(URL_);
  await tab.evaluate(() => document.getElementById("v").play());
  const card = tab.locator("notesos-ui .card");
  await card.waitFor({ timeout: 10000 });
  await card.getByText("Start", { exact: true }).click();
  const at = () => tab.evaluate(() => document.getElementById("v").currentTime);
  const until = async (t) => { while ((await at()) < t) await sleep(200); };
  await tab.evaluate(() => { document.getElementById("v").currentTime = 0; });
  await until(20);
  await tab.evaluate(() => document.getElementById("v").pause());
  await sleep(2000);
  const back = await tab.evaluate(() => new Promise((ok) => {
    const v = document.getElementById("v");
    v.addEventListener("seeked", () => { v.play(); ok(v.currentTime); }, { once: true });
    v.currentTime = 2;
  }));
  check(Math.abs(back - 2) < 0.2, `went back to ${back.toFixed(2)} s`);
  await until(44.5);
  await tab.evaluate(() => document.getElementById("v").pause());
  await tab.locator("notesos-ui .pill").getByTitle("Stop without making notes").click();
  await sleep(1500);

  const sess = (await api("/sessions")).find((x) => x.url === URL_);
  const job = path.join(ROOT, "jobs", sess.job_id);
  const raw = fs.readdirSync(path.join(job, "frames_raw")).filter((f) => /^t\d+\.jpg$/.test(f)).sort();
  const times = raw.map((f) => Number(f.slice(1, -4)) / 1000);
  const file = (t) => path.join(job, "frames_raw", raw[times.indexOf(t)]);
  const within = (a, b) => times.filter((t) => t > a && t < b);
  console.log(`screenshots at ${times.map((t) => t.toFixed(1)).join(", ")}`);

  check(raw.length >= 6 && raw.length <= 16, `${raw.length} screenshots (6–16 expected: each picture once, plus backups)`);
  check(times.every((t) => widthOf(file(t)) === 1280), "all are the video's own size (1280 wide)");
  const short = within(8.4, 10.0);
  check(short.length >= 1, `the 2-second slide was caught (${short.join(", ") || "none"})`);
  if (short.length) {
    const [r, g, b] = titleColor(file(short[0]));
    check(r > 150 && g < 100 && b < 100, `...and it is that slide, red title bar (rgb ${r},${g},${b})`);
  }
  check(within(10.05, 11.0).length === 0, `nothing taken mid-fade (${within(10.05, 11.0).join(", ") || "none"})`);
  check(within(15.4, 19.0).length >= 1, `the new bullet was caught (${within(15.4, 19.0).join(", ") || "none"})`);
  check(within(19.3, 23.0).length === 0, `nothing taken mid-scroll (${within(19.3, 23.0).join(", ") || "none"})`);
  check(within(23.2, 27.0).length >= 1, `the code page once still (${within(23.2, 27.0).join(", ") || "none"})`);
  const head = within(27.0, 45);
  check(head.length >= 1 && head.length <= 3, `talking head: backups only (${head.join(", ")})`);

  const spansFile = path.join(job, "scenes.json");
  const spans = fs.existsSync(spansFile) ? JSON.parse(fs.readFileSync(spansFile, "utf8")) : [];
  console.log(`timeline: ${spans.map((s) => `${s.start}–${s.end} (${s.changes.length} changes)`).join("; ")}`);
  const first = spans.find((s) => s.start < 1 && s.end > 18 && s.end < 21);
  const second = spans.find((s) => s.start > 1.5 && s.start < 3 && s.end > 43);
  check(!!first && !!second, "two stretches of playing: 0–20 s, then 2 s to the end (the pause and seek split them)");
  const changes = spans.flatMap((s) => s.changes);
  // (Slide A → B at 8 s isn't a "change": same layout and, in grey, nearly the same title bar, so under
  // 10% of the picture moves. It is still caught as new content, checked above.)
  check(changes.some((c) => c > 18.5 && c < 20), "change at 19 s (code page starts scrolling)");
  check(changes.some((c) => c > 26.5 && c < 27.5), "change at 27 s (code page → talking head)");

  if (!process.env.KEEP) fs.rmSync(job, { recursive: true, force: true });
  await ctx.close();
  console.log(problems.length ? `\nFAILED: ${problems.join("; ")}` : "\ncapture on change ok");
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error("FAILED", e); process.exit(1); });
