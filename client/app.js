/* Voice of the Stone — welcome, upfront setup, then capture at home.
   Welcome and setup show only the wordmark up top; the menu button and
   the place/language/guide selects appear once setup is complete. */
const $ = (id) => document.getElementById(id);
const MAX_RECORD_S = 30;
const AVATARS = [
  { id: "kannan", name: "Kannan", role: "Young guide" },
  { id: "devar", name: "Devar", role: "Elder scholar" },
  { id: "meena", name: "Meena", role: "Young guide" },
  { id: "kamala", name: "Kamala", role: "Elder scholar" },
];

const S = {
  setupDone: false,
  lang: null,
  langNames: {},
  place: null,
  places: {},
  avatar: "kannan",
  photoBlob: null,
  photoName: "photo.jpg",
  recorder: null,
  recSeconds: 0,
  recTimer: null,
  audioQueue: [],
  audioEl: null,
  audioIdx: 0,
  playing: false,
  history: [],
  current: null,
};

const api = async (path, opts = {}) => {
  const res = await fetch(path, opts);
  if (!res.ok) throw Object.assign(new Error((await res.text()).slice(0, 200)),
    { status: res.status });
  return res.json();
};

/* ---------- tiny helpers ---------- */
function show(id) {
  // Main screens: welcome, setup, or capture (home); the latest answer
  // rides beneath the capture screen once one exists.
  for (const s of ["screen-welcome", "screen-setup", "screen-capture"])
    $(s).hidden = s !== id;
  $("screen-answer").hidden = !(id === "screen-capture" && S.current);
}
function goHome() {
  stopLive();
  closeModal();
  if (!S.setupDone) { show("screen-welcome"); return; }
  if (S.current) fillAnswerCard(S.current);
  show("screen-capture");
}
function updateTopbar() {
  // Before setup completes the top bar carries only the wordmark; the
  // menu button and the place/language/guide selects appear after.
  $("topbar").classList.toggle("topbar-min", !S.setupDone);
}
function fail(msg) { const e = $("error"); e.textContent = msg; e.hidden = false; }
function note(msg) { const n = $("notice"); n.textContent = msg; n.hidden = !msg; }
function keeper(state, caption) {
  const k = $("keeper");
  k.classList.remove("is-hearing", "is-thinking", "is-speaking");
  if (state) k.classList.add(state);
  if (caption) $("keeper-caption").textContent = caption;
}
function langName(code) { return S.langNames[code] || code; }
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

/* ---------- session state: place, language, avatar ---------- */
function setAvatar(id, persist = true) {
  if (!AVATARS.some((a) => a.id === id)) id = "kannan";
  S.avatar = id;
  $("keeper").dataset.avatar = id;
  $("avatar-select").value = id;
  const k = $("keeper");
  if (k.classList.contains("is-hearing") ||
      (!k.classList.contains("is-thinking") && !k.classList.contains("is-speaking"))) {
    const guide = AVATARS.find((a) => a.id === id).name;
    $("keeper-caption").textContent = `${guide} is listening for your question…`;
  }
  if (persist) {
    try { localStorage.setItem("vots-avatar", id); } catch { /* noop */ }
  }
}
function setLanguage(code, persist = true) {
  S.lang = code;
  $("lang-select").value = code;
  if (persist) {
    try { localStorage.setItem("vots-lang", code); } catch { /* noop */ }
  }
}
function setPlace(id, persist = true) {
  S.place = id;
  $("place-select").value = id;
  if (persist) {
    try { localStorage.setItem("vots-place", id); } catch { /* noop */ }
  }
}
function fillSelect(sel, entries, current) {
  sel.innerHTML = "";
  for (const [value, label] of entries) {
    const o = document.createElement("option");
    o.value = value; o.textContent = label;
    sel.appendChild(o);
  }
  sel.value = current;
}
function placeEntries() {
  // Visitors always pick a real site; the "all" bucket stays server-side.
  // If it is ever the only entry (offline fallback), keep it usable.
  const entries = Object.entries(S.places).filter(([k]) => k !== "all");
  return entries.length ? entries : Object.entries(S.places);
}
function renderPickGrid(grid, entries, current, onPick) {
  grid.innerHTML = "";
  for (const [value, label] of entries) {
    const b = document.createElement("button");
    b.className = "btn lang-pick" + (value === current ? " picked" : "");
    const name = document.createElement("span");
    name.className = "lang-name"; name.textContent = label;
    b.appendChild(name);
    b.setAttribute("aria-pressed", value === current ? "true" : "false");
    b.onclick = () => onPick(value);
    grid.appendChild(b);
  }
}
function renderSetup() {
  renderPickGrid($("setup-lang-grid"), Object.entries(S.langNames),
    S.lang, (code) => { setLanguage(code); renderSetup(); });
  renderPickGrid($("setup-place-grid"), placeEntries(),
    S.place, (id) => { setPlace(id); renderSetup(); });
  renderPickGrid($("setup-guide-grid"),
    AVATARS.map((a) => [a.id, `${a.name} — ${a.role}`]),
    S.avatar, (id) => { setAvatar(id); renderSetup(); });
  $("setup-continue").disabled = !(S.lang && S.place && S.avatar);
}

/* ---------- 16 kHz WAV recorder with live level ---------- */
function createRecorder(onLevel) {
  let stream, ctx, src, proc, analyser, chunks = [];
  return {
    async start() {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
      src = ctx.createMediaStreamSource(stream);
      analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      src.connect(analyser);
      proc = ctx.createScriptProcessor(4096, 1, 1);
      chunks = [];
      proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      src.connect(proc);
      proc.connect(ctx.destination);
      const buf = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        if (!analyser) return;
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (const v of buf) sum += (v - 128) * (v - 128);
        onLevel(Math.min(1, Math.sqrt(sum / buf.length) / 48));
        requestAnimationFrame(tick);
      };
      tick();
    },
    async stop() {
      analyser = null;
      try { proc.disconnect(); src.disconnect(); } catch { /* noop */ }
      stream.getTracks().forEach((t) => t.stop());
      await ctx.close();
      const len = chunks.reduce((n, c) => n + c.length, 0);
      const pcm = new Float32Array(len);
      let off = 0;
      for (const c of chunks) { pcm.set(c, off); off += c.length; }
      const buf = new ArrayBuffer(44 + len * 2);
      const v = new DataView(buf);
      const wstr = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
      wstr(0, "RIFF"); v.setUint32(4, 36 + len * 2, true); wstr(8, "WAVE"); wstr(12, "fmt ");
      v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
      v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true);
      v.setUint16(34, 16, true); wstr(36, "data"); v.setUint32(40, len * 2, true);
      for (let i = 0; i < len; i++) {
        const s = Math.max(-1, Math.min(1, pcm[i]));
        v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      }
      return new Blob([buf], { type: "audio/wav" });
    },
  };
}

/* ---------- audio queue; guide speaks only while sound plays ---------- */
function stopAudio() {
  S.playing = false;
  if (S.audioEl) { try { S.audioEl.pause(); } catch { /* noop */ } S.audioEl = null; }
  $("modal-play").textContent = "Play";
}
function playQueue(urls, idx = 0) {
  stopAudio();
  if (!urls.length) return;
  S.audioQueue = urls;
  S.audioIdx = idx;
  keeper("is-speaking", "Speaking…");
  S.playing = true;
  $("modal-play").textContent = "Pause";
  const el = new Audio(urls[idx]);
  S.audioEl = el;
  el.onended = () => {
    if (S.audioIdx + 1 < S.audioQueue.length) playQueue(S.audioQueue, S.audioIdx + 1);
    else { stopAudio(); keeper(null, "Tap × to close, or Replay to hear it again."); }
  };
  el.onerror = () => {
    if (S.audioIdx + 1 < S.audioQueue.length) playQueue(S.audioQueue, S.audioIdx + 1);
    else { stopAudio(); keeper(null, "Audio failed — the written answer stands."); }
  };
  el.play().catch(() => {
    stopAudio();
    keeper(null, "Tap Play to hear the answer.");
    $("modal-answer-note").textContent += " Tap Play to hear it.";
  });
}

/* ---------- history (memory + localStorage thumbnails) ---------- */
function thumbOf(blob) {
  return new Promise((resolve) => {
    const img = new Image();
    const url = URL.createObjectURL(blob);
    img.onload = () => {
      const c = document.createElement("canvas");
      const s = 128 / Math.max(img.width, img.height);
      c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      resolve(c.toDataURL("image/jpeg", 0.7));
    };
    img.onerror = () => { URL.revokeObjectURL(url); resolve(""); };
    img.src = url;
  });
}
function saveHistory() {
  try {
    localStorage.setItem("vots-history", JSON.stringify(S.history.slice(0, 20).map(
      ({ id, time, lang, place, query, answer, note, thumb, audio }) =>
        ({ id, time, lang, place, query, answer, note, thumb, audio }))));
  } catch { /* storage full or blocked: memory still works */ }
}
function loadHistory() {
  try {
    S.history = JSON.parse(localStorage.getItem("vots-history") || "[]");
  } catch { S.history = []; }
  renderHistory();
}
function historyFilters() {
  return {
    place: $("history-place-filter").value || "",
    text: $("history-search").value.trim().toLowerCase(),
  };
}
function renderHistory() {
  const ol = $("history-list");
  ol.innerHTML = "";
  const { place, text } = historyFilters();
  const shown = S.history.filter((h) => {
    if (place && h.place !== place) return false;
    if (text && !(h.query + "\n" + h.answer).toLowerCase().includes(text))
      return false;
    return true;
  });
  const empty = $("history-empty");
  empty.hidden = shown.length > 0;
  empty.textContent = S.history.length === 0
    ? "Nothing yet. Ask the stone a question first."
    : "No conversations match this search.";
  for (const h of shown) {
    const li = document.createElement("li");
    li.tabIndex = 0;
    li.setAttribute("role", "button");
    li.setAttribute("aria-label", "Open conversation: " + h.query);
    li.onclick = () => openEntryModal(h);
    li.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openEntryModal(h); }
    };
    const img = document.createElement("img");
    img.src = h.thumb || ""; img.alt = "";
    const div = document.createElement("div");
    const q = document.createElement("p");
    q.className = "hist-query"; q.textContent = "“" + h.query + "”";
    const a = document.createElement("p");
    a.className = "hist-answer"; a.textContent = h.answer;
    const m = document.createElement("p");
    m.className = "hist-meta";
    const site = (S.places && S.places[h.place]) || h.place || "";
    m.textContent = `${new Date(h.time).toLocaleString()} · ${langName(h.lang)}` +
      (site ? ` · ${site}` : "");
    const acts = document.createElement("div");
    acts.className = "hist-actions";
    const del = document.createElement("button");
    del.className = "btn danger"; del.textContent = "Delete";
    del.setAttribute("aria-label", "Delete conversation: " + h.query);
    del.onclick = (e) => { e.stopPropagation(); deleteEntry(h.id); };
    acts.append(del);
    div.append(q, a, m, acts);
    li.append(img, div);
    ol.appendChild(li);
  }
}
function deleteEntry(id) {
  S.history = S.history.filter((h) => h.id !== id);
  if (S.current && S.current.id === id) {
    S.current = null;
    if (!$("screen-capture").hidden) show("screen-capture");
  }
  saveHistory();
  renderHistory();
}
function fillAnswerCard(h) {
  $("answer-photo").src = h.thumb || "";
  $("answer-query").textContent = "“" + h.query + "”";
  $("answer-text").textContent = h.answer;
  $("answer-note").textContent = h.note || "";
}
function openEntry(h) {
  S.current = h;
  fillAnswerCard(h);
  stopLive();
  show("screen-capture");
  $("screen-answer").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function replayEntry(h) {
  openEntry(h);
  if (h.audio && h.audio.length) playQueue(h.audio);
  else note("No audio was saved for that answer.");
}

/* ---------- history entry popup: play audio, read the exchange ---------- */
function openEntryModal(h) {
  $("entry-photo").src = h.thumb || "";
  $("entry-query").textContent = "“" + h.query + "”";
  $("entry-answer").textContent = h.answer;
  $("entry-note").textContent = h.note || "";
  const site = (S.places && S.places[h.place]) || h.place || "";
  $("entry-meta").textContent =
    `${new Date(h.time).toLocaleString()} · ${langName(h.lang)}` +
    (site ? ` · ${site}` : "");
  const play = $("entry-play");
  const hasAudio = !!(h.audio && h.audio.length);
  play.disabled = !hasAudio;
  play.textContent = hasAudio ? "Play audio" : "No audio saved";
  play.onclick = () => { if (hasAudio) playQueue(h.audio, 0); };
  $("entry-modal").hidden = false;
  $("entry-close").focus();
}
function closeEntryModal() {
  stopAudio();
  $("entry-modal").hidden = true;
}

/* ---------- modal stages ---------- */
function openModal() {
  $("query-photo").src = URL.createObjectURL(S.photoBlob);
  $("modal-answer").hidden = true;
  $("query-transcript").hidden = true;
  $("type-box").hidden = true;
  $("query-status").textContent = "";
  resetSpeakBtn();
  const guide = AVATARS.find((a) => a.id === S.avatar).name;
  keeper("is-hearing", `${guide} is listening for your question…`);
  $("query-modal").hidden = false;
  $("speak-btn").focus();
}
function closeModal() {
  cancelRecording();
  stopAudio();
  $("query-modal").hidden = true;
}
function resetSpeakBtn() {
  const b = $("speak-btn");
  b.textContent = "Tap and Speak";
  b.classList.remove("recording");
  b.style.setProperty("--level", 0);
  b.disabled = false;
  $("rec-timer").hidden = true;
}
function fmtTime(s) { return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }

/* ---------- recording: Tap and Speak <-> Tap to Send ---------- */
async function startRecording() {
  const b = $("speak-btn");
  S.recorder = createRecorder((level) => b.style.setProperty("--level", level.toFixed(2)));
  try {
    await S.recorder.start();
  } catch {
    $("query-status").textContent = "Microphone unavailable — type your question instead.";
    $("type-box").hidden = false;
    return;
  }
  b.textContent = "Tap to Send";
  b.classList.add("recording");
  $("rec-timer").hidden = false;
  $("query-status").textContent = "Listening… tap to send.";
  keeper("is-hearing", "Hearing you… tap to send.");
  S.recSeconds = 0;
  $("rec-timer").textContent = "0:00";
  S.recTimer = setInterval(() => {
    S.recSeconds += 1;
    $("rec-timer").textContent = fmtTime(S.recSeconds);
    if (S.recSeconds >= MAX_RECORD_S) sendRecording(); // auto-send at cap
  }, 1000);
}
function cancelRecording() {
  if (S.recTimer) { clearInterval(S.recTimer); S.recTimer = null; }
  if (S.recorder) { S.recorder.stop().catch(() => {}); S.recorder = null; }
}
async function sendRecording() {
  if (!S.recorder) return;
  if (S.recTimer) { clearInterval(S.recTimer); S.recTimer = null; }
  const b = $("speak-btn");
  b.disabled = true;
  b.textContent = "Sending…";
  b.classList.remove("recording");
  const rec = S.recorder;
  S.recorder = null;
  let wav;
  try {
    wav = await rec.stop();
  } catch {
    $("query-status").textContent = "Recording failed — please try again.";
    resetSpeakBtn();
    return;
  }
  // hearing -> thinking: transcript first, then the answer
  $("query-status").textContent = "Heard. Reading your question…";
  keeper("is-thinking", "Working out what you asked…");
  const fd = new FormData();
  fd.append("audio", wav, "query.wav");
  fd.append("language", S.lang);
  let transcript = "";
  try {
    const res = await fetch("/api/stt", { method: "POST", body: fd });
    if (!res.ok) throw Object.assign(new Error(await res.text()), { status: res.status });
    transcript = (await res.json()).transcript;
  } catch (e) {
    const noKey = e.status === 503;
    $("query-status").textContent = noKey
      ? "Voice hearing: key not set — type your question instead."
      : "I could not hear that — try again, or type instead.";
    $("type-box").hidden = false;
    keeper("is-hearing", "Listening for your question…");
    resetSpeakBtn();
    return;
  }
  askWith(transcript);
}

/* ---------- ask: transcript + photo + place + Info.md -> answer + speech ---------- */
async function askWith(query) {
  const t = $("query-transcript");
  t.textContent = "“" + query + "”";
  t.hidden = false;
  $("query-status").textContent = "Asking the stone…";
  keeper("is-thinking", "Thinking…");
  $("speak-btn").disabled = true;
  const fd = new FormData();
  fd.append("photo", S.photoBlob, S.photoName);
  fd.append("query", query);
  fd.append("language", S.lang);
  fd.append("place", S.place);
  fd.append("avatar", S.avatar);
  let data;
  try {
    const res = await fetch("/api/ask", { method: "POST", body: fd });
    if (!res.ok) throw new Error((await res.text()).slice(0, 200));
    data = await res.json();
  } catch (e) {
    $("query-status").textContent = "The stone is silent right now: " + e.message;
    keeper("is-hearing", "Listening for your question…");
    resetSpeakBtn();
    return;
  }
  // answer stage, same interface
  console.log(`[stone:${data.language}]`, data.answer);
  $("query-status").textContent = "";
  $("modal-answer").hidden = false;
  $("modal-answer-text").textContent = data.answer;
  const srcNote = data.source === "llm"
    ? `Answered by LLM in ${langName(data.language)}.`
    : (data.detail || "Local draft from the temple wall notes.");
  const audioNote = data.audio && data.audio.status === "ready"
    ? "" : " Voice: key not set (text only).";
  $("modal-answer-note").textContent = srcNote + audioNote;
  $("speak-btn").disabled = false;
  resetSpeakBtn();
  $("speak-btn").disabled = true; // answer stage: × closes, Play replays
  const audioUrls = data.audio && data.audio.status === "ready"
    ? data.audio.sentences.map((s) => s.url) : [];
  const entry = {
    id: Date.now().toString(36), time: Date.now(), lang: S.lang,
    place: S.place, query: data.query, answer: data.answer,
    note: srcNote + audioNote, thumb: await thumbOf(S.photoBlob),
    audio: audioUrls,
  };
  S.history.unshift(entry);
  S.history = S.history.slice(0, 30);
  saveHistory();
  renderHistory();
  S.current = entry;
  if (audioUrls.length) playQueue(audioUrls);
  else keeper(null, "Answer ready — voice key not set.");
}

/* ---------- capture ---------- */
let liveStream = null;
function stopLive() {
  if (liveStream) { liveStream.getTracks().forEach((t) => t.stop()); liveStream = null; }
  $("live-box").hidden = true;
  $("live-video").srcObject = null;
}
async function startLive() {
  stopLive(); // release any previous camera before opening a new one
  try {
    liveStream = await navigator.mediaDevices.getUserMedia(
      { video: { facingMode: "environment" } });
  } catch {
    liveStream = null;
    note("Camera unavailable — upload a photo instead.");
    return;
  }
  const v = $("live-video");
  v.srcObject = liveStream;
  $("live-box").hidden = false;
  // Attaching a stream never renders on its own: without play() the
  // preview stays black and no frame can be captured.
  try {
    await v.play();
  } catch {
    stopLive();
    note("Camera preview failed to start — upload a photo instead.");
  }
}

/* ---------- navigation menu + separate History / FAQs pages ---------- */
function openNav() {
  $("nav-drawer").hidden = false;
  $("nav-close").focus();
}
function closeNav() { $("nav-drawer").hidden = true; }
function openHistoryPage() {
  renderHistory();
  $("history-page").hidden = false;
  $("history-close").focus();
}
function closeHistoryPage() { $("history-page").hidden = true; }
function openFaqPage() {
  $("faq-page").hidden = false;
  $("faq-close").focus();
}
function closeFaqPage() { $("faq-page").hidden = true; }

/* ---------- wiring ---------- */
$("logo-btn").onclick = goHome;
$("welcome-begin").onclick = () => show("screen-setup");
$("setup-continue").onclick = () => {
  S.setupDone = true;
  updateTopbar();
  show("screen-capture");
};
$("menu-btn").onclick = openNav;
$("nav-close").onclick = closeNav;
$("nav-history-btn").onclick = () => { closeNav(); openHistoryPage(); };
$("nav-faq-btn").onclick = () => { closeNav(); openFaqPage(); };
$("nav-drawer").addEventListener("click", (e) => {
  if (e.target === $("nav-drawer")) closeNav();
});
$("history-close").onclick = closeHistoryPage;
$("history-page").addEventListener("click", (e) => {
  if (e.target === $("history-page")) closeHistoryPage();
});
$("history-place-filter").onchange = renderHistory;
$("history-search").oninput = renderHistory;
document.querySelectorAll(".faq-q").forEach((btn) => {
  btn.onclick = () => {
    const open = btn.getAttribute("aria-expanded") === "true";
    btn.setAttribute("aria-expanded", String(!open));
    btn.nextElementSibling.hidden = open;
    btn.querySelector(".faq-arrow").textContent = open ? "▶" : "▼";
  };
});
$("faq-close").onclick = closeFaqPage;
$("faq-page").addEventListener("click", (e) => {
  if (e.target === $("faq-page")) closeFaqPage();
});
$("entry-close").onclick = closeEntryModal;
$("entry-modal").addEventListener("click", (e) => {
  if (e.target === $("entry-modal")) closeEntryModal();
});
$("place-select").onchange = (e) => setPlace(e.target.value);
$("lang-select").onchange = (e) => setLanguage(e.target.value);
$("avatar-select").onchange = (e) => setAvatar(e.target.value);
$("upload-choice").onclick = () => $("photo-input").click();
$("photo-input").onchange = () => {
  const f = $("photo-input").files[0];
  if (!f) return;
  S.photoBlob = f;
  S.photoName = f.name;
  $("photo-input").value = "";
  openModal();
};
$("live-choice").onclick = startLive;
$("live-back").onclick = stopLive;
$("frame-btn").onclick = () => {
  const v = $("live-video");
  if (!v.videoWidth) { note("Camera not ready yet — hold steady a moment."); return; }
  const c = document.createElement("canvas");
  c.width = v.videoWidth; c.height = v.videoHeight;
  c.getContext("2d").drawImage(v, 0, 0);
  c.toBlob((blob) => {
    if (!blob) { note("Frame capture failed — try again."); return; }
    S.photoBlob = blob;
    S.photoName = "live-frame.jpg";
    stopLive();
    openModal();
  }, "image/jpeg", 0.9);
};
$("speak-btn").onclick = () => (S.recorder ? sendRecording() : startRecording());
$("type-toggle").onclick = () => { $("type-box").hidden = !$("type-box").hidden; };
$("type-send").onclick = () => {
  const q = $("type-input").value.trim();
  if (!q) return;
  $("type-input").value = "";
  askWith(q);
};
$("type-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("type-send").click();
});
$("query-close").onclick = closeModal;
$("modal-play").onclick = () => {
  if (S.playing) {
    stopAudio();
    keeper(null, "Paused — tap Play to continue.");
  } else if (S.audioQueue.length) {
    playQueue(S.audioQueue, S.audioIdx);
  }
};
$("modal-replay").onclick = () => { if (S.audioQueue.length) playQueue(S.audioQueue, 0); };
$("answer-replay").onclick = () => { if (S.current) replayEntry(S.current); };
$("answer-again").onclick = () => { if (S.photoBlob) openModal(); };
$("answer-new").onclick = goHome;
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("entry-modal").hidden) closeEntryModal();
  else if (!$("history-page").hidden) closeHistoryPage();
  else if (!$("faq-page").hidden) closeFaqPage();
  else if (!$("nav-drawer").hidden) closeNav();
  else if (!$("query-modal").hidden && !S.recorder) closeModal();
});

/* ---------- boot ---------- */
(async function boot() {
  loadHistory();
  let cfg = { keys: {}, languages: ["en-IN"], language_names: {}, places: {} };
  try {
    cfg = await api("/api/config");
  } catch (e) {
    fail("Could not reach the server: " + e.message);
  }
  S.langNames = cfg.language_names || { "en-IN": "English" };
  S.places = cfg.places || { all: "All sites" };
  let savedLang = "en-IN", savedPlace = "", savedAvatar = "kannan";
  try {
    savedLang = localStorage.getItem("vots-lang") || "en-IN";
    savedPlace = localStorage.getItem("vots-place") || "";
    savedAvatar = localStorage.getItem("vots-avatar") || "kannan";
  } catch { /* noop */ }
  fillSelect($("lang-select"), Object.entries(S.langNames), savedLang);
  S.lang = $("lang-select").value || null;
  fillSelect($("place-select"), placeEntries(), savedPlace);
  S.place = $("place-select").value || null;
  fillSelect($("history-place-filter"),
    [["", "All places"], ...placeEntries()], "");
  fillSelect($("avatar-select"),
    AVATARS.map((a) => [a.id, a.name]), "kannan");
  setAvatar(savedAvatar, false);
  renderSetup();
  updateTopbar();
  renderHistory(); // names/places now known for stored entries
  const missing = [];
  if (!cfg.keys.gnani) missing.push("voice hearing/speech");
  if (!cfg.keys.llm) missing.push("model answers (local wall-note drafts instead)");
  $("key-note").textContent = missing.length
    ? "Key not set: " + missing.join("; ") + "."
    : "Voice and model answers are ready.";
  if (!cfg.keys.gnani) note("Voice: key not set — you can still type questions and read answers.");
  show("screen-welcome");
})();
