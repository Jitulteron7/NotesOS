import { api, approve, baseUrl, checkServer, getSettings, notesLink, prepare, settings, waitingLessons } from "./api.js";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const STATES = { capturing: "Capturing", preparing: "Working out the cost…", waiting: "Ready to make", working: "Making notes…", done: "Notes ready", error: "Failed" };

let timer = null;

$("options").onclick = () => chrome.runtime.openOptionsPage();

async function tabState(tab) {
  try {
    return await chrome.tabs.sendMessage(tab.id, { type: "popup:state" });
  } catch {
    return null; // no content script here (chrome:// page, or the page was open before the extension)
  }
}

async function render() {
  const server = await checkServer();
  $("server").innerHTML = `<span class="dot ${server.state === "ok" ? "ok" : "bad"}"></span>${esc(server.message)}`;
  if (server.state === "token") {
    $("server").innerHTML += ` <a href="#" id="fix">Open options</a>`;
    $("fix").onclick = () => chrome.runtime.openOptionsPage();
  }

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const st = tab ? await tabState(tab) : null;
  const status = await renderTab(tab, st, server.state === "ok");
  if (server.state === "ok") {
    renderSummary(await getSettings().catch(() => null), status);
    const recent = await renderRecent();
    renderWaiting(st?.jobId);
    // Come back for the estimate, or the finished notes, while something is being worked on.
    clearTimeout(timer);
    const busy = (x) => ["preparing", "working"].includes(x?.state) || x?.course_refreshing;
    if (busy(status) || recent.some(busy)) timer = setTimeout(refresh, 2000);
  } else {
    $("summary").innerHTML = "";
  }
}

function renderSummary(note, status) {
  if (!note?.summary) {
    $("summary").innerHTML = "";
    return;
  }
  const prefix = status?.note_summary && status.note_summary !== note.summary ? "Now: " : "";
  $("summary").className = "summaryline";
  $("summary").innerHTML = `<span class="ellipsis">${esc(prefix + note.summary)}</span><a href="#" id="change">Change</a>`;
  $("change").onclick = (e) => {
    e.preventDefault();
    chrome.runtime.openOptionsPage();
  };
}

async function renderTab(tab, st, serverOk) {
  const box = $("tab");
  if (!st) {
    box.innerHTML = "No video on this page. (Reload the page if it was open before the extension was installed.)";
    return null;
  }
  if (!st.hasVideo && !st.capturing && !st.jobId) {
    box.textContent = "No lesson video found on this page.";
    return null;
  }
  let status = null;
  if (st.jobId && serverOk) status = await api(`/sessions/${st.jobId}`).catch(() => null);
  const lines = [`<div class="ellipsis" style="color:var(--fg);font-weight:500">${esc(status?.title || st.title)}</div>`];
  if (st.capturing) {
    lines.push(`<div><span class="dot ${st.paused ? "" : "rec"}"></span>${st.paused ? "Paused" : "Recording"}`
      + (st.blocked ? " · screenshots blocked by the player" : "") + `</div>`);
  } else if (status) {
    lines.push(`<div>${esc(STATES[status.state] || status.state)}${status.error ? ": " + esc(status.error) : ""}</div>`);
  }
  if (status) {
    lines.push(`<div>${status.frames} screenshots · ${status.caption_segments} caption lines`
      + (st.captionSource ? "" : !st.capturing ? "" : st.audioUsed ? " · no captions, recording the sound" : " · no captions found yet") + `</div>`);
    if (status.note_summary && !st.capturing) {
      lines.push(`<div class="muted">Made with: ${esc(status.note_summary)}</div>`);
    }
    if (status.cost_usd != null) {
      lines.push(`<div class="muted" title="List price; Vertex AI bills separately">Cost so far: $${status.cost_usd.toFixed(2)}</div>`);
    }
  }
  const asking = status?.state === "waiting" && status.estimate && !st.capturing ? status.estimate : null;
  if (asking) lines.push(estimateLines(asking));
  if (st.problem) lines.push(`<div style="color:var(--red)">${esc(st.problem)}</div>`);

  const buttons = [];
  if (asking) {
    buttons.push(`<button class="primary" data-a="approve" ${serverOk ? "" : "disabled"}>Make notes</button>`);
    if (status.can_decline) buttons.push(`<button data-a="decline">Not now</button>`);
  }
  const remake = !st.capturing && (status?.state === "done" || status?.state === "error");
  if (!st.capturing) buttons.push(`<button ${asking || (remake && status.state === "done") ? "" : `class="primary" `}data-a="start" ${serverOk ? "" : "disabled"}>${st.jobId ? "Capture again" : "Start"}</button>`);
  if (st.capturing) {
    buttons.push(`<button data-a="pause">${st.paused ? "Resume" : "Pause"}</button>`);
    buttons.push(`<button class="primary" data-a="finish">Make notes now</button>`);
  }
  if (status?.notes_url) buttons.push(`<button data-a="open">Open notes</button>`);
  if (!st.capturing && (status?.state === "done" || status?.state === "error")) {
    buttons.push(`<button ${status.state === "done" ? `class="primary" ` : ""}data-a="remake" ${serverOk ? "" : "disabled"} title="Make this lesson's notes again with your current note settings">Remake notes</button>`);
  }
  if (status?.course_url) buttons.push(`<button data-a="course" title="All finished lessons of this course in one book">Course book</button>`);
  const courseAsk = status?.course_estimate;
  if (courseAsk) lines.push(estimateLines(courseAsk));
  if (status?.course_url || status?.course_lessons >= 2) buttons.push(status.course_refreshing
    ? `<button disabled>Refreshing summary…</button>`
    : courseAsk
    ? `<button class="primary" data-a="refreshYes">Write course summary</button>`
    : `<button data-a="refresh" title="Rewrite the course summary, glossary and questions to cover every finished lesson. Shows the cost first.">${status.course_url ? "Refresh course summary" : "Make course book"}</button>`);
  lines.push(`<div class="row" style="margin-top:8px">${buttons.join("")}</div>`);
  box.className = "card";
  box.innerHTML = lines.join("");

  box.onclick = async (e) => {
    const a = e.target.closest("button")?.dataset.a;
    if (!a) return;
    if (a === "open") {
      chrome.tabs.create({ url: await notesLink(status) });
      return;
    }
    if (a === "remake") {
      e.target.disabled = true;
      await prepare(st.jobId, true).catch(() => {});
      render();
      return;
    }
    if (a === "approve") {
      if (!sure(e.target, asking)) return;
      e.target.disabled = true;
      await approve(st.jobId, asking.id).catch(() => {});
      render();
      return;
    }
    if (a === "decline") {
      await api(`/sessions/${st.jobId}/decline`, { method: "POST" }).catch(() => {});
      render();
      return;
    }
    if (a === "refreshYes") {
      if (!sure(e.target, courseAsk)) return;
      e.target.disabled = true;
      await api(`/sessions/${st.jobId}/course`, { method: "POST", json: { id: courseAsk.id } }).catch(() => {});
      render();
      return;
    }
    if (a === "refresh") {
      e.target.disabled = true;
      await api(`/sessions/${st.jobId}/course`, { method: "POST" }).catch(() => {});
      render();
      return;
    }
    if (a === "course") {
      chrome.tabs.create({ url: baseUrl((await settings()).server) + status.course_url });
      return;
    }
    e.target.disabled = true;
    await chrome.tabs.sendMessage(tab.id, { type: `popup:${a}` }).catch(() => {});
    render();
  };
  return status;
}

const estimateLines = (est) => est.lines.map((l, i) => `<div${i > 2 ? ` style="color:var(--red)"` : ""}>${esc(l)}</div>`).join("");

// Over the limit, or no known price: the first click only turns the button into the amount.
function sure(button, est) {
  if (!est.careful || button.dataset.sure) return true;
  button.dataset.sure = "1";
  button.textContent = `Yes, ${est.cost}`;
  return false;
}

// Not while a button waits for its second click: redrawing would undo the first.
function refresh() {
  if (document.querySelector("[data-sure]")) timer = setTimeout(refresh, 2000);
  else render();
}

/** Lessons that wait for a yes, whichever page they came from. */
async function renderWaiting(shownAbove) {
  const all = await waitingLessons().catch(() => []);
  const list = all.filter((s) => s.job_id !== shownAbove);
  $("waiting").hidden = !list.length;
  if (!list.length) return;
  const sum = (k) => list.reduce((n, s) => n + s.estimate[k], 0);
  const unknown = list.some((s) => s.estimate.cost === "cost unknown");
  const minutes = Math.max(1, Math.round(sum("secs_high") / 60));
  const total = { cost: unknown ? "cost unknown" : `about $${sum("low").toFixed(2)}–$${sum("high").toFixed(2)}`,
    careful: list.some((s) => s.estimate.careful) };
  $("waiting").innerHTML = `<h2>Ready to make</h2><ul class="list">` + list.map((s, i) => `<li>
      <span class="ellipsis" title="${esc(s.estimate.lines.join("\n"))}">${esc(s.title)}<br>
        <span class="muted">${esc(s.estimate.cost)} · ${esc(s.estimate.time)}</span></span>
      <button data-i="${i}">Make notes</button></li>`).join("") + `</ul>`
    + (list.length > 1 ? `<div class="row" style="margin-top:8px"><button class="primary" data-i="all">Make all (${list.length})</button>
        <span class="muted">${esc(total.cost)} · up to ${minutes} min</span></div>` : "");
  $("waiting").onclick = async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const picked = b.dataset.i === "all" ? list : [list[b.dataset.i]];
    if (!sure(b, b.dataset.i === "all" ? total : picked[0].estimate)) return;
    b.disabled = true;
    for (const s of picked) await approve(s.job_id, s.estimate.id).catch(() => {});
    render();
  };
}

async function renderRecent() {
  const list = await api("/sessions").catch(() => []);
  const items = list.filter((s) => s.state !== "waiting").slice(0, 6);
  if (!items.length) {
    $("recent").innerHTML = `<li class="muted">None yet</li>`;
    return [];
  }
  $("recent").innerHTML = items.map((s, i) => `<li>
      <span class="ellipsis" title="${esc(s.title)}">${esc(s.title)}<br>
        <span class="muted">${esc(s.course || "")}${s.course ? " · " : ""}${esc(STATES[s.state] || s.state)}</span></span>
      ${s.notes_url ? `<button class="ghost" data-i="${i}">Open</button>` : ""}</li>`).join("");
  $("recent").onclick = async (e) => {
    const i = e.target.closest("button")?.dataset.i;
    if (i !== undefined) chrome.tabs.create({ url: await notesLink(items[i]) });
  };
  return items;
}

render();
