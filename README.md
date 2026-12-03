# Local Interview Coach

A **private, zero-cost, offline-first interview practice agent** that runs entirely on your
own computer. It asks interview questions for *your* target role, listens to your spoken
answers, transcribes them locally, grades them with your local LLM, and coaches you with
specific, evidence-based feedback — with **no paid APIs, no accounts, no cloud inference,
and no GPU required**.

Everything (audio, transcripts, profile, scores, reports) stays on your machine.

---

## What it does

- **First-run profile wizard** — tells the app your target job title, industry, seniority,
  country/region and interview types. Never assumes your profession. Editable later.
- **Four modes**
  - **Practice** — one question at a time; feedback + a suitable model answer immediately
    after each submission; hints allowed; retry a question.
  - **Mock interview** — realistic flow: one question at a time, **no hints / scores /
    model answers until you submit** each answer; choose length and question mix.
  - **Targeted practice** — questions chosen from your weak competencies; optional
    repetition of previously skipped/missed questions.
  - **Review / reports** — revisit every past session, transcript and evaluation;
    export or delete anything.
- **Speak, don't type** — in-browser recorder with permission handling, elapsed timer,
  playback, re-record, and explicit **Submit answer**. Typing is an optional fallback.
  The interview never advances until *you* submit or skip.
- **Local transcription** — your existing **faster-whisper-base** model (CPU, `int8`),
  loaded lazily, never downloaded by the app. You can correct the transcript before
  grading; the original transcript is preserved for comparison.
- **Transparent scoring** — 0–100 per answer from five visible dimensions
  (correctness, relevance/completeness, clarity/organization, examples/evidence, English
  sentence formation) with **editable weights per difficulty**. The app — not the
  model — computes the final score. Language is capped at 15% and is **0% on Easy**;
  a correct answer earns points even with imperfect English. Accent is never scored.
- **Per-answer review** — what you did well (with quotes from your answer), what was
  missing/incorrect (clearly split into *not mentioned* vs *incorrect*), corrections,
  a suitable model answer (only after submission), actionable tips, "You said / A clearer
  option" language coaching, and approximate delivery indicators (duration, speaking
  rate, fillers, long sentences).
- **"I disagree / correct evaluation"** — store your correction and optionally re-grade
  with it taken into account.
- **End-of-session report** — overall score + trend, per-question review, strongest and
  weakest competencies (marked *tentative* when evidence is thin), recurring error
  patterns, English development goals (kept separate from technical ability), a study
  plan with suggested next questions, and "what improved" vs earlier sessions.
  Printable via the browser (Print → PDF) — no paid PDF service. JSON/CSV export too.
- **Optional question research** — off by default; only runs when *you* paste a URL and
  press the button (one polite request). Manual "paste a question" import always works
  offline. Imported questions record source URL + date and are labelled *practice
  question (imported, unverified frequency)* — never "frequently asked" unless the same
  question is confirmed from **two or more sources**.

## What it does NOT do (honest limitations)

- **Pronunciation/accent grading is deliberately not claimed.** Whisper is a speech
  recognizer, not a validated phoneme-level pronunciation grader. The app may show a
  **"possible transcription/pronunciation flag"** when the recognizer had low confidence
  on a specific word (and suggest practicing that term), but that is *not* a
  pronunciation grade or accent judgment. Regional accents are never penalized.
  An extension point exists for a future free forced-alignment tool; nothing pretends
  one is installed.
- Scores are **practice feedback, never a prediction of getting hired**. The local 3B
  model is small: it can misjudge occasionally — that's why every gap shows evidence and
  low-confidence grades are marked *provisional*.
- The app does not fetch questions, models, or anything else automatically. Ever.

---

## Requirements

| What | Why | Cost | Set up how |
|---|---|---|---|
| Windows 10/11 (or macOS/Linux with `run.sh`) | runs the launcher | free | — |
| Python 3.10+ | runs the app | free | [python.org](https://www.python.org/downloads/) (tick "Add python.exe to PATH") |
| [Ollama](https://ollama.com/download) | runs the local LLM that grades answers | free | `run.bat` offers to open the download page, or install it yourself |
| LLM model `PhysicsObsession/blaze-3b` | the actual grader | free | `run.bat` asks before running `ollama pull PhysicsObsession/blaze-3b` |
| Speech model `Systran/faster-whisper-base` | transcribes your spoken answers | free | `run.bat` asks before downloading it (~150 MB) to `models\faster-whisper-base` |

**First-run guided setup:** when you double-click `run.bat` it installs the Python
packages and then runs `python -m app.setup_models`, which checks both models and
**asks a y/N question before each download** — nothing is ever downloaded silently,
and skipping is fine: typed practice works without any model. Re-run the guided
setup any time with:

```
.venv\Scripts\python -m app.setup_models
```

If you already have the speech model elsewhere (like this machine's existing
`D:\HACKED\...` cache), it is detected and used as-is — never moved, replaced,
or re-downloaded. `WHISPER_MODEL_PATH` in `.env` always wins when set; otherwise
the app looks in `models\faster-whisper-base` first, then the legacy cache path.

---

## Setup (Windows — first run)

1. **Install Python** from <https://www.python.org/downloads/> if needed.
   Tick **"Add python.exe to PATH"** during setup.
2. **Double-click `run.bat`.** First run:
   - creates a virtual environment and installs the packages (including
     `faster-whisper` — CPU wheels only, no CUDA);
   - runs the **guided model setup** (asks before downloading the speech model
     and before `ollama pull PhysicsObsession/blaze-3b`; installs Ollama itself
     via the official page if missing);
   - shows health checks and starts the server.
   Progress and errors are written to **`setup-log.txt`** and **`pip-install.log`** in
   the same folder — if anything ever fails, those two files show exactly what happened.
3. **Open <http://127.0.0.1:8756>** in your browser, complete the profile wizard, and
   start a session. Allow microphone access when the browser asks.
4. **Prefer to set the models up manually?** Skip the prompts — the app works typed
   immediately, and you can run `ollama pull PhysicsObsession/blaze-3b` and
   `python -m app.setup_models` later in any order.

Stop the app with `Ctrl+C` in the run.bat window (the window is the server — keep it
open while practising). Administrator rights are **not** required.

### Manual setup (only if run.bat misbehaves)

Open Command Prompt in the `interview-coach` folder and run these one at a time:

```
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python -m app.main
```

(`requirements.txt` = `requirements-core.txt` (small web stack) + `requirements-voice.txt`
(large faster-whisper download). Installing them separately works the same way.)

### Setup (macOS/Linux)

```
chmod +x run.sh && ./run.sh
```

---

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8756` | Server bind. Keep 127.0.0.1 — localhost only. |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Local Ollama API. |
| `OLLAMA_MODEL` | `PhysicsObsession/blaze-3b` | Any model already installed in Ollama works. |
| `WHISPER_MODEL_PATH` | HF cache path (see above) | Existing faster-whisper-base folder. |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE_TYPE` | `cpu` / `int8` | CPU-only by design. |
| `WHISPER_THREADS` | `4` | CPU threads for transcription. |
| `WHISPER_UNLOAD_AFTER` | `false` | `true` frees RAM after each transcription (slower next time). |
| `DATA_DIR` | `data` | Where your sessions/DB/audio live. |
| `RETAIN_AUDIO` | `false` | `true` keeps raw recordings; default deletes audio right after transcription. |
| `MAX_RECORDING_SECONDS` / `MAX_AUDIO_UPLOAD_MB` | `600` / `25` | Recording limits. |
| `MOCK_MODE` | `false` | **Testing only** — canned transcripts/evaluations. Never enable for real practice. |

Scoring weights are edited in the app's **Settings** screen (visible per difficulty;
language always capped at 15%).

---

## Everyday use

1. **Home** → choose mode, difficulty, length (and mix / role focus) → **Start session**.
2. Read the question → **Start recording** → speak → **Stop** → listen back →
   **Re-record** if you want → **Submit answer**.
3. **Review the transcript**, fix recognition errors (original is kept), then
   **Submit for evaluation**. If the interviewer asks a follow-up, answer it by voice or
   text (or skip it).
4. Read the feedback. Disagree? Use the correction box. Then **Next question**.
5. At the end, read your report → **Print / save as PDF** or export JSON/CSV.
   Find past sessions under **Sessions**; resume, export, or delete them.

**Health** screen (also `python -m app.health`) checks Ollama, the transcription model
folder, and the data directory, and prints exact fixes for anything missing.

---

## Privacy

- Audio, transcripts, answers, evaluations and reports are stored only under `DATA_DIR`
  on this computer (SQLite + small files). No analytics, telemetry, remote fonts, CDN
  assets or external scripts exist anywhere in the app.
- Normal practice makes **zero internet requests**. The only network traffic is your
  browser ↔ this local server, and the server ↔ your local Ollama at 127.0.0.1.
- Optional web research runs only when you press its button, fetches only the URL you
  paste, and stores the source URL and date with any imported question.
- Temporary audio is deleted right after transcription unless you enable retention in
  Settings. **Settings → Delete ALL local data** erases everything except the built-in
  question bank.

---

## Adding questions

- **In the app:** Settings → *Add questions manually* (paste questions, one per line;
  optional source URL) — works fully offline. Imported questions are labelled honestly
  (see above).
- **Optional web research:** Settings → paste a page URL → *Fetch once* → review the
  extracted questions → import the ones you want. One request per press; no crawling.
- **Question packs:** add or edit JSON packs in `data/seed_questions.json`, or drop a
  `data/imported_questions.json` (same schema). Each question carries: id, competency,
  difficulty, question text, question type, expected key points, common misconceptions,
  optional follow-up, evaluation rubric, model answer and source metadata. Restart the
  app after editing files.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| **run.bat window closes immediately** | The new run.bat never closes without showing a message. If it still does: open **Command Prompt** (press Win+R, type `cmd`), drag `run.bat` into it and press Enter — the window cannot auto-close. Then send me the text, plus `setup-log.txt` and `pip-install.log` from the folder. Most common causes: Python not installed / the Microsoft Store placeholder `python.exe` / incomplete folder copy — the launcher now detects and explains all of these. |
| "Python was not found" | Install Python 3.10+ from <https://www.python.org/downloads/> with **"Add python.exe to PATH"** ticked. |
| "the python command cannot run Python" | It is the Store placeholder: Settings → Apps → Advanced app settings → App execution aliases → turn OFF `python.exe`/`python3.exe`, or install real Python from python.org. |
| "Installing the required packages failed" | Read the error above the box; full detail is in `pip-install.log` / `pip-install-voice.log`. Usually a network hiccup — run `run.bat` again (it retries 5× automatically and keeps every downloaded package). If it mentions Visual C++, install the free "Build Tools for Visual Studio". |
| **`SSL: RECORD_LAYER_FAILURE` / downloads keep dying halfway** | Your network or antivirus is breaking secure downloads mid-stream (common with Avast/Kaspersky/Bitdefender **HTTPS scanning**, or a flaky link). In order: ① run `run.bat` again — retries are automatic and progress is kept; ② temporarily pause HTTPS/SSL scanning in the antivirus, re-run, re-enable after; ③ switch network (mobile hotspot); ④ try a mirror: `.venv\Scripts\python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`; ⑤ check VPN/proxy filtering. |
| `open() got an unexpected keyword argument 'metadata_errors'` | A faster-whisper ↔ PyAV version clash inside audio decoding (faster-whisper 1.2.x + PyAV 19). The current build decodes audio itself and is immune — re-extract the latest `interview-coach.zip` over the folder. (Manual alternative if you ever need it: `.venv\Scripts\python -m pip install "av<19"`.) |
| Voice packages won't install but I want to practise now | Run `run.bat` and answer **Y** to "Start the app anyway in typed mode" — typed practice works fully; re-run `run.bat` later to finish the voice download and start speaking. |
| "Cannot reach Ollama" | Start the Ollama app, or run `ollama serve` in a terminal. Check `OLLAMA_URL` in `.env`. |
| "model not found" in health | `ollama list` to see installed models; either pull the model or set `OLLAMA_MODEL` in `.env` to one you already have. The app never pulls a model automatically. |
| "Transcription model not found" | Set `WHISPER_MODEL_PATH` in `.env` to the folder containing the model files (HF cache `snapshots\<hash>` works). |
| "faster-whisper package is not installed" | Activate the venv (run.bat does) and `pip install -r requirements.txt`. |
| `faster-whisper` install fails / crashes on an old CPU | Try `pip install faster-whisper --no-deps` then `pip install ctranslate2 huggingface_hub tokenizers onnxruntime av` manually, or set `WHISPER_COMPUTE_TYPE=default` in `.env`. |
| Slow transcription | Lower `WHISPER_THREADS`, or accept it — base is small. Close other heavy apps on 8 GB RAM; set `WHISPER_UNLOAD_AFTER=true` if RAM is tight. |
| Microphone blocked | Click the padlock/camera icon in the browser address bar → allow microphone for `127.0.0.1`. The typed-answer fallback always works. |
| Recording is empty / scored nothing | Very short or silent recordings are rejected with a "please re-record" prompt — by design, to avoid misleading zero scores. |
| Evaluation JSON errors | The app auto-repairs once; if it still fails your transcript is preserved — press Submit again or type the answer. |
| Port already in use | Change `APP_PORT` in `.env`. |
| Python not found (run.bat) | Reinstall Python with "Add python.exe to PATH" ticked. |

---

## Automated tests

```
.venv\Scripts\activate        (or: source .venv/bin/activate)
python -m pytest tests/ -v
```

49 tests cover scoring weights and difficulty behaviour, JSON validation and the
repair-once rule, prompt-injection hardening, question selection (no duplicates, mix,
targeted), import labelling rules, persistence across restarts, export, deletion, and
no-data-loss error handling (evaluation failure, transcription failure with audio kept
for retry, short-recording rejection, Ollama-down diagnostics, mock-interview secrecy
of model answers). All model calls are mocked — tests never touch the network or your
real models.

## Manual end-to-end checklist

See **[MANUAL_TEST_CHECKLIST.md](MANUAL_TEST_CHECKLIST.md)**.

---

## Project layout

```
interview-coach/
├── run.bat / run.sh          one-command launchers (venv + deps + server)
├── .env.example              all configuration, documented
├── requirements.txt          minimal CPU-only dependencies
├── app/
│   ├── main.py               FastAPI server + session state machine (localhost only)
│   ├── config.py             .env configuration
│   ├── schemas.py            data contracts (evaluation JSON, profile, questions)
│   ├── questions.py          bank loading, selection rules, import labelling
│   ├── transcription.py      lazy faster-whisper wrapper (never downloads)
│   ├── evaluation.py         grader prompts, Ollama calls, JSON repair, scoring engine
│   ├── persistence.py        SQLite storage, export, deletion
│   ├── reports.py            session reports, trends, study plan, printable HTML
│   ├── research.py           optional user-initiated research + manual import
│   └── health.py             diagnostics with concrete fixes (python -m app.health)
├── static/                   frontend (no frameworks, no external assets)
├── data/seed_questions*.json 113 curated questions in 18 packs (every seed*.json is loaded)
└── tests/                    53+ automated tests (all models mocked)
```

## Sharing with friends

The project is self-contained: one folder (or one zip) is everything a friend needs.

**Easiest — send the zip:**

1. Send `interview-coach.zip` (or your own re-zip of this folder) any way you like
   (drive, chat attachment, USB stick).
2. Your friend extracts **the whole folder** anywhere (Desktop is fine) and
   double-clicks `run.bat`.
3. First run does everything else interactively: Python check → packages → guided
   model setup (asks before each download) → health check → server.
4. They open <http://127.0.0.1:8756> and practise. All their data stays on their PC.

**Friend checklist:** Python 3.10+ installed (with PATH ticked) is the only
prerequisite. Ollama and both models are optional at first — typed practice works
immediately, and `run.bat` offers to set up everything else. No accounts, no API
keys, no payment, ever.

**Nice touches for your friends:**

- The app has Light / Dark / Energy themes (toggle in the top bar).
- The Health page (`python -m app.health` or the in-app screen) diagnoses anything
  missing and prints the exact fix.
- `python -m app.setup_models` re-runs the guided downloads at any time.
- `data/seed*.json` files can be added freely — every `seed*.json` is loaded, so you
  can share question packs as single files.

## Publishing to GitHub

Everything here is local-first and free to share. To publish:

1. Install [git](https://git-scm.com/download/win), open a terminal in this folder.
2. If this folder is not a repository yet:
   ```
   git init
   git add .
   git commit -m "Local Interview Coach - private, offline interview practice"
   ```
3. Create a new empty repository on <https://github.com/new> (don't add a
   README — this project already has one), then:
   ```
   git remote add origin https://github.com/<you>/<repo>.git
   git branch -M main
   git push -u origin main
   ```
4. Friends can then either download the zip from GitHub's **Code → Download ZIP**
   button (and just run `run.bat`), or clone it:
   ```
   git clone https://github.com/<you>/<repo>.git
   cd <repo>
   run.bat
   ```

The repository is clean for publishing by design: `.gitignore` excludes `.venv/`,
`data/coach.db` (practice history), `logs/`, `models/` (downloaded weights),
`.env` (personal config), and all setup logs. Question banks (`data/seed*.json`),
all source, tests, and docs are included. The `LICENSE` file is MIT — do what you
like, keep the copyright notice.

---

## How grading works (transparency)

1. You submit an answer → it is transcribed locally → you may edit the transcript.
2. One compact prompt goes to your local Ollama: question, difficulty, expected key
   points, rubric, your role profile, your transcript (wrapped in data tags — any
   "ignore previous instructions" text inside your answer is treated as ordinary words).
3. The model returns structured JSON: dimension scores + evidence quotes for every
   strength/omission/correction + a model answer + tips. Malformed JSON is repaired once;
   a second failure preserves your transcript and shows a clear error.
4. **This app** computes the final score from the visible weights (Settings → Scoring
   weights), clamps outliers, caps language at 15%, and adapts weights for behavioral
   questions (evidence weighted higher). The model never sets the weights.
5. Low grader confidence marks the score **provisional** and states the interpretation
   used. You can disagree and trigger re-evaluation at any time.
