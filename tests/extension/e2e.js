// End-to-end check of the extension: load it, play the test lesson, accept the prompt,
// let it capture at 3x speed until the video ends, and wait for the notes.
const { chromium } = require("playwright");
const fs = require("fs");
const os = require("os");
const path = require("path");

// See README.md in this folder for how to run it.
const EXT = path.resolve(__dirname, "../../extension");
const EXE = process.env.CHROME || undefined; // Chromium or Chrome for Testing (branded Chrome ignores --load-extension)
const OUT = process.env.SHOTS || path.join(os.tmpdir(), "notesos-e2e-shots");
const PAGE = process.env.PAGE || "http://127.0.0.1:8790/page.html";
const SERVER = process.env.SERVER || "http://127.0.0.1:8799";
const TOKEN = fs.readFileSync(path.join(os.homedir(), ".notesos/token"), "utf8").trim();
const headless = process.env.HEADED ? false : true;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = async (p) => (await fetch(SERVER + p, { headers: { "X-Notesos-Token": TOKEN } })).json();

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "notesos-pw-"));
  const ctx = await chromium.launchPersistentContext(profile, {
    executablePath: EXE,
    headless,
    viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"],
  });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  const extId = new URL(sw.url()).host;
  console.log("extension", extId);
  sw.on("console", (m) => console.log("[sw]", m.text()));
  await sw.evaluate(([server, token]) => chrome.storage.sync.set({ server, token }), [SERVER, TOKEN]);

  // 1. The prompt appears by itself when the lesson plays.
  const page = await ctx.newPage();
  page.on("console", (m) => m.type() === "error" && console.log("[page error]", m.text()));
  await page.goto(PAGE);
  await page.evaluate(() => document.getElementById("v").play());
  const card = page.locator("notesos-ui .card");
  await card.waitFor({ timeout: 10000 });
  console.log("card:", (await card.innerText()).replace(/\s+/g, " "));
  await page.screenshot({ path: `${OUT}/1-card.png` });

  // 2. Start, then speed up.
  await card.getByText("Start", { exact: true }).click();
  const pill = page.locator("notesos-ui .pill");
  await pill.waitFor({ timeout: 10000 });
  await page.evaluate(() => { document.getElementById("v").playbackRate = 3; });
  await sleep(6000);
  console.log("pill:", (await pill.innerText()).replace(/\s+/g, " "));
  await page.screenshot({ path: `${OUT}/2-recording.png` });

  // 3. Popup while recording (opened as a page; it reads the active tab, so bring the lesson to front after).
  const sessions = await api("/sessions");
  const job = sessions[0];
  console.log("server session:", job.job_id, job.title, "| frames", job.frames, "| captions", job.caption_segments);

  // 4. Wait for the end of the video and the notes.
  const t0 = Date.now();
  let status;
  while (Date.now() - t0 < 10 * 60 * 1000) {
    await sleep(10000);
    const ct = await page.evaluate(() => document.getElementById("v").currentTime);
    status = await api(`/sessions/${job.job_id}`);
    console.log(`t=${ct.toFixed(0)}s state=${status.state} frames=${status.frames} captions=${status.caption_segments}`);
    if (status.state === "waiting") { // the question about cost and time
      const ask = page.locator("notesos-ui #ask .card");
      await ask.waitFor({ timeout: 10000 });
      console.log("ask:", (await ask.innerText()).replace(/\s+/g, " "));
      await ask.getByText("Make notes", { exact: true }).click();
    }
    if (status.state === "done" || status.state === "error") break;
  }
  await page.locator("notesos-ui").getByText("Notes ready").waitFor({ timeout: 15000 }).catch(() => {});
  console.log("pill at end:", (await page.locator("notesos-ui #main").innerText().catch(() => "")).replace(/\s+/g, " "));
  await page.screenshot({ path: `${OUT}/3-done.png` });
  console.log("final:", JSON.stringify(status));

  // 5. Popup page.
  const popup = await ctx.newPage();
  await popup.setViewportSize({ width: 360, height: 520 });
  await popup.goto(`chrome-extension://${extId}/popup.html`);
  await sleep(1500);
  await popup.screenshot({ path: `${OUT}/4-popup.png` });
  console.log("popup:", (await popup.innerText("body")).replace(/\s+/g, " ").slice(0, 400));
  await popup.close();

  // 6. "Never on this site" in a fresh tab: no card on the next play.
  const p2 = await ctx.newPage();
  await p2.goto(PAGE + "?lesson=2");
  await p2.evaluate(() => document.getElementById("v").play());
  const card2 = p2.locator("notesos-ui .card");
  await card2.waitFor({ timeout: 10000 });
  await card2.getByText("Never on this site").click();
  await p2.reload();
  await p2.evaluate(() => document.getElementById("v").play());
  await sleep(4000);
  console.log("card after 'never':", await p2.locator("notesos-ui .card").count());

  await ctx.close();
})().catch((e) => {
  console.error("FAILED", e);
  process.exit(1);
});
