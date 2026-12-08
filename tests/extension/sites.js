// M4 check: simulated Coursera / DeepLearning.AI / Udemy lesson pages at their real addresses.
const { chromium } = require("playwright");
const fs = require("fs"), os = require("os"), path = require("path");
// See README.md in this folder. No Claude calls: capture is stopped before notes are made.
const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const EXE = process.env.CHROME || undefined;
const SITE = process.env.SITE_DIR; // folder from make_clip.py (clip.mp4, clip.vtt)
const PAGES = path.join(__dirname, "sites");
const OUT = process.env.SHOTS || path.join(os.tmpdir(), "notesos-e2e-shots");
const JOBS = path.join(ROOT, "jobs");
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();
const file = (p, type, extra = {}) => (route) => route.fulfill({ path: p, headers: { "content-type": type, ...extra } });
const vtt = (p) => file(p, "text/vtt", { "access-control-allow-origin": "*" });

const CASES = [
  { name: "Coursera", url: "https://www.coursera.org/learn/machine-learning/lecture/abc12/gradient-descent",
    video: () => document.getElementById("v"),
    expect: { course: "Supervised Machine Learning: Regression and Classification", title: "Gradient descent", site: "Coursera" } },
  { name: "DeepLearning.AI", url: "https://learn.deeplearning.ai/courses/agentic-ai/lesson/x1/intro-to-agents",
    video: () => document.querySelector("fake-player").shadowRoot.querySelector("video"),
    expect: { course: "Agentic AI", title: "Intro to agents", site: "DeepLearning.AI" } },
  // Udemy adds ?start=<seconds> to resume; the lesson's address must not include it.
  { name: "Udemy", url: "https://www.udemy.com/course/python-bootcamp/learn/lecture/123456?start=30#overview",
    lesson: "https://www.udemy.com/course/python-bootcamp/learn/lecture/123456",
    video: () => document.getElementById("f").contentDocument.getElementById("v"),
    expect: { course: "Complete Python Bootcamp: Zero to Hero", title: "2. Variables and types", site: "Udemy" } },
];

(async () => {
  if (!SITE) throw new Error("Set SITE_DIR to the folder made by make_clip.py");
  fs.mkdirSync(OUT, { recursive: true });
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "vn-")), {
    executablePath: EXE, headless: true, viewport: { width: 1400, height: 900 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"] });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate(([t]) => chrome.storage.sync.set({ server: "http://127.0.0.1:8799", token: t }), [TOKEN]);

  const clip = file(`${SITE}/clip.mp4`, "video/mp4");
  await ctx.route("https://www.coursera.org/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.startsWith("/learn/")) return file(`${PAGES}/coursera.html`, "text/html")(r);
    if (u.pathname === "/media/clip.mp4") return clip(r);
    if (u.pathname.startsWith("/api/subtitleAssetProxy")) return vtt(`${SITE}/clip.vtt`)(r);
    return r.fulfill({ status: 404 });
  });
  await ctx.route("https://learn.deeplearning.ai/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.startsWith("/courses/")) return file(`${PAGES}/dlai.html`, "text/html")(r);
    if (u.pathname === "/media/clip.mp4") return file(`${SITE}/clip.mp4`, "video/mp4", { "access-control-allow-origin": "*" })(r);
    if (u.pathname === "/media/clip.vtt") return vtt(`${SITE}/clip.vtt`)(r);
    if (u.pathname === "/media/thumbs.vtt") return vtt(`${PAGES}/thumbs.vtt`)(r);
    return r.fulfill({ status: 404 });
  });
  // DeepLearning.AI subtitles: HLS playlists listing one WebVTT file each.
  await ctx.route("https://video.deeplearning.ai/**", (r) => {
    const u = new URL(r.request().url());
    const cors = { "access-control-allow-origin": "*" };
    if (u.pathname.endsWith(".m3u8")) {
      const piece = u.pathname.split("/").pop().replace(/_vtt\.m3u8$|\.m3u8$/, ".vtt");
      return r.fulfill({ headers: { "content-type": "application/vnd.apple.mpegurl", ...cors },
        body: `#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:400\n#EXTINF:388,\n${piece}\n#EXT-X-ENDLIST\n` });
    }
    if (u.pathname.endsWith("_en.vtt")) return vtt(`${SITE}/clip.vtt`)(r);
    if (u.pathname.endsWith("_marks.vtt")) return r.fulfill({ headers: { "content-type": "text/vtt", ...cors }, body:
      "WEBVTT\n\n00:00:00.000 --> 00:00:54.000\nIntroduction to Context Management\n\n" +
      "00:00:54.000 --> 00:01:27.000\nLearn Data Filtering and Consolidation\n\n00:01:27.000 --> 00:02:12.000\nWatch the Demo\n" });
    if (u.pathname.endsWith(".vtt")) // another language: same timings, different words
      return r.fulfill({ headers: { "content-type": "text/vtt", ...cors },
        body: fs.readFileSync(`${SITE}/clip.vtt`, "utf8").replace(/^(?!WEBVTT|\d|$).+$/gm, "texto en español") });
    return r.fulfill({ status: 404 });
  });
  await ctx.route("https://www.udemy.com/**", (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.startsWith("/course/")) return file(`${PAGES}/udemy.html`, "text/html")(r);
    if (u.pathname === "/media/clip.mp4") return clip(r);
    return r.fulfill({ status: 404 });
  });
  await ctx.route("https://vtt-c.udemycdn.com/**", vtt(`${SITE}/clip.vtt`));

  let failures = 0;
  for (const c of CASES) {
    const page = await ctx.newPage();
    await page.goto(c.url);
    await page.waitForTimeout(500);
    await page.evaluate(`(${c.video})().play()`);
    const card = page.locator("notesos-ui .card");
    await card.waitFor({ timeout: 10000 });
    const cardText = (await card.locator(".sub").innerText());
    await card.getByText("Start", { exact: true }).click();
    await page.evaluate(`(${c.video})().playbackRate = 3`);
    await page.waitForTimeout(20000);
    const pill = (await page.locator("notesos-ui .pill").innerText()).replace(/\s+/g, " ");
    const sess = (await api("/sessions")).find((x) => x.url === (c.lesson || c.url));
    await page.screenshot({ path: `${OUT}/m4-${c.name}.png` });
    await page.locator("notesos-ui .pill [data-a=stop]").click();
    c.jobDir = `${JOBS}/${sess.job_id}`;

    const raw = fs.readdirSync(`${JOBS}/${sess.job_id}/frames_raw`).sort();
    const src = JSON.parse(fs.readFileSync(`${JOBS}/${sess.job_id}/source.json`));
    const problems = [];
    for (const [k, v] of Object.entries(c.expect)) if (src[k] !== v) problems.push(`${k}=${JSON.stringify(src[k])} (want ${JSON.stringify(v)})`);
    if (sess.caption_segments !== 26) problems.push(`captions=${sess.caption_segments} (want 26)`);
    if (raw.length < 5) problems.push(`frames=${raw.length}`); // taken when the picture changes, so fewer than one per 4 s
    if (!/captions found/.test(pill)) problems.push(`pill="${pill}"`);
    failures += problems.length ? 1 : 0;
    console.log(`${problems.length ? "FAIL" : "ok  "} ${c.name}: card ${cardText} | frames ${raw.length} | captions ${sess.caption_segments} | ${problems.join("; ")}`);
    fs.copyFileSync(`${JOBS}/${sess.job_id}/frames_raw/${raw[Math.floor(raw.length / 2)]}`, `${OUT}/m4-${c.name}-frame.jpg`);
    await page.close();
  }
  await ctx.close();
  for (const c of CASES) if (c.jobDir) fs.rmSync(c.jobDir, { recursive: true, force: true }); // test lessons
  process.exit(failures ? 1 : 0);
})().catch((e) => { console.error("FAILED", e); process.exit(1); });
