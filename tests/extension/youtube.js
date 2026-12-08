// YouTube check: a simulated watch page at its real address. The extension should wait for the ad to
// end, switch CC on for a moment so the player fetches its json3 caption file, read all of it, ignore
// the ad's captions, and switch CC back off. No Claude calls: capture is stopped before notes are made.
//
//   SITE_DIR=<folder from make_clip.py> CHROME=... node tests/extension/youtube.js
const { chromium } = require("playwright");
const fs = require("fs"), os = require("os"), path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const SITE = process.env.SITE_DIR;
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const URL_ = "https://www.youtube.com/watch?v=abc123XYZ_0&t=12s";
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// clip.vtt -> YouTube's json3 (auto-caption style: word pieces with offsets, plus line-break events).
function json3(vtt) {
  const events = [];
  for (const b of vtt.split(/\n{2,}/)) {
    const m = b.match(/(\d+):(\d+):(\d+)\.(\d+) --> (\d+):(\d+):(\d+)\.(\d+)\n([\s\S]+)/);
    if (!m) continue;
    const ms = (h, mi, s, f) => ((+h * 60 + +mi) * 60 + +s) * 1000 + +f;
    const start = ms(m[1], m[2], m[3], m[4]), end = ms(m[5], m[6], m[7], m[8]);
    const words = m[9].replace(/\s+/g, " ").trim().split(" ");
    events.push({ tStartMs: start, dDurationMs: end - start, wWinId: 1,
      segs: words.map((w, i) => (i ? { utf8: " " + w, tOffsetMs: i * 200 } : { utf8: w })) });
    events.push({ tStartMs: end - 10, dDurationMs: 10, wWinId: 1, aAppend: 1, segs: [{ utf8: "\n" }] });
  }
  return JSON.stringify({ wireMagic: "pb3", events });
}

(async () => {
  if (!SITE) throw new Error("Set SITE_DIR to a folder from make_clip.py (clip.mp4, clip.vtt)");
  const cues = fs.readFileSync(path.join(SITE, "clip.vtt"), "utf8").split(/\n{2,}/).filter((b) => b.includes("-->")).length;
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate(([s, t]) => chrome.storage.sync.set({ server: s, token: t }), [SERVER, TOKEN]);
  const asked = [];
  await ctx.route("https://www.youtube.com/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname === "/clip.mp4" || u.pathname === "/ad.mp4") return r.fulfill({ path: path.join(SITE, "clip.mp4"), headers: { "content-type": "video/mp4" } });
    if (u.pathname === "/api/timedtext") {
      asked.push(u.searchParams.get("v"));
      const body = u.searchParams.get("v") === "abc123XYZ_0"
        ? json3(fs.readFileSync(path.join(SITE, "clip.vtt"), "utf8"))
        : JSON.stringify({ events: [{ tStartMs: 0, dDurationMs: 4000, segs: [{ utf8: "AD CAPTION buy now" }] }] });
      return r.fulfill({ body, headers: { "content-type": "application/json" } });
    }
    return r.fulfill({ path: path.join(__dirname, "sites/youtube.html"), headers: { "content-type": "text/html" } });
  });

  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.log("[pageerror]", e.message));
  await page.goto(URL_);
  // The real video starts after the ad; the card appears once a lesson-sized video plays.
  const card = page.locator("notesos-ui .card");
  await card.waitFor({ timeout: 20000 });
  await card.getByText("Start", { exact: true }).click();
  await page.evaluate(() => (document.getElementById("v").playbackRate = 2));
  await sleep(12000);
  const pill = await page.locator("notesos-ui .pill .msg").innerText();
  const ccAfter = await page.getAttribute(".ytp-subtitles-button", "aria-pressed");
  const sess = (await api("/sessions")).find((x) => x.url.includes("abc123XYZ_0"));
  const capFile = path.join(ROOT, "jobs", sess.job_id, "captions.json");
  const caps = fs.existsSync(capFile) ? JSON.parse(fs.readFileSync(capFile, "utf8")) : [];
  console.log(`job ${sess.job_id} | title "${sess.title}" | url ${sess.url} | frames ${sess.frames} | captions ${sess.caption_segments}/${cues} | audio ${sess.audio_chunks}`);
  console.log(`pill "${pill}" | CC after: ${ccAfter} | timedtext asked for: ${asked.join(", ")}`);

  const problems = [];
  if (!/captions found/.test(pill)) problems.push(`pill="${pill}"`);
  if (sess.caption_segments !== cues) problems.push(`${sess.caption_segments} captions (want ${cues})`);
  if (JSON.stringify(caps).includes("AD CAPTION")) problems.push("ad captions were kept");
  if (asked.includes("AD0000000xy")) problems.push("CC was switched on during the ad");
  if (ccAfter !== "false") problems.push("CC left on");
  if (sess.audio_chunks) problems.push("recorded sound although captions exist");
  if (sess.url !== "https://www.youtube.com/watch?v=abc123XYZ_0") problems.push(`lesson url ${sess.url}`);
  if (!(sess.frames > 0)) problems.push("no screenshots");

  await page.locator("notesos-ui .pill").getByTitle("Stop without making notes").click();
  await sleep(1500);
  fs.rmSync(path.join(ROOT, "jobs", sess.job_id), { recursive: true, force: true });
  console.log(problems.length ? `FAIL ${problems.join("; ")}` : "ok   YouTube captions");
  await ctx.close();
  process.exit(problems.length ? 1 : 0);
})().catch((e) => {
  console.error("FAILED", e);
  process.exit(1);
});
