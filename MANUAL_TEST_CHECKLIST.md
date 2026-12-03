# Manual end-to-end checklist

Run through this after setup (with `MOCK_MODE=false`, real Ollama + whisper model).
Check each box. Any FAIL: note it and check the README Troubleshooting table.

## 1. Startup & health
- [ ] `run.bat` starts without errors; browser opens http://127.0.0.1:8756
- [ ] **Health** screen: Ollama = OK (model found), transcription model folder = OK,
      data dir = OK, MOCK_MODE = off
- [ ] Health shows a *fix instruction* when Ollama is quit (then restart Ollama and
      re-check — it turns OK without restarting the app)

## 2. First-run profile wizard
- [ ] On first load the wizard appears; home is blocked until it is saved
- [ ] After saving, the home screen shows the profile summary
- [ ] "Edit profile" reopens the wizard with previous values filled in

## 3. Microphone & recording
- [ ] Browser asks for microphone permission; denying shows a clear message with a
      fix hint (padlock icon) and does not crash
- [ ] **Start recording** → timer counts up, status shows "Recording"
- [ ] **Stop** → playback works, **Re-record** discards and resets cleanly
- [ ] **Re-record** after playback: old audio is gone; new recording works
- [ ] A silent/very short recording is rejected with "please re-record" — **no score**

## 4. Submission & transcription
- [ ] **Submit answer** shows "Transcribing locally…" then the transcript
- [ ] Transcript is editable; the original transcript is shown alongside
- [ ] Typed fallback works too (typing is never required, but always available)
- [ ] With whisper model path misconfigured: a clear diagnostic + fix appears and the
      recording is kept for retry (no crash, no data loss)

## 5. Evaluation & feedback
- [ ] "Submit for evaluation" shows: overall score, 5-dimension breakdown with weights,
      strengths **with quotes**, gaps split into *not mentioned* vs *incorrect*,
      corrections, a suitable model answer, tips, "You said / A clearer option" items,
      delivery indicators labelled approximate
- [ ] Mock interview mode: before submitting an answer there is **no** model answer,
      rubric or key point visible (hint button hidden/disabled)
- [ ] Practice mode: **Show hint** reveals partial key points only
- [ ] Follow-up question (on questions that have one) can be answered by voice, text,
      or skipped — evaluation then includes it
- [ ] "I disagree" stores the comment; "Store & re-evaluate" regrades and replaces the score
- [ ] Turning Ollama off mid-session: evaluation fails with a clear message and the
      transcript is still stored; retry succeeds after Ollama restarts

## 6. Session flow
- [ ] The app does not advance to the next question until Submit or Skip
- [ ] No duplicate question within a session
- [ ] **Pause** → resume from Sessions screen continues where it left off
- [ ] **End & report** works mid-session and generates a report for what was answered
- [ ] Mix settings are honoured (e.g. 2 behavioral + 2 technical)

## 7. Report
- [ ] End-of-session report shows: score + disclaimer ("not a prediction"),
      per-question review with transcripts, strengths/gaps, model answers,
      strongest/weakest competencies (tentative markers when <2 answers),
      English development goals, study plan
- [ ] With ≥2 sessions: "what improved" comparison appears
- [ ] **Print / save as PDF** opens the printable page and prints cleanly
- [ ] JSON and CSV exports download and contain the transcripts and scores

## 8. Restart persistence
- [ ] Quit the app (Ctrl+C), start it again: history is intact (sessions, transcripts,
      evaluations, profile, settings)
- [ ] Custom scoring weights survive a restart and affect the next evaluation

## 9. Deletion
- [ ] Delete a single session from the Sessions screen → gone from history and exports
- [ ] Settings → **Delete ALL local data** (double confirm) → sessions, profile and
      audio are gone; the built-in question bank still works; a new session can start

## 10. Privacy spot-checks
- [ ] With internet disconnected (Wi-Fi off), everything except the optional research
      button works normally
- [ ] Settings → research fetch is the only feature that touches the network, and only
      after pressing the button; imported questions record source URL + date and are
      labelled "unverified frequency" (or "multiple sources" when genuinely attested)
- [ ] Frontend source contains no CDN/external script/font references

## 11. Honest-capability spot-checks
- [ ] A deliberately mispronounced technical term shows at most a "possible
      transcription/pronunciation flag", never an accent grade or penalty
- [ ] An answer with imperfect grammar but correct content still scores well on Easy
      and Intermediate
- [ ] A low-confidence grade is marked *provisional* with the interpretation stated

Checked by: _______________  Date: ____________

## 12. Themes & motion (added v2.0)
- [ ] Top-bar theme button cycles Light ☀️ → Dark 🌙 → Energy ⚡; choice survives F5.
- [ ] No white flash on reload in Dark/Energy (theme applies before first paint).
- [ ] Views fade in when switching; feedback list items and score bars animate; score counts up.
- [ ] Recording state pulses (status chip + timer glow) while recording, stops after.
- [ ] With OS "reduce motion" enabled, animations are effectively off.

## 13. First-run guided setup (added v2.0)
- [ ] On a machine without the speech model, `run.bat` asks y/N before downloading it (150 MB).
- [ ] Without Ollama, it offers to open ollama.com/download; after install it re-checks.
- [ ] With Ollama but no model, it asks before `ollama pull PhysicsObsession/blaze-3b`.
- [ ] Answering N to everything still starts the app (typed practice works).
- [ ] Re-running `python -m app.setup_models` re-offers anything missing; never re-downloads what exists.
