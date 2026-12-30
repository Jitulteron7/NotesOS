// The question before notes are made: on the page, in the popup, "not now", several lessons, an old server.
// Starts its own server with a made-up AI, so it costs nothing. See README.md in this folder.
const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const ROOT = path.resolve(__dirname, "../..");
const EXT = path.join(ROOT, "extension");
const PORT = 8797, SITE = 8796;
const SERVER = `http://127.0.0.1:${PORT}`;
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "notesos-confirm-"));
const OUT = process.env.SHOTS;
const H = { "X-Notesos-Token": "test-token", "Content-Type": "application/json" };

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const problems = [];
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) problems.push(what); };
const api = async (p) => (await fetch(SERVER + p, { headers: H })).json();
const lesson = async (n) => (await api("/sessions")).find((s) => s.url.includes(`lesson${n}.html`));
const calls = () => (fs.existsSync(`${TMP}/calls`) ? fs.readFileSync(`${TMP}/calls`, "utf8").trim().split("\n").length : 0);
async function until(fn, what, ms = 25000) {
  for (const t0 = Date.now(); Date.now() - t0 < ms; await sleep(200)) if (await fn()) return true;
  check(false, `timed out: ${what}`);
  return false;
}

const server = spawn(path.join(ROOT, ".venv/bin/python"), [path.join(__dirname, "confirm_server.py"), TMP, PORT, SITE],
  { stdio: ["ignore", "pipe", "inherit"] });
let ctx;

(async () => {
  await until(() => fetch(`${SERVER}/health`).then(() => true, () => false), "server started");
  ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "notesos-pw-")), {
    executablePath: process.env.CHROME || undefined, headless: !process.env.HEADED, viewport: { width: 1280, height: 800 },
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, "--autoplay-policy=no-user-gesture-required"],
  });
  const sw = ctx.serviceWorkers()[0] || (await ctx.waitForEvent("serviceworker"));
  await sw.evaluate((server) => chrome.storage.sync.set({ server, token: "test-token" }), SERVER);
  const badge = () => sw.evaluate(() => chrome.action.getBadgeText({}));
  const shot = async (p, name) => { if (OUT) { fs.mkdirSync(OUT, { recursive: true }); await p.screenshot({ path: `${OUT}/${name}.png` }); } };
  const popup = await ctx.newPage();
  await popup.setViewportSize({ width: 360, height: 640 });
  const openPopup = () => popup.goto(`chrome-extension://${new URL(sw.url()).host}/popup.html`);

  const capture = async (n) => {
    const page = await ctx.newPage();
    await page.goto(`http://127.0.0.1:${SITE}/lesson${n}.html`);
    await page.evaluate(() => document.getElementById("v").play());
    await page.locator("notesos-ui .card").getByText("Start", { exact: true }).click({ timeout: 15000 });
    await until(async () => (await lesson(n))?.frames > 0 && (await lesson(n)).caption_segments > 0, `lesson ${n} captured`);
    return page;
  };
  const ask = (page) => page.locator("notesos-ui #ask .card");
  const makeNow = (page) => page.locator("notesos-ui .pill").getByText("Make notes now").click();

  // 1. The question on the page: cost and time, and nothing is made until the yes.
  const one = await capture(1);
  await makeNow(one);
  await ask(one).waitFor({ timeout: 20000 });
  const text = (await ask(one).innerText()).replace(/\s+/g, " ");
  console.log("     ", text);
  check(/Cost: about \$/.test(text) && /Time: about/.test(text), "cost and time are shown");
  check(calls() === 0 && (await lesson(1)).state === "waiting", "nothing made before the yes");
  await shot(one, "1-question");
  await ask(one).getByText("Not now").click();
  await sleep(500);
  check(calls() === 0 && (await lesson(1)).state === "waiting", "not now: the lesson waits");
  await until(async () => (await badge()) === "1", "the icon counts it");

  // 2. The lesson page is closed; two more lessons wait too. The popup makes them all.
  await one.close();
  const two = await capture(2);
  await makeNow(two);
  await ask(two).waitFor({ timeout: 20000 });
  await two.close(); // without answering
  await openPopup();
  await until(async () => /Make all \(2\)/.test(await popup.innerText("#waiting")), "popup lists both");
  console.log("     ", (await popup.innerText("#waiting")).replace(/\s+/g, " "));
  await shot(popup, "2-popup");
  check(calls() === 0, "closing the page isn't a yes");
  await popup.getByText("Make all (2)").click();
  await until(async () => (await lesson(1)).state === "done" && (await lesson(2)).state === "done", "both made");
  check(calls() === 2, "one call each");
  await until(async () => (await badge()) === "", "the count is gone");

  // 3. Over the limit: a second click. Yes on the page makes the notes and offers to open them.
  await fetch(`${SERVER}/settings`, { method: "PUT", headers: H, body: JSON.stringify({ model: "openai:not-a-real-model" }) });
  const three = await capture(3);
  await makeNow(three);
  await ask(three).waitFor({ timeout: 20000 });
  await ask(three).getByText("Make notes", { exact: true }).click();
  await sleep(500);
  check(calls() === 2 && /cost unknown/.test(await ask(three).innerText()), "unknown price needs a second click");
  await ask(three).getByText("Yes, cost unknown").click();
  await three.locator("notesos-ui").getByText("Notes ready").waitFor({ timeout: 20000 });
  check(calls() === 3, "made after the second click");

  // 4. Remake from the popup, then not now: the old notes stay.
  await three.bringToFront();
  await popup.reload();
  await popup.getByText("Remake notes").click();
  await until(async () => (await lesson(3)).state === "waiting", "remake asks");
  await until(async () => (await popup.getByText("Not now").count()) === 1, "popup offers not now");
  await shot(popup, "3-remake");
  await popup.getByText("Not now").click();
  await until(async () => (await lesson(3)).state === "done", "back to the old notes");
  check(calls() === 3 && !!(await lesson(3)).notes_url, "remake refused: nothing spent, notes still there");

  // 5. A server from before this change would start without asking: the extension doesn't use it.
  fs.writeFileSync(`${TMP}/old`, "");
  await popup.reload();
  await until(async () => /too old/.test(await popup.innerText("#server")), "popup says the server is too old");
  check(calls() === 3, "an old server isn't asked to make notes");
})().catch((e) => { console.error(e); problems.push(String(e)); }).finally(async () => {
  await ctx?.close().catch(() => {});
  server.kill();
  fs.rmSync(TMP, { recursive: true, force: true });
  console.log(problems.length ? `\nFAILED: ${problems.join("; ")}` : "\nall ok");
  process.exit(problems.length ? 1 : 0);
});
