// Screenshots read from the <video> itself (Phase 1 of docs/design/screenshot-quality-plan.md).
//   1. Same-site video in a small player, with a red box over it (like captions drawn by the player):
//      frames must be the video's own size (1280 wide), with no red in them.
//   2. Video from another site that doesn't allow reading its pixels: falls back to tab screenshots,
//      cropped to the player (so about the player's size on screen).
//   3. A video that is all black: no screenshots, and capture reports that the player blocks them.
// No Claude calls: each capture is stopped before notes are made, and its job is deleted.
//
//   SITE_DIR=<folder from make_clip.py> CHROME=... node tests/extension/grab.js
const { chromium } = require("playwright");
const { execFileSync } = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const SITE = process.env.SITE_DIR;
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const page = (src, box = true) => `<!doctype html><title>Grab lesson</title><body style="margin:0;background:#222">
<div style="position:relative;width:480px;height:270px;margin:40px">
  <video id="v" muted style="width:480px;height:270px" src="${src}"></video>
  ${box ? '<div style="position:absolute;left:40px;right:40px;bottom:20px;height:40px;background:#f00"></div>' : ""}
</div></body>`;
const CASES = [
  { name: "same-site video", url: "https://lessons.example.test/course/grab/lesson/same", src: "/clip.mp4", want: "video" },
  { name: "other-site video", url: "https://lessons.example.test/course/grab/lesson/other", src: "https://cdn.other.test/clip.mp4", want: "tab" },
  { name: "black video", url: "https://lessons.example.test/course/grab/lesson/black", src: "/black.mp4", want: "blocked" },
];

function redShare(file) {
  // Share of pixels that are clearly red, from a 64x36 PPM made by ffmpeg.
  const ppm = execFileSync("ffmpeg", ["-v", "error", "-i", file, "-vf", "scale=64:36", "-f", "image2pipe", "-vcodec", "ppm", "-"]);
  const data = ppm.subarray(ppm.length - 64 * 36 * 3);
  let red = 0;
  for (let i = 0; i < data.length; i += 3) if (data[i] > 180 && data[i + 1] < 80 && data[i + 2] < 80) red++;
  return red / (64 * 36);
}
const widthOf = (file) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", file]).toString().trim());

(async () => {
  if (!SITE) throw new Error("Set SITE_DIR to a folder from make_clip.py (clip.mp4)");
  const black = path.join(os.tmpdir(), "notesos-black.mp4");
  if (!fs.existsSync(black)) execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=1280x720:d=200", "-c:v", "libx264", "-pix_fmt", "yuv420p", black]);
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate(([s, t]) => chrome.storage.sync.set({ server: s, token: t }), [SERVER, TOKEN]);
  await ctx.route("https://cdn.other.test/**", (r) => r.fulfill({ path: path.join(SITE, "clip.mp4"), headers: { "content-type": "video/mp4" } })); // no CORS header
  await ctx.route("https://lessons.example.test/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname === "/clip.mp4") return r.fulfill({ path: path.join(SITE, "clip.mp4"), headers: { "content-type": "video/mp4" } });
    if (u.pathname === "/black.mp4") return r.fulfill({ path: black, headers: { "content-type": "video/mp4" } });
    const c = CASES.find((x) => x.url.endsWith(u.pathname));
    return r.fulfill({ body: page(c.src, c.want !== "blocked"), headers: { "content-type": "text/html" } });
  });

  const problems = [];
  for (const c of CASES) {
    const tab = await ctx.newPage();
    tab.on("pageerror", (e) => problems.push(`${c.name}: page error ${e.message}`));
    await tab.goto(c.url);
    await tab.evaluate(() => document.getElementById("v").play());
    const card = tab.locator("notesos-ui .card");
    await card.waitFor({ timeout: 10000 });
    await card.getByText("Start", { exact: true }).click();
    await tab.evaluate(() => (document.getElementById("v").playbackRate = 2));
    await sleep(14000);
    const sess = (await api("/sessions")).find((x) => x.url === c.url);
    const dir = path.join(ROOT, "jobs", sess.job_id, "frames_raw");
    const raw = fs.existsSync(dir) ? fs.readdirSync(dir).filter((f) => f.endsWith(".jpg")).sort() : [];
    const pill = await tab.locator("notesos-ui .pill .msg").innerText().catch(() => "");
    const mid = raw.length ? path.join(dir, raw[Math.floor(raw.length / 2)]) : null;
    const w = mid ? widthOf(mid) : 0, red = mid ? redShare(mid) : 0;
    const bad = [];
    if (c.want === "video" && !(raw.length >= 5 && w === 1280 && red < 0.01)) bad.push(`frames ${raw.length}, width ${w}, red ${(red * 100).toFixed(1)}%`);
    if (c.want === "tab" && !(raw.length >= 5 && w >= 440 && w <= 500)) bad.push(`frames ${raw.length}, width ${w} (want ~480)`);
    if (c.want === "blocked" && !(raw.length === 0 && /blocked/i.test(pill))) bad.push(`frames ${raw.length}, pill "${pill}"`);
    console.log(`${bad.length ? "FAIL" : "ok  "} ${c.name}: ${raw.length} frames, width ${w}, red ${(red * 100).toFixed(1)}% | pill "${pill}" ${bad.join("; ")}`);
    problems.push(...bad.map((b) => `${c.name}: ${b}`));
    await tab.locator("notesos-ui .pill").getByTitle("Stop without making notes").click().catch(() => {});
    await sleep(1000);
    fs.rmSync(path.join(ROOT, "jobs", sess.job_id), { recursive: true, force: true });
    await tab.close();
  }
  await ctx.close();
  console.log(problems.length ? `\nFAILED: ${problems.join("; ")}` : "\nall screenshot sources ok");
  process.exit(problems.length ? 1 : 0);
})().catch((e) => { console.error("FAILED", e); process.exit(1); });
