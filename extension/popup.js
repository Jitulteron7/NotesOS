import { api, baseUrl, checkServer, getSettings, notesLink, settings } from "./api.js";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const STATES = { capturing: "Capturing", working: "Making notes…", done: "Notes ready", error: "Failed" };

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
    renderRecent();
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
      lines.push(`<div class="muted" title="Claude list price; Vertex AI bills separately">Claude cost so far: $${status.cost_usd.toFixed(2)}</div>`);
    }
  }
  if (st.problem) lines.push(`<div style="color:var(--red)">${esc(st.problem)}</div>`);

  const buttons = [];
  const remake = !st.capturing && (status?.state === "done" || status?.state === "error");
  if (!st.capturing) buttons.push(`<button ${remake && status.state === "done" ? "" : `class="primary" `}data-a="start" ${serverOk ? "" : "disabled"}>${st.jobId ? "Capture again" : "Start"}</button>`);
  if (st.capturing) {
    buttons.push(`<button data-a="pause">${st.paused ? "Resume" : "Pause"}</button>`);
    buttons.push(`<button class="primary" data-a="finish">Make notes now</button>`);
  }
  if (status?.notes_url) buttons.push(`<button data-a="open">Open notes</button>`);
  if (!st.capturing && (status?.state === "done" || status?.state === "error")) {
    buttons.push(`<button ${status.state === "done" ? `class="primary" ` : ""}data-a="remake" ${serverOk ? "" : "disabled"} title="Make this lesson's notes again with your current note settings">Remake notes</button>`);
  }
  if (status?.course_url) buttons.push(`<button data-a="course" title="All finished lessons of this course in one book">Course book</button>`);
  if (status?.course_url) buttons.push(status.course_refreshing
    ? `<button disabled>Refreshing summary…</button>`
    : `<button data-a="refresh" title="Rewrite the course summary, glossary and questions to cover every finished lesson (one Claude call)">Refresh course summary</button>`);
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
      await api(`/sessions/${st.jobId}/finish?redo=true`, { method: "POST" }).catch(() => {});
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

async function renderRecent() {
  const list = await api("/sessions").catch(() => []);
  const items = list.slice(0, 6);
  if (!items.length) {
    $("recent").innerHTML = `<li class="muted">None yet</li>`;
    return;
  }
  $("recent").innerHTML = items.map((s, i) => `<li>
      <span class="ellipsis" title="${esc(s.title)}">${esc(s.title)}<br>
        <span class="muted">${esc(s.course || "")}${s.course ? " · " : ""}${esc(STATES[s.state] || s.state)}</span></span>
      ${s.notes_url ? `<button class="ghost" data-i="${i}">Open</button>` : ""}</li>`).join("");
  $("recent").onclick = async (e) => {
    const i = e.target.closest("button")?.dataset.i;
    if (i !== undefined) chrome.tabs.create({ url: await notesLink(items[i]) });
  };
}

render();
