/* Local Interview Coach — frontend (no frameworks, no external assets) */
"use strict";

/* ---------------------------------------------------------------- helpers */
const $ = (id) => document.getElementById(id);
const state = {
  profile: null,
  session: null,
  progress: null,
  question: null,
  answerId: null,
  originalTranscript: "",
  followUpPending: "",
  followUpTranscript: "",
  evaluation: null,
  mockMode: false,
  // recording
  mediaStream: null, recorder: null, chunks: [], blob: null, recTimer: null, recStart: 0,
  fuStream: null, fuRecorder: null, fuChunks: [], fuBlob: null, fuTimer: null, fuStart: 0,
  settings: null,
  reportSessionId: null,
};

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok) {
    const msg = (data && (data.detail || data.message)) || (`Request failed (${res.status})`);
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.payload = data;
    err.status = res.status;
    throw err;
  }
  return data;
}

function setStatus(text, kind = "") {
  const chip = $("statusChip");
  chip.textContent = text;
  chip.className = "chip" + (kind ? " " + kind : "");
}

function showView(name) {
  document.querySelectorAll(".view").forEach(v => v.classList.add("hidden"));
  const el = $("view-" + name);
  if (el) {
    el.classList.remove("hidden");
    // restart the entrance animation
    el.style.animation = "none";
    void el.offsetWidth;
    el.style.animation = "";
  }
  document.querySelectorAll(".nav-btn").forEach(b => {
    b.classList.toggle("active", b.dataset.nav === name);
  });
  window.scrollTo({ top: 0 });
}

/* ---------------------------------------------------------------- themes */
const THEMES = [
  { id: "", label: "Light", icon: "☀️" },
  { id: "dark", label: "Dark", icon: "🌙" },
  { id: "energy", label: "Energy", icon: "⚡" },
];

function applyTheme(id) {
  const t = THEMES.find(x => x.id === id) || THEMES[0];
  if (t.id) document.documentElement.dataset.theme = t.id;
  else delete document.documentElement.dataset.theme;
  const btn = $("btnTheme"), lbl = $("themeLabel");
  if (btn) btn.firstChild.textContent = t.icon + " ";
  if (lbl) lbl.textContent = t.label;
  try { localStorage.setItem("coachTheme", t.id); } catch (e) {}
}

function initTheme() {
  let saved = "";
  try { saved = localStorage.getItem("coachTheme") || ""; } catch (e) {}
  applyTheme(saved);
  const btn = $("btnTheme");
  if (btn) btn.addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme || "";
    const idx = THEMES.findIndex(x => x.id === cur);
    applyTheme(THEMES[(idx + 1) % THEMES.length].id);
  });
}

/* ------------------------------------------------- small motion helpers */
const REDUCED_MOTION = window.matchMedia &&
  window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function countUp(el, target, suffix) {
  if (!Number.isFinite(target)) { el.textContent = "—"; return; }
  const finalText = Math.round(target) + (suffix || "");
  if (REDUCED_MOTION) {
    el.textContent = finalText;
    return;
  }
  const t0 = performance.now(), dur = 700;
  el.classList.remove("pop");
  function tick(now) {
    const p = Math.min(1, (now - t0) / dur);
    const eased = 1 - Math.pow(1 - p, 3);
    el.textContent = Math.round(target * eased) + (suffix || "");
    if (p < 1) requestAnimationFrame(tick);
    else {
      el.textContent = finalText;
      el.classList.add("pop");
    }
  }
  requestAnimationFrame(tick);
}

function fmtTime(sec) {
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
}

function fmtDate(iso) {
  if (!iso) return "";
  return iso.slice(0, 16).replace("T", " ") + " UTC";
}

function showError(err) {
  setStatus("Error", "recording");
  alert(typeof err === "string" ? err : (err.message || "Something went wrong."));
}

/* ---------------------------------------------------------------- init */
async function init() {
  document.querySelectorAll("[data-nav]").forEach(b =>
    b.addEventListener("click", () => navigate(b.dataset.nav)));
  wireSession();
  wireSettings();
  wireHistory();

  try {
    const st = await api("/api/status");
    state.mockMode = st.mock_mode;
    if (st.mock_mode) {
      setStatus("Demo mode (mock)", "working");
      alert("MOCK_MODE is enabled: transcripts and evaluations are canned for testing. Scores are meaningless.");
    } else {
      setStatus("Ready");
    }
    const prof = await api("/api/profile");
    state.profile = prof;
    if (!prof.completed) {
      showView("wizard");
    } else {
      await enterHome();
    }
    renderPrivacy();
  } catch (e) {
    showView("health");
    showError("Cannot reach the local server. Start it with run.bat, then refresh this page.");
  }
}

async function navigate(name) {
  if (name === "wizard") { showView("wizard"); fillWizard(); return; }
  if (name === "home") { await enterHome(); return; }
  if (name === "history") { await renderHistory(); showView("history"); return; }
  if (name === "settings") { await renderSettings(); showView("settings"); return; }
  if (name === "health") { await renderHealth(); showView("health"); return; }
  showView(name);
}

function fillWizard() {
  const f = $("wizardForm");
  const p = state.profile || {};
  f.job_title.value = p.job_title || "";
  f.industry.value = p.industry || "";
  f.seniority.value = p.seniority || "";
  f.country_region.value = p.country_region || "";
  f.notes.value = p.notes || "";
  f.querySelectorAll("input[name=it]").forEach(cb => {
    cb.checked = (p.interview_types || []).includes(cb.value);
  });
}

$("wizardForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const types = [...f.querySelectorAll("input[name=it]:checked")].map(c => c.value);
  try {
    state.profile = await api("/api/profile", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        job_title: f.job_title.value.trim(), industry: f.industry.value.trim(),
        seniority: f.seniority.value, country_region: f.country_region.value.trim(),
        interview_types: types, notes: f.notes.value.trim(), completed: true,
      }),
    });
    await enterHome();
  } catch (e) { showError(e); }
});

async function enterHome() {
  const p = state.profile || await api("/api/profile");
  state.profile = p;
  $("profileSummary").textContent = [
    p.job_title, p.industry, p.seniority, p.country_region,
    (p.interview_types || []).length ? "focus: " + p.interview_types.join(", ") : "",
  ].filter(Boolean).join(" · ") || "Incomplete profile";
  showView("home");
}

async function renderPrivacy() {
  try {
    const d = await api("/api/privacy");
    $("privacyList").innerHTML = "";
    d.statement.forEach(s => {
      const li = document.createElement("li");
      li.textContent = s;
      $("privacyList").appendChild(li);
    });
    $("dataDirLine") && ($("dataDirLine").textContent = "Data directory: " + d.data_dir +
      (d.retain_audio ? " — audio retention is ON." : " — audio is deleted right after transcription."));
  } catch (e) { /* non-fatal */ }
}

/* ---------------------------------------------------------------- start session */
$("startForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const mix = {};
  ["technical", "behavioral", "situational", "role_specific", "fundamentals", "hr"].forEach(t => {
    const v = parseInt(f["mix_" + t].value, 10);
    if (v > 0) mix[t] = v;
  });
  try {
    setStatus("Starting session…", "working");
    const res = await api("/api/session/start", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: f.mode.value,
        difficulty: f.difficulty.value,
        question_count: parseInt(f.question_count.value, 10) || 5,
        mix,
        role_domain: f.role_domain.value || null,
        repeat_missed_topics: f.repeat_missed_topics.checked,
      }),
    });
    state.session = res.session;
    state.progress = res.progress;
    state.question = res.question;
    loadQuestion(res.question);
    $("sessionMeta").textContent =
      `${res.session.mode} · ${res.session.difficulty} · ${res.progress.total} questions` +
      (state.mockMode ? " · demo mode" : "");
    showView("session");
    setStatus("Ready — question 1");
  } catch (e) { setStatus("Ready"); showError(e); }
});

/* ---------------------------------------------------------------- session UI */
function updateProgress() {
  const p = state.progress;
  $("progressFill").style.width = (100 * p.answered / Math.max(p.total, 1)) + "%";
  $("progressText").textContent = `Question ${Math.min(p.answered + 1, p.total)} of ${p.total} · ${p.answered} answered`;
}

function loadQuestion(q) {
  state.question = q;
  state.answerId = null;
  state.originalTranscript = "";
  state.followUpPending = "";
  state.followUpTranscript = "";
  state.evaluation = null;
  $("btnNext").style.display = "";
  $("btnRetryEval").style.display = "none";
  ["transcriptCard", "followUpCard", "feedbackCard", "keyPointsCard", "hintBox"].forEach(id => $(id).classList.add("hidden"));
  $("btnHint").classList.remove("hidden");
  $("recorderCard").classList.remove("hidden");
  resetRecorderUI();
  $("typedAnswer").value = "";
  if (!q) {
    $("questionText").textContent = "Session complete — see your report below.";
    $("recorderCard").classList.add("hidden");
    $("btnHint").classList.add("hidden");
    return;
  }
  $("questionText").textContent = q.question_text;
  $("qTypeChip").textContent = (q.question_type || "").replace("_", " ");
  $("qCompChip").textContent = q.competency ? q.competency.replace("_", " ") : "";
  updateProgress();
  $("questionText").focus();
}

function wireSession() {
  $("btnRecord").addEventListener("click", startRecording);
  $("btnStop").addEventListener("click", stopRecording);
  $("btnPlay").addEventListener("click", () => { const a = $("playback"); a.classList.remove("hidden"); a.play(); });
  $("btnRerecord").addEventListener("click", () => { resetRecorderUI(); $("recStatus").textContent = "Recording discarded. Press Start when ready."; });
  $("btnSubmitRecording").addEventListener("click", submitRecording);
  $("btnSubmitTyped").addEventListener("click", submitTyped);
  $("btnSkip").addEventListener("click", skipQuestion);
  $("btnHint").addEventListener("click", getHint);
  $("btnEvaluate").addEventListener("click", onEvaluatePressed);
  $("btnBackToRecording").addEventListener("click", () => {
    $("transcriptCard").classList.add("hidden");
    $("recorderCard").classList.remove("hidden");
    resetRecorderUI();
  });
  $("btnFuRecord").addEventListener("click", startFuRecording);
  $("btnFuStop").addEventListener("click", stopFuRecording);
  $("btnFuSkip").addEventListener("click", () => evaluateAnswer(""));
  $("btnFuTypedSubmit").addEventListener("click", () => {
    const t = $("fuTyped").value.trim();
    evaluateAnswer($("transcriptEdit").value.trim(), t || "");
  });
  $("btnNext").addEventListener("click", nextQuestion);
  $("btnRetryEval").addEventListener("click", () => {
    if (state.evalTranscript) evaluateAnswer(state.evalTranscript, state.followUpTranscript || "");
  });
  $("btnDisagree").addEventListener("click", () => correctEvaluation(false));
  $("btnReevaluate").addEventListener("click", () => correctEvaluation(true));
  $("btnPause").addEventListener("click", async () => {
    if (!state.session) return;
    try {
      await api(`/api/session/${state.session.id}/pause`, { method: "POST" });
      setStatus("Paused — resume any time from Sessions");
      alert("Session paused safely. Find it under Sessions to resume.");
    } catch (e) { showError(e); }
  });
  $("btnEndSession").addEventListener("click", endSession);
}

/* ---------------------------------------------------------------- recorder */
function resetRecorderUI() {
  ["btnStop", "btnPlay", "btnRerecord", "btnSubmitRecording"].forEach(id => $(id).disabled = true);
  $("btnRecord").disabled = false;
  $("recTimer").textContent = "00:00";
  $("playback").classList.add("hidden");
  state.blob = null;
  state.chunks = [];
  if (state.recTimer) { clearInterval(state.recTimer); state.recTimer = null; }
}

function pickMimeType() {
  const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
  for (const c of candidates) {
    if (window.MediaRecorder && MediaRecorder.isTypeSupported(c)) return c;
  }
  return "";
}

async function startRecording() {
  try {
    setStatus("Requesting microphone…", "working");
    state.mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    setStatus("Ready");
    $("recStatus").textContent =
      "Microphone permission denied or unavailable. Click the padlock/icon in the address bar to allow the microphone, then try again — or type your answer below.";
    return;
  }
  const mime = pickMimeType();
  state.chunks = [];
  state.recorder = mime ? new MediaRecorder(state.mediaStream, { mimeType: mime })
                        : new MediaRecorder(state.mediaStream);
  state.recorder.ondataavailable = (e) => { if (e.data.size > 0) state.chunks.push(e.data); };
  state.recorder.onstop = () => {
    state.blob = new Blob(state.chunks, { type: state.recorder.mimeType || "audio/webm" });
    $("playback").src = URL.createObjectURL(state.blob);
    $("playback").classList.remove("hidden");
    $("btnPlay").disabled = false;
    $("btnRerecord").disabled = false;
    $("btnSubmitRecording").disabled = false;
    $("btnRecord").disabled = false;
    $("btnStop").disabled = true;
    if (state.mediaStream) state.mediaStream.getTracks().forEach(t => t.stop());
    setStatus("Recorded — review or submit");
  };
  state.recorder.start();
  state.recStart = Date.now();
  document.body.classList.add("is-recording");
  $("btnRecord").disabled = true;
  $("btnStop").disabled = false;
  $("btnPlay").disabled = true;
  $("btnRerecord").disabled = true;
  $("btnSubmitRecording").disabled = true;
  setStatus("Recording…", "recording");
  $("recStatus").textContent = "Recording. Speak clearly and take your time. Press Stop when finished.";
  state.recTimer = setInterval(() => {
    const sec = (Date.now() - state.recStart) / 1000;
    $("recTimer").textContent = fmtTime(sec);
    if (sec >= 600) stopRecording(); // safety auto-stop
  }, 250);
}

function stopRecording() {
  document.body.classList.remove("is-recording");
  if (state.recorder && state.recorder.state !== "inactive") state.recorder.stop();
  if (state.recTimer) { clearInterval(state.recTimer); state.recTimer = null; }
}

async function submitRecording() {
  if (!state.blob) return;
  const duration = (Date.now() - state.recStart) / 1000;
  const fd = new FormData();
  fd.append("audio", state.blob, "answer.webm");
  fd.append("duration_seconds", String(duration));
  await doSubmit(fd, duration);
}

async function submitTyped() {
  const t = $("typedAnswer").value.trim();
  if (!t) { alert("Type your answer first."); return; }
  const fd = new FormData();
  fd.append("text", t);
  fd.append("duration_seconds", "0");
  await doSubmit(fd, 0);
}

async function doSubmit(fd, duration) {
  try {
    setStatus("Transcribing locally…", "working");
    $("recStatus").textContent = "Transcribing your audio with the local speech model…";
    const res = await api(`/api/session/${state.session.id}/submit`, { method: "POST", body: fd });
    if (res.too_short) {
      setStatus("Ready", "working");
      $("recStatus").textContent = res.message;
      resetRecorderUI();
      return;
    }
    state.answerId = res.answer_id;
    state.originalTranscript = res.original_transcript || res.transcript;
    $("transcriptEdit").value = res.transcript;
    $("originalTranscript").textContent = res.original_transcript || res.transcript;
    const flags = $("pronFlags");
    flags.innerHTML = "";
    (res.possible_pronunciation_flags || []).forEach(f => {
      const li = document.createElement("li");
      li.textContent = f;
      flags.appendChild(li);
    });
    state.followUpPending = res.follow_up_question || "";
    $("recorderCard").classList.add("hidden");
    $("transcriptCard").classList.remove("hidden");
    setStatus("Transcript ready — review it");
  } catch (e) {
    setStatus("Error", "recording");
    if (e.payload && e.payload.audio_id) {
      alert("Transcription problem:\n\n" + e.payload.detail + "\n\nYour recording was kept for retry (audio id: " +
        e.payload.audio_id + ").\n\nNEXT STEP: open the 'Health' tab and press 'Run transcription self-test' — " +
        "it will name the exact problem and its fix. You can also type your answer meanwhile.");
    } else {
      showError(e);
    }
    $("recStatus").textContent = "Submit failed — you can retry, re-record, or type your answer.";
  }
}

function onEvaluatePressed() {
  const t = $("transcriptEdit").value.trim();
  if (!t) { alert("The transcript is empty. Re-record or type your answer."); return; }
  if (state.followUpPending && !state.followUpTranscript) {
    $("followUpText").textContent = state.followUpPending;
    $("followUpCard").classList.remove("hidden");
    $("fuStatus").textContent = "Answer this follow-up (voice or text), or skip it. Your main answer is saved.";
    $("transcriptCard").classList.add("hidden");
    return;
  }
  evaluateAnswer(t);
}

/* follow-up recording */
async function startFuRecording() {
  try {
    state.fuStream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    $("fuStatus").textContent = "Microphone unavailable — type the follow-up answer or skip.";
    return;
  }
  state.fuChunks = [];
  const mime = pickMimeType();
  state.fuRecorder = mime ? new MediaRecorder(state.fuStream, { mimeType: mime }) : new MediaRecorder(state.fuStream);
  state.fuRecorder.ondataavailable = (e) => { if (e.data.size > 0) state.fuChunks.push(e.data); };
  state.fuRecorder.onstop = async () => {
    state.fuBlob = new Blob(state.fuChunks, { type: "audio/webm" });
    if (state.fuStream) state.fuStream.getTracks().forEach(t => t.stop());
    $("btnFuRecord").disabled = false;
    $("btnFuStop").disabled = true;
    $("fuStatus").textContent = "Transcribing follow-up…";
    try {
      const fd = new FormData();
      fd.append("audio", state.fuBlob, "followup.webm");
      const res = await api(`/api/session/${state.session.id}/answer/${state.answerId}/followup-audio`,
        { method: "POST", body: fd });
      if (res.transcript) {
        state.followUpTranscript = res.transcript;
        evaluateAnswer($("transcriptEdit").value.trim(), res.transcript);
      } else {
        $("fuStatus").textContent = res.message || "Could not transcribe the follow-up — type it below or skip.";
      }
    } catch (e) {
      $("fuStatus").textContent = "Follow-up transcription failed — type it below or skip.";
    }
  };
  state.fuRecorder.start();
  state.fuStart = Date.now();
  $("btnFuRecord").disabled = true;
  $("btnFuStop").disabled = false;
  $("fuStatus").textContent = "Recording follow-up…";
}

function stopFuRecording() {
  if (state.fuRecorder && state.fuRecorder.state !== "inactive") state.fuRecorder.stop();
}

/* ---------------------------------------------------------------- evaluation */
async function evaluateAnswer(transcript, followUpText = "") {
  const t = (transcript || $("transcriptEdit").value || "").trim();
  if (!t) return;
  if (followUpText) state.followUpTranscript = followUpText;
  state.evalTranscript = t;
  state.evaluating = true;

  // Never leave the user staring at an empty panel: show explicit progress.
  $("feedbackCard").classList.remove("hidden");
  $("evalWaiting").classList.remove("hidden");
  $("evalError").classList.add("hidden");
  $("fbRaw").classList.add("hidden");
  $("btnRetryEval").style.display = "none";
  $("btnEvaluate").disabled = true;
  $("fbScore").textContent = "…";
  const started = Date.now();
  if (state.evalTimer) clearInterval(state.evalTimer);
  state.evalTimer = setInterval(() => {
    const s = Math.round((Date.now() - started) / 1000);
    $("evalTimer").textContent = `Elapsed: ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }, 500);
  $("evalTimer").textContent = "Elapsed: 0:00";
  setStatus("Evaluating locally…", "working");

  try {
    const res = await api(`/api/session/${state.session.id}/answer/${state.answerId}/evaluate`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        transcript: t,
        edited_by_user: t !== state.originalTranscript,
        follow_up_transcript: state.followUpTranscript || "",
      }),
    });
    clearInterval(state.evalTimer); state.evalTimer = null;
    state.evaluating = false;
    $("btnEvaluate").disabled = false;
    state.evaluation = res.evaluation;
    renderFeedback(res);
    state.progress = res.progress;
    updateProgress();
    setStatus("Feedback ready");
  } catch (e) {
    clearInterval(state.evalTimer); state.evalTimer = null;
    state.evaluating = false;
    $("btnEvaluate").disabled = false;
    $("evalWaiting").classList.add("hidden");
    setStatus("Error", "recording");
    // Keep the page in a recoverable state: show the error where the feedback
    // would be, keep the transcript visible, and offer a retry button.
    $("feedbackCard").classList.remove("hidden");
    $("evalError").classList.remove("hidden");
    $("evalError").innerHTML =
      "<strong>Evaluation did not complete.</strong><br>" + escapeHtml(e.message || String(e)) +
      "<br><br>Your transcript is saved — nothing was lost. Press <b>Retry evaluation</b> below " +
      "(the first attempt of a session can take 1–3 minutes while the model loads), or read " +
      "data/server-errors.log for the exact technical detail.";
    $("btnRetryEval").style.display = "";
    $("btnNext").style.display = "none";
    $("fbScore").textContent = "—";
  }
}

function renderFeedback(res) {
  $("evalWaiting").classList.add("hidden");
  try {
    renderFeedbackInner(res);
  } catch (e) {
    // Rendering must never leave a silently empty panel — show the raw data.
    $("feedbackCard").classList.remove("hidden");
    $("fbRaw").classList.remove("hidden");
    $("fbRaw").textContent =
      "The feedback could not be displayed (" + (e.message || e) + ").\n" +
      "Raw evaluation data — every field the grader returned:\n\n" +
      JSON.stringify(res && res.evaluation ? res.evaluation : res, null, 2);
    $("fbScore").textContent =
      res && res.evaluation && typeof res.evaluation.overall_score === "number"
        ? Math.round(res.evaluation.overall_score) + "" : "—";
    console.error("renderFeedback failed", e, res);
  }
}

function renderFeedbackInner(res) {
  const ev = res.evaluation || {};
  $("feedbackCard").classList.remove("hidden");
  $("keyPointsCard").classList.remove("hidden");
  $("transcriptCard").classList.add("hidden");
  $("followUpCard").classList.add("hidden");
  $("evalError").classList.add("hidden");

  const scoreNum = Number(ev.overall_score);
  countUp($("fbScore"), scoreNum);
  $("fbConfidence").textContent =
    (ev.provisional ? "Provisional score — the grader was unsure of the interpretation. "
                    : "") +
    "Confidence: " + (ev.confidence || "medium");

  const bd = $("fbBreakdown");
  bd.innerHTML = "";
  (ev.breakdown || []).forEach(b => {
    const row = document.createElement("div");
    row.className = "bd-row";
    const pct = Math.round(b.raw_score);
    const cls = pct >= 75 ? "high" : pct >= 50 ? "mid" : "low";
    row.innerHTML = `<div>${b.label || b.dimension} <span class="muted small">(weight ${b.weight}%)</span></div>
      <div class="bd-bar"><div class="bd-fill ${cls}" style="width:0%"></div></div>
      <div class="muted">${pct}/100 → ${b.weighted_points} pts</div>`;
    bd.appendChild(row);
    const fill = row.querySelector(".bd-fill");
    requestAnimationFrame(() => requestAnimationFrame(() => { fill.style.width = pct + "%"; }));
  });

  const fillEv = (ulId, items, kindLabels) => {
    const ul = $(ulId);
    ul.innerHTML = "";
    if (!items || !items.length) {
      const li = document.createElement("li");
      li.className = "muted";
      li.textContent = "— (none — this can simply mean nothing notable was found)";
      ul.appendChild(li);
      return;
    }
    items.forEach(it => {
      const li = document.createElement("li");
      const kind = it.kind ? `<span class="kind-${it.kind}">[${kindLabels || it.kind}]</span> ` : "";
      const quote = it.evidence_quote ? `<div class="quote">evidence: “${escapeHtml(it.evidence_quote)}”</div>` : "";
      li.innerHTML = kind + escapeHtml(it.text) + quote;
      ul.appendChild(li);
    });
  };
  fillEv("fbStrengths", ev.strengths);
  fillEv("fbGaps", ev.gaps);
  fillEv("fbCorrections", ev.corrections);

  $("fbModelAnswer").textContent = ev.model_answer ||
    "(No model answer was produced this time — use the key points below, or press Retry evaluation.)";

  const tips = $("fbTips");
  tips.innerHTML = "";
  if (!(ev.tips || []).length) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "— (the grader produced no tips this time)";
    tips.appendChild(li);
  }
  (ev.tips || []).forEach(t => {
    const li = document.createElement("li");
    li.textContent = t;
    tips.appendChild(li);
  });

  const lang = $("fbLanguage");
  lang.innerHTML = "";
  if (!(ev.language_feedback || []).length) {
    lang.innerHTML = '<li class="muted">No notable language issues detected.</li>';
  }
  (ev.language_feedback || []).forEach(l => {
    const li = document.createElement("li");
    li.innerHTML = `<div class="said">You said: “${escapeHtml(l.you_said)}”</div>
      <div class="clearer">A clearer option: “${escapeHtml(l.clearer_option)}”</div>
      <div class="muted small">${escapeHtml(l.issue || "")}</div>`;
    lang.appendChild(li);
  });

  const del = $("fbDelivery");
  del.innerHTML = "";
  const d = ev.delivery || {};
  (d.notes || []).forEach(n => {
    const li = document.createElement("li");
    li.textContent = n;
    del.appendChild(li);
  });
  if (d.approx_words_per_minute) {
    const li = document.createElement("li");
    li.textContent = `~${d.approx_words_per_minute} words/min over ${d.duration_seconds}s (${d.word_count} words). Approximate.`;
    del.appendChild(li);
  }
  const pron = $("fbPron");
  pron.innerHTML = "";
  (d.possible_pronunciation_flags || []).forEach(f => {
    const li = document.createElement("li");
    li.textContent = f;
    pron.appendChild(li);
  });

  $("fbInterpretation").textContent = ev.interpretation_note || "(The grader did not note any ambiguity.)";
  $("fbInterpWrap").open = !!ev.interpretation_note;

  // key points revealed only now (never before submission)
  const q = res.question || {};
  const kp = $("keyPointsList");
  kp.innerHTML = "";
  const points = q.expected_key_points || [];
  if (!points.length) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "(no stored key points for this question)";
    kp.appendChild(li);
  }
  points.forEach(p => {
    const li = document.createElement("li");
    li.textContent = p;
    kp.appendChild(li);
  });
  $("rubricText").textContent = q.evaluation_rubric ? "Rubric: " + q.evaluation_rubric : "";

  $("btnNext").textContent = res.session_complete ? "Finish & see report →" : "Next question →";
  $("btnNext").style.display = "";
  $("btnRetryEval").style.display = "none";
  $("feedbackCard").scrollIntoView({ behavior: "smooth" });
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function correctEvaluation(reevaluate) {
  const comment = $("disagreeText").value.trim();
  if (!comment) { alert("Describe what the evaluation got wrong first."); return; }
  try {
    setStatus(reevaluate ? "Re-evaluating locally…" : "Storing correction…", "working");
    const res = await api(`/api/session/${state.session.id}/answer/${state.answerId}/correct`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ comment, re_evaluate: reevaluate }),
    });
    if (reevaluate && res.evaluation) {
      renderFeedback({ evaluation: res.evaluation, question: null, session_complete: false });
      $("keyPointsCard").classList.add("hidden");
    }
    setStatus("Correction stored");
    alert(reevaluate ? "Re-evaluated with your correction taken into account." : "Your correction was stored with this evaluation.");
    $("disagreeText").value = "";
  } catch (e) {
    setStatus("Error", "recording");
    alert("Correction could not be completed: " + e.message + "\n\nYour transcript and original evaluation are safe.");
  }
}

async function nextQuestion() {
  try {
    const res = await api(`/api/session/${state.session.id}`);
    state.progress = res.progress;
    if (res.progress.complete) {
      await endSession();
      return;
    }
    loadQuestion(res.question);
    setStatus("Ready");
  } catch (e) { showError(e); }
}

async function skipQuestion() {
  if (!state.session) return;
  if (!confirm("Skip this question? It may come back in targeted practice.")) return;
  try {
    const res = await api(`/api/session/${state.session.id}/skip`, { method: "POST" });
    state.progress = res.progress;
    if (res.session_complete) { await endSession(); return; }
    loadQuestion(res.next_question);
    setStatus("Question skipped");
  } catch (e) { showError(e); }
}

async function getHint() {
  try {
    const res = await api(`/api/session/${state.session.id}/hint`, { method: "POST" });
    const box = $("hintBox");
    box.classList.remove("hidden");
    box.innerHTML = "<strong>Hint:</strong> " + res.hint.map(escapeHtml).join(" · ") +
      `<div class="muted small">${escapeHtml(res.note)}</div>`;
    $("btnHint").classList.add("hidden");
  } catch (e) {
    alert(e.message); // mock mode: hints disabled
  }
}

async function endSession() {
  if (!state.session) return;
  try {
    await api(`/api/session/${state.session.id}/end`, { method: "POST" });
    await showReport(state.session.id);
  } catch (e) { showError(e); }
}

/* ---------------------------------------------------------------- report */
async function showReport(sessionId) {
  state.reportSessionId = sessionId;
  try {
    const rep = await api(`/api/session/${sessionId}/report`);
    renderReport(rep);
    showView("report");
    setStatus("Report ready");
  } catch (e) { showError(e); }
}

function renderReport(rep) {
  const el = $("reportBody");
  const sc = rep.overall_score != null ? rep.overall_score + " / 100" : "—";
  let html = `
    <div class="card report-section">
      <h2>Overview</h2>
      <p><strong>Score: ${sc}</strong> · ${escapeHtml(rep.session.mode)} · ${escapeHtml(rep.session.difficulty)} ·
         ${fmtDate(rep.session.created_at)} · ${rep.per_question.length} questions</p>
      <p class="muted small">${escapeHtml(rep.score_disclaimer)}</p>
      ${rep.improvement_vs_previous ? `<p>Compared with your previous session:
        ${rep.improvement_vs_previous.previous_avg} → ${rep.improvement_vs_previous.current_avg}
        (${rep.improvement_vs_previous.delta > 0 ? "+" : ""}${rep.improvement_vs_previous.delta}).
        <span class="muted small">${escapeHtml(rep.improvement_vs_previous.note)}</span></p>` : ""}
      <div class="report-grid">
        <div><h3>Strongest competencies</h3><ul>${(rep.strongest_competencies || []).map(s =>
          `<li>${escapeHtml(s.label)} — ${s.avg_score}/100</li>`).join("") || "<li>—</li>"}</ul></div>
        <div><h3>Weakest competencies</h3><ul>${(rep.weakest_competencies || []).map(w =>
          `<li>${escapeHtml(w.label)} — ${w.avg_score}/100 ${w.tentative ? '<span class="muted small">(tentative)</span>' : ""}</li>`).join("") || "<li>—</li>"}</ul></div>
      </div>
      <p class="muted small">${escapeHtml(rep.confidence_note)}</p>
    </div>

    <div class="card report-section">
      <h2>English development</h2>
      <p class="muted small">${escapeHtml(rep.english_development.statement)}</p>
      <h3>Personal practice goals</h3>
      <ul>${rep.english_development.practice_goals.map(g => `<li>${escapeHtml(g)}</li>`).join("")}</ul>
    </div>

    <div class="card report-section">
      <h2>Study plan for next time</h2>
      <ul>${rep.study_plan.actions.map(a => `<li>${escapeHtml(a)}</li>`).join("")}</ul>
      ${(rep.study_plan.recommended_question_ids || []).length ? "<p class='muted small'>Suggested questions are queued for your next targeted session.</p>" : ""}
    </div>`;

  html += `<div class="card report-section"><h2>Question-by-question</h2>`;
  rep.per_question.forEach((pq, i) => {
    const ev = pq.evaluation;
    html += `<div class="report-q">
      <p><strong>Q${i + 1}.</strong> ${escapeHtml(pq.question_text)}</p>
      <p class="muted small">${escapeHtml(pq.question_type)} · ${escapeHtml(pq.competency)}
        ${pq.skipped ? " · skipped" : ` · score ${ev ? Math.round(ev.overall_score) : "—"}`}</p>
      <p><em>Your answer:</em> ${escapeHtml(pq.final_transcript || "(skipped)")}</p>`;
    if (ev) {
      html += `<p><em>Did well:</em> ${ev.strengths.map(s => escapeHtml(s.text)).join("; ") || "—"}</p>
        <p><em>Missing/incorrect:</em> ${ev.gaps.map(g => `[${g.kind}] ` + escapeHtml(g.text)).join("; ") || "—"}</p>
        <p><em>Suitable answer:</em> ${escapeHtml(ev.model_answer)}</p>`;
      if (ev.user_disagreement) {
        html += `<p class="muted small">Your correction on record: ${escapeHtml(ev.user_disagreement)}</p>`;
      }
    }
    html += `</div>`;
  });
  html += `</div>`;
  el.innerHTML = html;
}

$("btnPrintReport").addEventListener("click", () => {
  if (state.reportSessionId) window.open(`/api/session/${state.reportSessionId}/report.html`, "_blank");
});
$("btnReportJson").addEventListener("click", () => window.open("/api/export?format=json", "_blank"));
$("btnReportCsv").addEventListener("click", () => window.open("/api/export?format=csv", "_blank"));

/* ---------------------------------------------------------------- history */
function wireHistory() {
  $("btnExportJson").addEventListener("click", () => window.open("/api/export?format=json", "_blank"));
  $("btnExportCsv").addEventListener("click", () => window.open("/api/export?format=csv", "_blank"));
  $("btnExportJson2").addEventListener("click", () => window.open("/api/export?format=json", "_blank"));
  $("btnDeleteAll").addEventListener("click", async () => {
    const ok = confirm("Delete ALL local data — every session, transcript, evaluation, audio and setting? This cannot be undone.");
    if (!ok) return;
    const ok2 = confirm("Really delete everything? The built-in question bank stays, but all your practice history will be gone.");
    if (!ok2) return;
    try {
      await api("/api/data", { method: "DELETE" });
      alert("All local data deleted.");
      await enterHome();
    } catch (e) { showError(e); }
  });
}

async function renderHistory() {
  const data = await api("/api/sessions");
  const box = $("historyList");
  box.innerHTML = "";
  if (!data.sessions.length) {
    box.innerHTML = '<p class="muted">No sessions yet. Start one from the home screen.</p>';
    return;
  }
  data.sessions.forEach(s => {
    const row = document.createElement("div");
    row.className = "session-row";
    row.innerHTML = `
      <div>
        <strong>${escapeHtml(s.mode)}</strong> <span class="badge">${escapeHtml(s.difficulty)}</span>
        <div class="muted small">${fmtDate(s.created_at)} · ${s.answered}/${s.question_count} answered
          ${s.avg_score != null ? " · avg " + s.avg_score + "/100" : ""} · ${escapeHtml(s.status)}</div>
      </div>
      <div class="rec-row" style="margin:0">
        <button class="ghost" data-act="open">Open report</button>
        <button class="ghost" data-act="resume">Resume</button>
        <button class="ghost danger" data-act="delete">Delete</button>
      </div>`;
    row.querySelector('[data-act="open"]').addEventListener("click", () => showReport(s.id));
    row.querySelector('[data-act="resume"]').addEventListener("click", async () => {
      try {
        const res = await api(`/api/session/${s.id}`);
        state.session = res.session;
        state.progress = res.progress;
        if (res.progress.complete) { await showReport(s.id); return; }
        await api(`/api/session/${s.id}/resume`, { method: "POST" });
        loadQuestion(res.question);
        $("sessionMeta").textContent = `${res.session.mode} · ${res.session.difficulty} · resumed`;
        showView("session");
      } catch (e) { showError(e); }
    });
    row.querySelector('[data-act="delete"]').addEventListener("click", async () => {
      if (!confirm("Delete this session and all its transcripts/evaluations?")) return;
      await api(`/api/session/${s.id}`, { method: "DELETE" });
      await renderHistory();
    });
    box.appendChild(row);
  });
}

/* ---------------------------------------------------------------- settings */
const DIFFS = ["easy", "intermediate", "advanced"];
const DIMS = [
  ["correctness", "Technical/role correctness"],
  ["relevance_completeness", "Relevance & completeness"],
  ["clarity_organization", "Clarity & organization"],
  ["examples_evidence", "Examples / evidence"],
  ["language", "English sentence formation"],
];

function wireSettings() {
  $("btnSaveWeights").addEventListener("click", saveWeights);
  $("btnImport").addEventListener("click", importQuestions);
  $("btnResearch").addEventListener("click", runResearch);
}

async function renderSettings() {
  state.settings = await api("/api/settings");
  const w = state.settings.weights;
  const box = $("weightsEditor");
  box.innerHTML = "";
  DIFFS.forEach(d => {
    const wrap = document.createElement("div");
    wrap.innerHTML = `<h3>${d[0].toUpperCase() + d.slice(1)}</h3>`;
    const grid = document.createElement("div");
    grid.className = "grid3";
    DIMS.forEach(([key, label]) => {
      const l = document.createElement("label");
      l.textContent = label;
      const input = document.createElement("input");
      input.type = "number"; input.min = 0; input.max = 100;
      input.dataset.diff = d; input.dataset.dim = key;
      input.value = (w[d] && w[d][key]) != null ? w[d][key] : 0;
      if (key === "language") {
        input.max = 15;
        l.title = "Language weight is capped at 15% — grammar can never dominate technical readiness.";
      }
      l.appendChild(input);
      grid.appendChild(l);
    });
    wrap.appendChild(grid);
    box.appendChild(wrap);
  });
  $("behavioralBoost").checked = !!state.settings.behavioral_weight_boost;
  $("retainAudio").checked = !!state.settings.retain_audio;
  const rt = state.settings.runtime || {};
  $("configBlock").textContent = [
    `OLLAMA_URL=${rt.ollama_url}        (local LLM service)`,
    `OLLAMA_MODEL=${rt.ollama_model}`,
    `WHISPER_MODEL_PATH=${rt.whisper_model_path}`,
    `WHISPER_DEVICE=${rt.whisper_device}   WHISPER_COMPUTE_TYPE=${rt.whisper_compute_type}   WHISPER_THREADS=${rt.whisper_threads}`,
    `DATA_DIR=${rt.data_dir}`,
    `RETAIN_AUDIO=${rt.retain_audio}   MOCK_MODE=${rt.mock_mode}`,
    `MAX_RECORDING_SECONDS=${rt.max_recording_seconds}   MAX_AUDIO_UPLOAD_MB=${rt.max_audio_upload_mb}`,
  ].join("\n");
  try {
    const qs = await api("/api/questions");
    $("bankInfo").textContent = `${qs.questions.length} questions available across competencies: ${qs.competencies.join(", ")}.`;
  } catch (e) { /* ignore */ }
}

async function saveWeights() {
  const weights = {};
  DIFFS.forEach(d => weights[d] = {});
  document.querySelectorAll("#weightsEditor input").forEach(inp => {
    weights[inp.dataset.diff][inp.dataset.dim] = parseFloat(inp.value) || 0;
  });
  try {
    await api("/api/settings", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        weights,
        behavioral_weight_boost: $("behavioralBoost").checked,
        retain_audio: $("retainAudio").checked,
      }),
    });
    alert("Settings saved. They apply to future evaluations.");
    renderPrivacy();
  } catch (e) { showError(e); }
}

async function importQuestions() {
  const lines = $("importText").value.split("\n").map(s => s.trim()).filter(Boolean);
  if (!lines.length) { alert("Paste at least one question (one per line)."); return; }
  try {
    const res = await api("/api/import/questions", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        questions: lines.map(t => ({
          question_text: t,
          url: $("importUrl").value.trim(),
          sources: $("importUrl").value.trim() ? [$("importUrl").value.trim()] : [],
        })),
      }),
    });
    alert(`Imported ${res.count} question(s) as practice questions with source recorded.`);
    $("importText").value = "";
    renderSettings();
  } catch (e) { showError(e); }
}

async function runResearch() {
  const url = $("researchUrl").value.trim();
  if (!url) { alert("Paste a URL first."); return; }
  const ul = $("researchResults");
  ul.innerHTML = "<li>Fetching once (this is the only internet request in the app)…</li>";
  try {
    const res = await api("/api/research/url", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    ul.innerHTML = "";
    if (!res.candidates.length) {
      ul.innerHTML = "<li class='muted'>No question-shaped lines found on that page. You can paste questions manually above.</li>";
    }
    res.candidates.forEach(c => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.className = "ghost"; btn.textContent = "Import";
      btn.addEventListener("click", async () => {
        await api("/api/import/questions", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ questions: [{ question_text: c, url, sources: [url], retrieved: res.retrieved }] }),
        });
        btn.disabled = true; btn.textContent = "Imported ✓";
      });
      li.appendChild(document.createTextNode(c + " "));
      li.appendChild(btn);
      ul.appendChild(li);
    });
    const note = document.createElement("li");
    note.className = "muted small";
    note.textContent = res.note + " (source: " + res.source_url + ", retrieved " + res.retrieved + ")";
    ul.appendChild(note);
  } catch (e) {
    ul.innerHTML = `<li class="muted">Research failed: ${escapeHtml(e.message)}. Manual import above always works offline.</li>`;
  }
}

/* ---------------------------------------------------------------- health */
async function renderHealth() {
  const box = $("healthList");
  box.innerHTML = "<p class='muted'>Checking…</p>";
  const btn = $("btnSelfTest");
  const out = $("selfTestOut");
  if (btn) {
    btn.onclick = async () => {
      btn.disabled = true;
      out.classList.remove("hidden");
      out.textContent = "Running… (first run loads the speech model and can take ~30 seconds)";
      try {
        const r = await api("/api/health/transcription-selftest", { method: "POST" });
        out.textContent = (r.ok ? "OK\n\n" : "FAILED at step: " + (r.step || "?") + "\n\n") +
          (r.detail || "") + (r.fix ? "\n\nFIX: " + r.fix : "") +
          (r.traceback ? "\n\n" + r.traceback : "");
      } catch (e) {
        out.textContent = "Self-test request failed: " + e.message;
      }
      btn.disabled = false;
    };
  }
  try {
    const h = await api("/api/health");
    box.innerHTML = "";
    h.checks.forEach(c => {
      const div = document.createElement("div");
      div.className = "health-item";
      div.innerHTML = `
        <div class="health-mark ${c.ok ? "ok" : "fail"}">${c.ok ? "OK" : "FAIL"}</div>
        <div>
          <strong>${escapeHtml(c.label)}</strong>
          <div class="muted">${escapeHtml(c.detail)}</div>
          ${c.fix ? `<div class="fix">${escapeHtml(c.fix)}</div>` : ""}
        </div>`;
      box.appendChild(div);
    });
  } catch (e) {
    box.innerHTML = "<p class='muted'>Could not run health checks: " + escapeHtml(e.message) + "</p>";
  }
}

init();
initTheme();
