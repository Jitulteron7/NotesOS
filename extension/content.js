// Runs in every page. Notices when a lesson-like video plays, asks whether to make notes,
// and while capturing: asks for a screenshot whenever the picture changes (or every few
// video-seconds where it can't read the video's pixels) and collects captions.
// Screenshots are taken by the service worker (background.js); this decides when.

(() => {
  if (window.top !== window || window.__notesosLoaded) return;
  window.__notesosLoaded = true;

  const MIN_W = 400;
  const MIN_H = 225;
  const MIN_DURATION = 120; // seconds; shorter videos are previews, ads, intros
  const MIN_DURATION_COURSE = 30; // on a known course site's lesson page, short lessons are real (Coursera has many)
  const AUDIO_AFTER_S = 8; // seconds of capturing playback with no captions before recording the tab's sound
  const AUDIO_PIECE_MS = 60_000; // upload the recording in pieces this long, so little is lost if the tab closes
  const MIN_WATCHED_TO_FINISH = 0.8; // leaving a lesson makes notes if this much was captured
  const CARD_TIMEOUT_MS = 15000;
  const CAPTION_FLUSH_MS = 8000;
  const VIDEO_SCAN_MS = 2000;
  const GRAB_MAX_W = 1920; // screenshots taken from the video itself are at most this wide

  // Screenshots on change. notesos/scenes.py has the same rules for downloaded videos: keep them in step.
  const SCENE_TICK_MS = 250;
  const SAMPLE_S = 0.5; // video seconds between thumbnails
  const THUMB_W = 64;
  const THUMB_H = 36;
  const PIX = 20; // brightness difference (of 255) that counts as a changed pixel
  const STILL_PIX = 8; // ...and the most a pixel may vary to count as still
  const NEW_SHARE = 0.01; // share of the thumbnail that is new and still: enough for a screenshot
  const MIN_GAP_S = 1.5; // video seconds between two screenshots taken on change
  const JUMP_S = 3; // a bigger step between samples is a seek: start a new span of the timeline
  const SPAN_SEND_MS = 10000; // send the growing timeline this often
  const HEAT_DECAY = 0.95; // per sample: how quickly a pixel's recent local movement is forgotten
  const BUSY = 2.0; // a pixel that started moving this often lately is busy (a webcam box, a talking head)
  const SPREAD = 2; // ...and so are the pixels this close to it

  // ---------- Course sites ----------
  // Course and lesson names come from the URL first (stable), then from the page where that's nicer.
  // Unknown sites still work: title from the page, no course.

  const unslug = (slug, titleCase) => {
    const words = decodeURIComponent(slug).replace(/[-_]+/g, " ").trim();
    if (!words) return null;
    return titleCase ? words.replace(/\b\w/g, (c) => c.toUpperCase()) : words[0].toUpperCase() + words.slice(1);
  };
  const textOf = (sel) => {
    const t = document.querySelector(sel)?.textContent?.replace(/\s+/g, " ").trim();
    return t && t.length <= 200 ? t : null;
  };
  // The lesson's address without the parts that change while you watch: the hash, and position or
  // tracking parameters (Udemy adds ?start=30 to resume). Same lesson -> same job, no false "new lesson".
  const NOISE = /^(start|t|time|autoplay|utm_.*|fbclid|gclid)$/i;
  const lessonUrl = (href = location.href) => {
    const u = new URL(href);
    u.hash = "";
    for (const k of [...u.searchParams.keys()]) if (NOISE.test(k)) u.searchParams.delete(k);
    return u.href;
  };
  const pathMatch = (re) => location.pathname.match(re)?.[1] || null;

  const SITES = [
    {
      name: "Udemy", // /course/<course>/learn/lecture/<id>
      match: (h) => /(^|\.)udemy\.com$/.test(h),
      course: () => textOf('[data-purpose="course-header-title"]') || unslug(pathMatch(/\/course\/([^/]+)/) || "", true),
      title: () =>
        textOf('[data-purpose="curriculum-item-viewer-title"]') ||
        textOf('[aria-current="true"] [data-purpose="item-title"]') ||
        textOf('[class*="is-current"] [data-purpose="item-title"]') ||
        (pathMatch(/\/lecture\/(\d+)/) ? `Lecture ${pathMatch(/\/lecture\/(\d+)/)}` : null),
    },
    {
      name: "Coursera", // /learn/<course>/lecture/<id>/<lesson>
      match: (h) => /(^|\.)coursera\.org$/.test(h),
      // The lesson page links back to the course home with the course's real name.
      course: () => {
        const slug = pathMatch(/\/learn\/([^/]+)/);
        if (!slug) return null;
        const a = [...document.querySelectorAll(`a[href*="/learn/${CSS.escape(slug)}/home"]`)]
          .map((e) => e.textContent.replace(/\s+/g, " ").trim())
          .find((t) => t && t.length <= 200);
        return a || unslug(slug, true);
      },
      title: () => unslug(pathMatch(/\/lecture\/[^/]+\/([^/?#]+)/) || "") || textOf("main h1"),
    },
    {
      name: "DeepLearning.AI", // learn.deeplearning.ai/courses/<course>/lesson/<id>/<lesson>
      match: (h) => /(^|\.)deeplearning\.ai$/.test(h),
      // The tab title is the course name ("ChatGPT Prompt Engineering for Developers - DeepLearning.AI").
      course: () =>
        document.title.match(/^(.+?)\s*[-|–—]\s*DeepLearning\.AI\s*$/i)?.[1] ||
        unslug(pathMatch(/\/courses\/([^/]+)/) || "", true),
      title: () => unslug(pathMatch(/\/lesson\/[^/]+\/([^/?#]+)/) || "") || textOf("main h1"),
    },
  ];

  const fresh = () => ({
    url: location.href,
    video: null,
    prompted: false, // asked (or decided) for this lesson already
    jobId: null,
    capturing: false,
    paused: false,
    blocked: false, // player gives black screenshots
    interval: 4,
    lastSlot: null,
    inflight: false,
    watched: new Set(), // frame slots played while capturing
    sentCues: new Set(),
    trackFileSent: null, // <track> file handed to the service worker
    grab: null, // "video" (frames read from the <video>) | "tab" (screenshots of the tab) | null (not tried)
    scene: null, // { on, change, backup }: capture on change, settings from the server
    watch: null, // change detection state, see sceneTick
    ytCaptionsAsked: false, // switched YouTube's CC on once so its player fetches the caption file
    pendingCues: [],
    lastCaptionFlush: 0,
    captionSource: null,
    noCaptionPlay: 0, // seconds played while capturing with no captions found
    audio: null, // the piece being recorded: { t, rate, started }
    audioUsed: false, // some of this lesson's sound was recorded
    audioProblem: null,
    audioMode: null, // "page" (video.captureStream) or "tab" (tabCapture, after a toolbar click)
    serverProblem: null,
  });
  let s = fresh();

  // ---------- Messaging ----------

  // After the extension is reloaded or updated, scripts already running in open tabs are cut off:
  // every chrome.* call throws "Extension context invalidated". Notice that and go quiet.
  const alive = () => {
    try {
      return !!chrome.runtime?.id;
    } catch {
      return false;
    }
  };
  let retired = false;
  let tickTimer = null;
  let sceneTimer = null;

  function retire() {
    if (retired) return;
    retired = true;
    clearInterval(tickTimer);
    clearInterval(sceneTimer);
    stopAudio(s, { discard: true }).catch(() => {});
    if (s.capturing) {
      s.capturing = false;
      showPill("The extension was updated. Reload this page to keep making notes.");
    } else {
      removeUi();
    }
  }

  async function send(msg) {
    try {
      const r = await chrome.runtime.sendMessage(msg);
      return r || { error: "No answer from the extension" };
    } catch (e) {
      if (!alive()) retire();
      return { error: "The extension was updated. Reload this page.", kind: "orphaned" };
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type === "popup:state") {
      // Opening the popup lets Chrome record this tab's sound: try again if that was the problem.
      if (s.audioProblem && /toolbar/.test(s.audioProblem)) {
        s.audioProblem = null;
        if (s.capturing) showPill();
      }
      const v = s.video || findMainVideo();
      reply({
        hasVideo: !!v,
        title: lessonInfo().title,
        capturing: s.capturing,
        paused: s.paused,
        blocked: s.blocked,
        jobId: s.jobId,
        captionSource: s.captionSource,
        audioUsed: s.audioUsed,
        problem: s.serverProblem,
      });
    } else if (msg.type === "popup:start") {
      s.video = s.video || findMainVideo();
      hideCard();
      start().then(() => reply({ ok: s.capturing, error: s.serverProblem }));
      return true;
    } else if (msg.type === "popup:pause") {
      setPaused(!s.paused);
      reply({ paused: s.paused });
    } else if (msg.type === "popup:finish") {
      finish("manual").then(() => reply({ ok: true }));
      return true;
    } else if (msg.type === "captionsFound") {
      // The service worker read a caption file this page's player loaded.
      if (msg.jobId === s.jobId && !s.captionSource) {
        s.captionSource = "file";
        if (s.capturing) showPill();
      }
    } else if (msg.type === "fetchText") {
      // Fetch as the page does (same cookies and origin as the player), for caption files.
      fetch(msg.url, { credentials: "include" })
        .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((text) => reply({ text: text.slice(0, 3_000_000) }), (e) => reply({ error: e.message }));
      return true;
    }
  });

  // ---------- Finding the lesson video ----------

  function looksLikeLesson(v) {
    const r = v.getBoundingClientRect();
    const big = (r.width >= MIN_W && r.height >= MIN_H) || !!document.fullscreenElement;
    const d = v.duration;
    const min = SITES.some((a) => a.match(location.hostname.replace(/^www\./, ""))) ? MIN_DURATION_COURSE : MIN_DURATION;
    const long = !Number.isFinite(d) || d >= min; // NaN/Infinity: unknown or a stream
    const preview = v.muted && (v.autoplay || v.loop);
    return big && long && !preview;
  }

  /** Every <video>, including ones inside players' shadow DOM (e.g. <mux-player>) and same-origin iframes. */
  function allVideos(root = document, out = []) {
    out.push(...root.querySelectorAll("video"));
    for (const el of root.querySelectorAll("*")) {
      if (el.shadowRoot) allVideos(el.shadowRoot, out);
      if (el.tagName === "IFRAME") {
        try {
          if (el.contentDocument) allVideos(el.contentDocument, out);
        } catch {
          // cross-origin iframe: not reachable from here
        }
      }
    }
    return out;
  }

  function findMainVideo() {
    const vids = allVideos().filter(looksLikeLesson);
    vids.sort((a, b) => area(b) - area(a));
    return vids.find((v) => !v.paused) || vids[0] || null;
  }

  const area = (el) => {
    const r = el.getBoundingClientRect();
    return r.width * r.height;
  };

  function lessonInfo() {
    const host = location.hostname.replace(/^www\./, "");
    const adapter = SITES.find((a) => a.match(host));
    const site = adapter?.name || host;
    let title = null;
    let course = null;
    try {
      title = adapter?.title() || null;
      course = adapter?.course() || null;
    } catch {
      // a site changed its pages; fall back to the generic title
    }
    if (!title) {
      const og = document.querySelector('meta[property="og:title"]')?.content;
      title = (og || document.title || "Untitled lesson").trim();
      // "Lesson name | Coursera" -> "Lesson name"; "Video - YouTube" on youtube.com -> "Video"
      const names = [site, site.split(".")[0]].map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
      title = title.replace(new RegExp(`\\s*[|\\-–—]\\s*(${names})\\s*$`, "i"), "");
    }
    const d = s.video?.duration;
    return {
      url: lessonUrl(),
      title: title.slice(0, 300) || "Untitled lesson",
      site,
      course: course ? course.slice(0, 300) : null,
      duration: Number.isFinite(d) ? d : null,
    };
  }

  // ---------- When a video plays ----------

  // Media events don't bubble or leave shadow DOM, so listen on each video directly.
  const hooked = new WeakSet();
  let lastScan = 0;

  function hookVideos() {
    lastScan = Date.now();
    for (const v of allVideos()) {
      if (hooked.has(v)) continue;
      hooked.add(v);
      v.addEventListener("play", () => onPlay(v));
      v.addEventListener("ended", () => {
        if (s.capturing && v === s.video) finish("ended");
      });
      // A recorded piece must be one continuous stretch of playing at one speed: end it at once
      // when that stops being true (the next tick starts a new piece if needed).
      for (const ev of ["pause", "seeking", "ratechange", "waiting"]) {
        v.addEventListener(ev, () => {
          if (s.audio && v === s.video) stopAudio();
        });
      }
      if (!v.paused && !s.prompted && !s.capturing) onPlay(v); // started before we saw it
    }
  }
  hookVideos();

  async function onPlay(v) {
    if (!alive()) return retire();
    if (v?.tagName !== "VIDEO") return; // not instanceof: videos in iframes come from another window
    if (s.capturing) {
      if (v !== s.video && looksLikeLesson(v)) s.video = v; // player swapped its element
      return;
    }
    if (s.prompted || !looksLikeLesson(v)) return;
    s.prompted = true;
    s.video = v;

    const pref = await sitePref();
    if (pref === "never") return;
    if (pref === "always" || (await send({ type: "continuing" })).continuing) {
      await start();
      if (s.capturing) toast("Recording notes for this lesson");
      return;
    }
    showCard();
  }

  async function sitePref() {
    try {
      const { sitePrefs = {} } = await chrome.storage.sync.get("sitePrefs");
      return sitePrefs[location.hostname] || null;
    } catch {
      if (!alive()) retire();
      return "never"; // cut off from the extension: don't offer anything
    }
  }

  async function setSitePref(value) {
    try {
      const { sitePrefs = {} } = await chrome.storage.sync.get("sitePrefs");
      sitePrefs[location.hostname] = value;
      await chrome.storage.sync.set({ sitePrefs });
    } catch {
      if (!alive()) retire();
    }
  }

  // ---------- Capturing ----------

  async function start() {
    const r = await send({ type: "start", lesson: lessonInfo() });
    if (r.error) {
      s.serverProblem = r.error;
      showCard(r.error);
      return;
    }
    s.serverProblem = null;
    s.jobId = r.status.job_id;
    s.interval = r.status.frame_interval || 4;
    s.scene = r.status.scene || null;
    s.watch = newWatch();
    s.capturing = true;
    s.paused = false;
    s.blocked = false;
    s.lastSlot = null;
    showPill();
    flushCaptions();
  }

  function setPaused(paused) {
    if (!s.capturing) return;
    s.paused = paused;
    send({ type: "paused", paused });
    showPill();
  }

  async function stop() {
    stopAudio(s, { discard: true });
    s.capturing = false;
    s.paused = false;
    await send({ type: "stop" });
    dismiss();
    toast("Stopped. No notes were made for this lesson.");
  }

  tickTimer = setInterval(tick, 1000);
  sceneTimer = setInterval(sceneTick, SCENE_TICK_MS);

  function tick() {
    if (!alive()) return retire();
    if (lessonUrl() !== lessonUrl(s.url)) {
      onLessonChange();
      return;
    }
    if ((!s.capturing || !s.video?.isConnected) && Date.now() - lastScan > VIDEO_SCAN_MS) hookVideos();
    if (!s.capturing || s.paused) return;
    if (youTubeAd()) {
      if (s.audio) stopAudio(); // an ad in the lesson's player: no screenshots, sound or caption requests
      return;
    }
    let v = s.video;
    if (!v || !v.isConnected) {
      v = s.video = findMainVideo();
      if (!v) return;
    }
    // Captions load a moment after the track is switched on; look every second until they appear.
    if (Date.now() - s.lastCaptionFlush > CAPTION_FLUSH_MS || !s.captionSource) flushCaptions();
    if (!s.captionSource && !s.ytCaptionsAsked) askYouTubeForCaptions(s);
    audioTick(v);
    if (v.paused || v.ended || v.seeking || v.readyState < 2) return;

    const slot = Math.floor(v.currentTime / s.interval);
    s.watched.add(slot);
    if (changeMode()) return; // sceneTick takes the screenshots
    if (s.blocked || s.inflight || slot === s.lastSlot || document.visibilityState !== "visible") return;
    captureFrame(v, slot);
  }

  // Screenshots come from the video itself when the page may read its pixels: the video's own
  // resolution, however small the player is, with nothing drawn on top (controls, captions, this
  // extension's bar). Otherwise (DRM, or video from another site that doesn't allow it) the service
  // worker screenshots the tab and crops it to the player, as before.
  async function captureFrame(v, slot, scene = false) {
    const rect = shownRect(v);
    if (!rect) return null;
    s.inflight = true;
    const st = s;
    const t = v.currentTime;
    const where = { type: "frame", jobId: s.jobId, t, rect, viewport: { width: window.innerWidth, height: window.innerHeight } };
    let r = null;
    if (st.grab !== "tab") {
      const image = await grabFrame(v);
      if (image) {
        r = await send({ ...where, image, scene });
        st.grab = "video";
      } else {
        st.grab = "tab"; // the page can't read this video's pixels
      }
    }
    if (!r || r.fallback) {
      // r.fallback: the video's pixels came out black. Either the picture really is black, or the
      // player hides its pixels from pages (DRM); a tab screenshot tells which.
      r = await screenshotTab(where);
      if (st.grab === "video" && r.skipped !== "black") st.grab = "tab";
    }
    s.inflight = false;

    if ((r.ok || r.queued) && slot !== null) s.lastSlot = slot;
    if (r.blocked) {
      s.blocked = true;
      showPill();
    }
    const problem = r.error || null;
    if (problem !== s.serverProblem) {
      s.serverProblem = problem;
      showPill();
    }
    return r;
  }

  // ---------- Screenshots on change ----------
  // Every half second of video, shrink the picture to a 64×36 grey thumbnail and compare it with the
  // one before. Take a screenshot when part of the picture is new compared with the last screenshot
  // and has stayed still for a second, while the picture as a whole is settled (no change for two
  // samples in a row: not mid-fade or mid-scroll). Pixels that keep starting to move (a webcam box, a talking head) are busy and don't
  // count; a slide change or fade is one burst and doesn't make pixels busy. At least one
  // screenshot every `backup` seconds whatever happens. Big changes go into a timeline sent to the
  // server, so the notes know when each picture appeared and was replaced.

  const changeMode = () => !!s.scene?.on && s.grab !== "tab";
  const round2 = (x) => Math.round(x * 100) / 100;

  function newWatch() {
    return { prev: null, prevT: null, recent: null, calm: false, heat: null, shot: null, since: MIN_GAP_S, span: null, sentAt: 0, done: [] };
  }

  function sceneTick() {
    if (retired) return;
    const st = s;
    const w = st.watch;
    if (!w) return;
    const v = st.video;
    if (!st.capturing || st.paused || !changeMode() || st.blocked || !v?.isConnected || v.paused || v.ended ||
        v.seeking || v.readyState < 2 || document.visibilityState !== "visible" || youTubeAd()) {
      if (w.span) endSpan(st);
      return;
    }
    const t = v.currentTime;
    if (w.prevT !== null && t >= w.prevT && t - w.prevT < SAMPLE_S * 0.9) return; // wait for half a second of video
    let cur;
    try {
      cur = thumbnail(v);
    } catch {
      st.grab = "tab"; // the page may not read this video's pixels: back to a screenshot every few seconds
      endSpan(st);
      return;
    }
    if (!cur) return;
    if (w.prevT !== null && !(t - w.prevT >= 0 && t - w.prevT <= JUMP_S)) endSpan(st); // seek or skipped part
    if (!w.span) w.span = { id: spanId(), start: round2(t), end: round2(t), changes: [] };
    w.span.end = round2(t);
    if (Date.now() - w.sentAt > SPAN_SEND_MS) sendSpans(st, [w.span]);
    if (!w.prev) {
      w.prev = cur;
      w.prevT = t;
      return;
    }

    const n = cur.length;
    const changed = new Uint8Array(n);
    const stirred = new Uint8Array(n); // not still
    let moved = 0;
    for (let i = 0; i < n; i++) {
      const step = Math.abs(cur[i] - w.prev[i]);
      if (step > STILL_PIX) stirred[i] = 1;
      if (step > PIX) {
        changed[i] = 1;
        moved++;
      }
    }
    moved /= n;
    if (moved > st.scene.change) w.span.changes.push(round2((t + w.prevT) / 2));
    w.since += t - w.prevT;
    const calm = moved <= st.scene.change;
    const settled = calm && w.calm;
    w.calm = calm;
    w.heat ||= new Float32Array(n);
    for (let i = 0; i < n; i++) w.heat[i] = w.heat[i] * HEAT_DECAY + (changed[i] && !w.recent?.[i] ? 1 : 0);
    const hadRecent = !!w.recent;
    let newShare = 0;
    if (!w.shot) {
      newShare = 1;
    } else if (hadRecent) {
      const busy = spread(w.heat);
      for (let i = 0; i < n; i++) {
        if (!stirred[i] && !w.recent[i] && busy[i] < BUSY && Math.abs(cur[i] - w.shot[i]) > PIX) newShare++;
      }
      newShare /= n;
    }
    w.recent = stirred;
    w.prev = cur;
    w.prevT = t;
    const onChange = settled && hadRecent && newShare > NEW_SHARE && w.since >= MIN_GAP_S;
    if (st.inflight || !(onChange || w.since >= st.scene.backup)) return;
    shootOnChange(v, st, cur);
  }

  async function shootOnChange(v, st, thumb) {
    const r = await captureFrame(v, null, true);
    const w = st.watch;
    w.shot = thumb;
    // Saved: count from here. Not saved (black picture, server problem): try again in a few seconds, like the timer.
    w.since = r && (r.ok || r.queued) ? 0 : Math.max(0, st.scene.backup - st.interval);
  }

  /** Each pixel of the thumbnail takes the highest value within SPREAD pixels of it. */
  function spread(h) {
    const across = new Float32Array(h.length);
    const out = new Float32Array(h.length);
    const clamp = (v, hi) => (v < 0 ? 0 : v > hi ? hi : v);
    for (let y = 0; y < THUMB_H; y++) {
      for (let x = 0; x < THUMB_W; x++) {
        let m = 0;
        for (let d = -SPREAD; d <= SPREAD; d++) m = Math.max(m, h[y * THUMB_W + clamp(x + d, THUMB_W - 1)]);
        across[y * THUMB_W + x] = m;
      }
    }
    for (let y = 0; y < THUMB_H; y++) {
      for (let x = 0; x < THUMB_W; x++) {
        let m = 0;
        for (let d = -SPREAD; d <= SPREAD; d++) m = Math.max(m, across[clamp(y + d, THUMB_H - 1) * THUMB_W + x]);
        out[y * THUMB_W + x] = m;
      }
    }
    return out;
  }

  let thumbCanvas = null;
  /** A 64×36 grey thumbnail of the current frame; null if there's no picture yet. Throws if the page
   * may not read this video's pixels. */
  function thumbnail(v) {
    if (!v.videoWidth || !v.videoHeight) return null;
    thumbCanvas ||= new OffscreenCanvas(THUMB_W, THUMB_H);
    const ctx = thumbCanvas.getContext("2d", { willReadFrequently: true });
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(v, 0, 0, THUMB_W, THUMB_H);
    const px = ctx.getImageData(0, 0, THUMB_W, THUMB_H).data;
    const out = new Uint8Array(THUMB_W * THUMB_H);
    for (let i = 0, j = 0; j < out.length; i += 4, j++) out[j] = (px[i] * 299 + px[i + 1] * 587 + px[i + 2] * 114) / 1000;
    return out;
  }

  const spanId = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36);

  /** Close the current stretch of playing; the next sample starts a new one. */
  function endSpan(st = s) {
    const w = st.watch;
    if (!w) return Promise.resolve();
    let sent = Promise.resolve();
    if (w.span && w.span.end > w.span.start) {
      w.done.push(w.span);
      sent = sendSpans(st, [w.span]);
    }
    w.span = null;
    w.prev = null;
    w.prevT = null;
    w.recent = null;
    w.calm = false;
    w.heat = null;
    return sent;
  }

  function sendSpans(st, spans) {
    st.watch.sentAt = Date.now();
    const copy = spans.map((sp) => ({ ...sp, changes: [...sp.changes] }));
    return send({ type: "scenes", jobId: st.jobId, spans: copy });
  }

  /** Before making notes: the whole timeline again, in case a piece was lost while the server was away. */
  async function sendTimeline(st) {
    if (!st.watch) return;
    await endSpan(st);
    const all = st.watch.done;
    for (let i = 0; i < all.length; i += 100) await sendSpans(st, all.slice(i, i + 100));
  }

  async function screenshotTab(where) {
    const hide = overlaps(where.rect);
    if (hide) {
      setUiVisible(false);
      await nextPaint();
    }
    const r = await send(where);
    if (hide) setUiVisible(true);
    return r;
  }

  /** The current video frame as a JPEG data URL, or null if the page may not read its pixels. */
  async function grabFrame(v) {
    if (!v.videoWidth || !v.videoHeight) return null;
    const w = Math.min(v.videoWidth, GRAB_MAX_W);
    const h = Math.round((v.videoHeight * w) / v.videoWidth);
    try {
      const canvas = new OffscreenCanvas(w, h);
      canvas.getContext("2d").drawImage(v, 0, 0, w, h);
      const blob = await canvas.convertToBlob({ type: "image/jpeg", quality: 0.92 }); // throws if tainted
      return await new Promise((resolve) => {
        const fr = new FileReader();
        fr.onload = () => resolve(String(fr.result));
        fr.onerror = () => resolve(null);
        fr.readAsDataURL(blob);
      });
    } catch {
      return null; // cross-origin video without permission: the canvas is "tainted"
    }
  }

  /** Where a video inside (same-origin) iframes sits in the top page. */
  function frameOffset(v) {
    let x = 0;
    let y = 0;
    let win = v.ownerDocument.defaultView;
    while (win && win !== window && win.frameElement) {
      const fe = win.frameElement;
      const r = fe.getBoundingClientRect();
      x += r.left + fe.clientLeft;
      y += r.top + fe.clientTop;
      win = win.parent;
    }
    return { x, y };
  }

  /** The part of the page showing the picture: the element minus letterboxing, clipped to the window. */
  function shownRect(v) {
    const r = v.getBoundingClientRect();
    const off = frameOffset(v);
    let { left: x, top: y, width: w, height: h } = r;
    x += off.x;
    y += off.y;
    const fit = getComputedStyle(v).objectFit || "contain";
    if (v.videoWidth && v.videoHeight && (fit === "contain" || fit === "scale-down")) {
      const scale = Math.min(w / v.videoWidth, h / v.videoHeight);
      const cw = v.videoWidth * scale;
      const ch = v.videoHeight * scale;
      x += (w - cw) / 2;
      y += (h - ch) / 2;
      w = cw;
      h = ch;
    }
    const x2 = Math.min(x + w, window.innerWidth);
    const y2 = Math.min(y + h, window.innerHeight);
    x = Math.max(0, x);
    y = Math.max(0, y);
    const visible = Math.max(0, x2 - x) * Math.max(0, y2 - y);
    if (visible < 0.6 * w * h) return null; // mostly scrolled out of view
    return { x, y, width: x2 - x, height: y2 - y };
  }

  const nextPaint = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));

  // ---------- Captions ----------

  function captionTrack(v) {
    const tracks = [...v.textTracks].filter(
      (t) => (t.kind === "subtitles" || t.kind === "captions") && !/chapter/i.test(t.label || ""));
    return (
      tracks.find((t) => t.mode === "showing") ||
      tracks.find((t) => (t.language || "").toLowerCase().startsWith("en")) ||
      tracks[0] ||
      null
    );
  }

  function scanCaptions(st = s) {
    const v = st.video;
    if (!v) return;
    const track = captionTrack(v);
    if (!track) return;
    sendTrackFile(v, track, st);
    if (track.mode === "disabled") track.mode = "hidden"; // load the cues without showing subtitles
    if (!track.cues || !track.cues.length) return;
    if (chapterLike(track.cues)) return; // section titles in a subtitles track: not a transcript
    st.captionSource = "player";
    for (const cue of track.cues) {
      const text = (cue.text || "").replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
      const key = `${cue.startTime.toFixed(2)}|${text}`;
      if (!text || st.sentCues.has(key)) continue;
      st.sentCues.add(key);
      st.pendingCues.push({ start: cue.startTime, end: cue.endTime, text });
    }
  }

  // Same rule as captions.js looksLikeChapters (content scripts can't import modules).
  function chapterLike(cues) {
    let seconds = 0;
    let words = 0;
    for (const c of cues) {
      seconds += Math.max(0, c.endTime - c.startTime);
      words += (c.text || "").split(/\s+/).filter(Boolean).length;
    }
    return seconds >= 20 && words / seconds < 0.6;
  }

  // Some players (DeepLearning.AI's) switch tracks straight back off and only load subtitles when
  // the viewer turns CC on, and their <track> points at an HLS playlist. So also hand the track's
  // file to the service worker, which reads the whole thing (playlists included) without the player.
  function sendTrackFile(v, track, st) {
    const els = [...v.querySelectorAll("track[src]")].filter((e) => e.kind === "subtitles" || e.kind === "captions");
    const el =
      els.find((e) => e.track === track) ||
      els.find((e) => track.language && e.srclang === track.language) ||
      els.find((e) => (e.srclang || "").toLowerCase().startsWith("en"));
    if (!el || !st.jobId || st.trackFileSent === el.src) return;
    st.trackFileSent = el.src;
    send({ type: "captionUrl", url: el.src });
  }

  // `st` is passed explicitly where a lesson's state must outlive moving to the next lesson.
  async function flushCaptions(st = s) {
    st.lastCaptionFlush = Date.now();
    const hadSource = st.captionSource;
    scanCaptions(st);
    if (st === s && s.capturing && st.captionSource !== hadSource) showPill(); // "captions found"
    if (!st.pendingCues.length || !st.jobId) return;
    const batch = st.pendingCues.splice(0, 2000);
    const r = await send({ type: "captions", jobId: st.jobId, segments: batch });
    if (r.error) st.pendingCues.unshift(...batch); // try again next time
  }

  // ---------- YouTube captions ----------
  // YouTube's player draws captions itself and only downloads them when CC is on. Switch CC on for a
  // moment so it fetches the caption file (the service worker reads all of it), then switch it back.
  // If CC was already on, the file was fetched already.

  const youTubeAd = () => !!document.querySelector("#movie_player.ad-showing");

  async function askYouTubeForCaptions(st) {
    if (!/(^|\.)youtube\.com$/.test(location.hostname)) return;
    const btn = document.querySelector("#movie_player .ytp-subtitles-button");
    if (!btn) return; // player not ready yet: try on the next tick
    st.ytCaptionsAsked = true;
    const unavailable = btn.getAttribute("aria-disabled") === "true" || getComputedStyle(btn).display === "none";
    if (unavailable || btn.getAttribute("aria-pressed") === "true") return;
    btn.click();
    for (let i = 0; i < 24 && !st.captionSource && st === s; i++) await new Promise((r) => setTimeout(r, 250));
    if (btn.isConnected && btn.getAttribute("aria-pressed") === "true") btn.click();
  }

  // ---------- Tab audio, when there are no captions ----------
  // Some lessons have no captions at all. Then the service worker records this tab's sound (never
  // the microphone) and the server transcribes it with Whisper. Each piece is one continuous stretch
  // of playing, sent with the video time it starts at, so pausing, seeking and speed changes still
  // give correct times. Chrome shows its own "sharing this tab" marker while recording.

  function audioTick(v) {
    if (s.captionSource) {
      if (s.audio) stopAudio(); // captions turned up after all; they win
      return;
    }
    const playing = !v.paused && !v.ended && !v.seeking && v.readyState >= 3;
    if (playing) s.noCaptionPlay += 1;
    const want = s.capturing && !s.paused && playing && s.noCaptionPlay >= AUDIO_AFTER_S && !s.audioProblem;
    if (s.audio && (!want || Date.now() - s.audio.started > AUDIO_PIECE_MS)) stopAudio();
    else if (want && !s.audio) startAudio(v);
  }

  // First choice: record the video element's own sound in the page (no click needed, no "sharing"
  // banner). Players that refuse (DRM, cross-origin media) fall back to recording the whole tab,
  // which Chrome allows once you've clicked the Notes OS toolbar button on this tab.
  async function startAudio(v) {
    const st = s;
    const a = (st.audio = { t: v.currentTime, rate: v.playbackRate, started: Date.now(), rec: null });
    const first = !st.audioUsed;
    st.audioUsed = true;
    if (first) showPill();
    if (st.audioMode !== "tab") {
      try {
        recordInPage(v, a);
        st.audioMode = "page";
        return;
      } catch (e) {
        st.audioMode = "tab";
      }
    }
    const r = await send({ type: "audioStart", jobId: st.jobId, t: a.t, rate: a.rate, sentAt: a.started });
    if (r.error) {
      if (st.audio === a) st.audio = null;
      st.audioProblem = /invoked|activeTab/i.test(r.error)
        ? "click the Notes OS toolbar button once to allow recording this tab's sound"
        : r.error;
      console.warn("Notes OS: couldn't record the tab's sound:", r.error);
      if (st === s && s.capturing) showPill();
    }
  }

  function recordInPage(v, a) {
    const stream = v.captureStream?.();
    const tracks = stream?.getAudioTracks() || [];
    if (!tracks.length) throw new Error("This player gives no sound to record");
    const rec = new MediaRecorder(new MediaStream(tracks), { mimeType: "audio/webm;codecs=opus", audioBitsPerSecond: 48000 });
    a.chunks = [];
    rec.ondataavailable = (e) => e.data.size && a.chunks.push(e.data);
    rec.onstart = () => {
      a.t = v.currentTime; // exactly where the recording begins
      a.rate = v.playbackRate;
    };
    rec.start();
    a.rec = rec;
  }

  async function stopAudio(st = s, { discard = false } = {}) {
    const a = st.audio;
    if (!a) return;
    st.audio = null;
    if (!a.rec) {
      if (!discard) {
        const r = await send({ type: "audioStop" });
        if (r.error && !r.queued) st.audioProblem = r.error;
      }
      return;
    }
    const blob = await new Promise((resolve) => {
      a.rec.onstop = () => resolve(new Blob(a.chunks, { type: "audio/webm" }));
      if (a.rec.state === "inactive") resolve(new Blob(a.chunks, { type: "audio/webm" }));
      else a.rec.stop();
    });
    if (discard || blob.size < 1000 || !st.jobId) return;
    const data = await new Promise((resolve) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result).split(",")[1]);
      fr.readAsDataURL(blob);
    });
    const r = await send({ type: "audioPiece", jobId: st.jobId, t: a.t, rate: a.rate, data });
    if (r.error && !r.queued) st.audioProblem = r.error;
  }

  // ---------- Finishing ----------

  async function finish(reason, st = s) {
    if (!st.jobId) return;
    const jobId = st.jobId;
    st.capturing = false;
    st.paused = false;
    await stopAudio(st); // waits until the last piece is uploaded
    await flushCaptions(st);
    await sendTimeline(st);
    const r = await send({ type: "finish", jobId });
    if (r.error) {
      showPill(`Couldn't make notes: ${r.error}`);
      return;
    }
    if (reason === "left") waitAndAsk(jobId);
    else showWorking(jobId);
  }

  function onLessonChange() {
    const prev = s;
    removeUi();
    s = fresh(); // the next play continues automatically if capture was on in this tab
    if (prev.capturing) {
      const d = prev.video?.duration;
      const watched = prev.watched.size * prev.interval;
      if (Number.isFinite(d) && d > 0 && watched / d >= MIN_WATCHED_TO_FINISH) {
        finish("left", prev);
      } else {
        stopAudio(prev);
        flushCaptions(prev); // keep what was captured; finishing later picks it up
        sendTimeline(prev);
        toast("Left the lesson before most of it was captured; no notes made yet.");
      }
    }
  }

  // The lesson the user just left: ask about it here, next to whatever the new lesson shows.
  async function waitAndAsk(jobId) {
    for (let i = 0; i < 300; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      const r = await send({ type: "status", jobId });
      if (r.error || r.status.state === "preparing") continue;
      if (r.status.state === "waiting") showAsk(jobId, r.status, true);
      return;
    }
  }

  async function showWorking(jobId) {
    showPill("Working out the cost and time…");
    for (let i = 0; i < 1200; i++) {
      await new Promise((r) => setTimeout(r, 2000));
      if (s.jobId !== jobId || s.capturing) return; // moved on
      const r = await send({ type: "status", jobId });
      if (r.error) continue;
      if (r.status.state === "waiting") return showAsk(jobId, r.status);
      if (r.status.state === "done") return showDone(jobId);
      if (r.status.state === "error") return showPill(`Notes failed: ${r.status.error}`);
    }
  }

  // ---------- UI (shadow DOM so the site's CSS can't touch it) ----------

  let host = null;
  let root = null;
  let cardTimer = null;

  function ui() {
    if (host?.isConnected) return root;
    host = document.createElement("notesos-ui");
    host.style.cssText = "all: initial; position: fixed; z-index: 2147483647; top: 16px; right: 16px;";
    root = host.attachShadow({ mode: "open" });
    root.innerHTML = `<style>
      :host { all: initial; }
      .box { font: 13px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #111827;
             background: #fff; border: 1px solid #e5e7eb; border-radius: 12px;
             box-shadow: 0 8px 24px rgba(0,0,0,.18); }
      .card { width: 320px; padding: 14px 14px 12px; }
      .card h1 { all: unset; display: block; font-weight: 600; font-size: 14px; margin-bottom: 2px; }
      .sub { color: #4b5563; font-size: 12px; margin-bottom: 10px; overflow: hidden;
             text-overflow: ellipsis; white-space: nowrap; }
      .err { color: #b91c1c; font-size: 12px; margin: -4px 0 10px; }
      .row { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
      button { all: unset; cursor: pointer; padding: 6px 10px; border-radius: 8px; font-size: 12px;
               font-weight: 500; background: #f3f4f6; color: #111827; }
      button:hover { background: #e5e7eb; }
      button.primary { background: #2563eb; color: #fff; }
      button.primary:hover { background: #1d4ed8; }
      button.link { background: none; padding: 6px 4px; color: #6b7280; }
      button.link:hover { color: #111827; }
      .pill { display: flex; align-items: center; gap: 8px; padding: 6px 8px 6px 12px; border-radius: 999px;
              max-width: 460px; }
      .pill .msg { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .pill button { padding: 4px 8px; }
      .dot { width: 8px; height: 8px; border-radius: 50%; background: #dc2626; flex: none; }
      .dot.off { background: #9ca3af; }
      .dot.ok { background: #16a34a; }
      .toast { padding: 10px 14px; max-width: 320px; margin-top: 8px; }
      .line { font-size: 12px; margin-bottom: 4px; }
      .line.err { margin: 0 0 4px; }
      #ask .card { margin-top: 8px; }
    </style><div id="main"></div><div id="ask"></div><div id="toasts"></div>`;
    (document.fullscreenElement || document.documentElement).appendChild(host);
    return root;
  }

  // Keep the UI visible in fullscreen by moving it into the fullscreen element.
  document.addEventListener("fullscreenchange", () => {
    if (host?.isConnected) (document.fullscreenElement || document.documentElement).appendChild(host);
  });

  function main() {
    return ui().getElementById("main");
  }

  function setUiVisible(on) {
    if (host) host.style.visibility = on ? "visible" : "hidden";
  }

  function overlaps(rect) {
    if (!host?.isConnected) return false;
    const r = host.getBoundingClientRect();
    return r.width > 0 && r.left < rect.x + rect.width && r.right > rect.x && r.top < rect.y + rect.height && r.bottom > rect.y;
  }

  function removeUi() {
    clearTimeout(cardTimer);
    host?.remove();
    host = null;
  }

  // Closing the start card or the bar leaves a question about the previous lesson standing.
  function dismiss() {
    if (!host?.isConnected || !root.getElementById("ask").childElementCount) return removeUi();
    clearTimeout(cardTimer);
    main().innerHTML = "";
  }

  function hideCard() {
    clearTimeout(cardTimer);
    if (host) main().innerHTML = "";
  }

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  function showCard(error) {
    clearTimeout(cardTimer);
    const info = lessonInfo();
    main().innerHTML = `<div class="box card">
      <h1>📝 Make notes from this video?</h1>
      <div class="sub">“${esc(info.title)}” · ${esc(info.site)}</div>
      ${error ? `<div class="err">${esc(error)}</div>` : ""}
      <div class="row">
        <button class="primary" data-a="start">${error ? "Retry" : "Start"}</button>
        <button data-a="always">Always on this site</button>
        <button data-a="later">Not now</button>
        <button class="link" data-a="never">Never on this site</button>
      </div></div>`;
    main().querySelector(".card").addEventListener("click", async (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (!a) return;
      clearTimeout(cardTimer);
      if (a === "start") {
        await start();
      } else if (a === "always") {
        await setSitePref("always");
        await start();
      } else if (a === "later") {
        dismiss();
      } else if (a === "never") {
        await setSitePref("never");
        dismiss();
        toast(`Won't ask on ${location.hostname} again. Change this in the extension's options.`);
      }
    });
    if (!error) cardTimer = setTimeout(dismiss, CARD_TIMEOUT_MS); // ignored = "Not now"
  }

  function showPill(message) {
    clearTimeout(cardTimer);
    let msg = message;
    let dot = s.paused ? "off" : "";
    if (!msg) {
      if (s.serverProblem) {
        msg = s.serverProblem;
        dot = "off";
      } else if (s.blocked) {
        msg = "Screenshots are blocked by this player · notes from captions only";
      } else {
        msg = s.paused ? "Notes paused" : "Recording notes";
        if (s.captionSource) msg += " · captions found";
        else if (s.audioProblem && /toolbar/.test(s.audioProblem)) msg += ` · no captions: ${s.audioProblem}`;
        else if (s.audioProblem) msg += " · no captions, and the sound couldn't be recorded";
        else if (s.audioUsed) msg += " · no captions · recording the sound";
        else msg += " · no captions yet";
      }
    }
    const capturingButtons = s.capturing
      ? `<button data-a="pause">${s.paused ? "Resume" : "Pause"}</button>
         <button class="primary" data-a="finish">Make notes now</button>
         <button class="link" data-a="stop" title="Stop without making notes">✕</button>`
      : `<button class="link" data-a="close" title="Close">✕</button>`;
    main().innerHTML = `<div class="box pill"><span class="dot ${s.capturing ? dot : "off"}"></span>
      <span class="msg" title="${esc(msg)}">${esc(msg)}</span>${capturingButtons}</div>`;
    main().querySelector(".pill").addEventListener("click", (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (a === "pause") setPaused(!s.paused);
      else if (a === "finish") finish("manual");
      else if (a === "stop") stop();
      else if (a === "close") dismiss();
    });
  }

  // Nothing is paid for until this is answered. Left alone, the lesson waits in the popup.
  function showAsk(jobId, status, previous = false, note = "") {
    const est = status.estimate;
    const box = ui().getElementById("ask");
    if (!previous) main().innerHTML = "";
    box.innerHTML = `<div class="box card">
      <h1>${previous ? "Make notes for the lesson you just left?" : "Make the notes?"}</h1>
      <div class="sub">“${esc(status.title)}”</div>
      ${note ? `<div class="err">${esc(note)}</div>` : ""}
      ${est.lines.map((l, i) => `<div class="line${i > 2 ? " err" : ""}">${esc(l)}</div>`).join("")}
      <div class="row" style="margin-top:10px">
        <button class="primary" data-a="yes">Make notes</button>
        <button data-a="no">Not now</button>
      </div></div>`;
    const close = () => {
      box.innerHTML = "";
      if (!main().childElementCount) removeUi();
    };
    let sure = !est.careful;
    box.querySelector(".card").addEventListener("click", async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.a === "no") {
        await send({ type: "decline", jobId });
        close();
        toast("Not made, and nothing was spent. The lesson waits in the Notes OS button.");
        return;
      }
      if (!sure) { // over the limit, or no known price: a second click
        sure = true;
        b.textContent = `Yes, ${est.cost}`;
        return;
      }
      b.style.pointerEvents = "none";
      const r = await send({ type: "approve", jobId, id: est.id });
      if (r.error) return showAsk(jobId, status, previous, r.error);
      close();
      if (r.status.state === "preparing" || r.status.state === "waiting") {
        toast("Something changed, so the cost is being worked out again.");
        if (previous) waitAndAsk(jobId);
        else showWorking(jobId);
      } else if (previous) {
        toast("Making notes for the previous lesson. Open the Notes OS button to see them.");
      } else {
        showMaking(jobId);
      }
    });
  }

  async function showMaking(jobId) {
    showPill("Making notes…");
    for (let i = 0; i < 1200; i++) {
      await new Promise((r) => setTimeout(r, 4000));
      if (s.jobId !== jobId || s.capturing) return; // moved on
      const r = await send({ type: "status", jobId });
      if (r.error) continue;
      if (r.status.state === "waiting") return showAsk(jobId, r.status, false, "More was captured, so this is the new estimate.");
      if (r.status.state === "done") return showDone(jobId);
      if (r.status.state === "error") return showPill(`Notes failed: ${r.status.error}`);
    }
  }

  function showDone(jobId) {
    main().innerHTML = `<div class="box pill"><span class="dot ok"></span>
      <span class="msg">Notes ready</span>
      <button class="primary" data-a="open">Open notes</button>
      <button class="link" data-a="close" title="Close">✕</button></div>`;
    main().querySelector(".pill").addEventListener("click", (e) => {
      const a = e.target.closest("button")?.dataset.a;
      if (a === "open") send({ type: "openNotes", jobId });
      if (a === "open" || a === "close") dismiss();
    });
  }

  function toast(text) {
    const box = ui().getElementById("toasts");
    const el = document.createElement("div");
    el.className = "box toast";
    el.textContent = text;
    box.appendChild(el);
    setTimeout(() => {
      el.remove();
      if (host && !main().childElementCount && !box.childElementCount && !root.getElementById("ask").childElementCount) removeUi();
    }, 5000);
  }
})();
