# Artisan Market Linkage App (CSE473 Group 6)

A mobile-first web app (PWA) that helps small Indian artisans sell online:

1. **Photo → product listing**: AI extracts visible attributes from a photo, asks the artisan for facts the photo can't show, and writes a grounded listing in English, Hindi and Punjabi.
2. **Buyer ↔ artisan negotiation assistant**: AI translates buyer messages and drafts replies, while a deterministic pricing engine enforces the artisan's price floor. Nothing is sent without the artisan's approval.

Stack: FastAPI + LangGraph + Gemini (`google-genai`) + Supabase on the backend; React + Vite + TypeScript + Tailwind installable PWA ("Kaarigar Connect") in `web/`. See [CLAUDE.md](CLAUDE.md) for the full spec.

## Repo layout

```
backend/    FastAPI app (app/), tests (tests/), requirements.txt
web/        React + Vite PWA (src/), Playwright test (e2e/), screenshots/
eval/       experiment scripts and results (later phase)
supabase/   schema.sql (tables + storage bucket)
```

## One-time Supabase setup

1. Create a project at <https://supabase.com>.
2. Open **SQL Editor → New query**, paste all of [supabase/schema.sql](supabase/schema.sql), and click **Run**.
   This creates the 6 tables and the public `product-images` storage bucket.
3. Under **Project Settings → API**, copy the **Project URL** and the **service_role** key. You'll need them for `.env`.

## Run the backend (Windows PowerShell)

Run all commands from the `backend` folder:

```powershell
cd backend
```

Create a virtual environment. Use the `py` launcher so you get the Windows Python (3.11+):

```powershell
py -m venv venv
```

Allow the activation script for this PowerShell window only (this doesn't change system settings):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Activate the venv. Your prompt should then start with `(venv)`:

```powershell
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

Create your `.env` from the template, then open it and fill in `GEMINI_API_KEY`, `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`:

```powershell
Copy-Item .env.example .env
```

Start the server:

```powershell
uvicorn app.main:app --reload
```

Then open <http://127.0.0.1:8000/health> (it should show `{"status":"ok"}`) or the interactive API docs at <http://127.0.0.1:8000/docs>.

## Run the tests

In a second PowerShell window, with the venv activated and inside `backend`:

```powershell
pytest
```

Unit tests never call Gemini or Supabase, so they pass without real keys. Tests marked `@pytest.mark.live` (added in later phases) are skipped by default. Run them with `pytest -m live`.

## Live checks and the catalog demo

With real keys in `backend/.env`, run from `backend` with the venv activated:

```powershell
python scripts\smoke_check.py
```

This checks Gemini, the `llm_calls` table and the image bucket (expect `3/3 checks passed`).

```powershell
python scripts\try_catalog.py
```

This runs analyze + generate with the `b0`, `b1` and `full` variants on `scripts\sample.jpg` and prints a comparison table. Pass your own photo path as the first argument. Each run creates draft products in Supabase.

```powershell
pytest -m live
```

This runs the live end-to-end catalog test.

```powershell
python scripts\try_negotiation.py
```

This runs a 5-turn English/Hinglish/Hindi/Punjabi negotiation (including a prompt-injection message) through the `n0`, `n1` and `n2` variants and prints the drafts, the pricing decision and the guard result side by side. It defaults to `--fake` (scripted fake LLM, in-memory DB, no quota used). Add `--live` to use real Gemini + Supabase (about 35-40 Gemini calls for all three variants; it creates test users, a product and conversations).

### Gemini model settings (`backend/.env`)

- `GEMINI_MODEL`: the main model.
- `GEMINI_FALLBACK_MODEL`: tried once if the main model fails all 3 attempts with 503/504 or a timeout. Each `llm_calls` row records the model actually used.
- `ALLOW_FALLBACK=false`: **set this for every experiment run** so all results come from one model.
- `GEMINI_TIMEOUT_S`: per-attempt timeout (default 60). It applies to Groq too.

### Second provider: Groq

Set `LLM_PROVIDER=groq` to serve all AI calls through Groq's OpenAI-compatible API (official `openai` SDK). Gemini stays available, so you can switch back at any time.

- `GROQ_API_KEY`: from <https://console.groq.com/keys>.
- **Routing:** Groq's rate limits are per model, so calls are split by whether they send a photo.
  - `GROQ_VISION_MODEL` (default `qwen/qwen3.8-27b`, the only generally available Groq model that reads images) serves calls that send a photo: `extract_attributes`, `b0_generate`, and `verify_grounding` for b0 only.
  - `GROQ_TEXT_MODEL` (default `openai/gpt-oss-120b`, production) serves every text-only call: `generate_listing`, `verify_grounding` (b1/full check against the extracted attributes, without the photo), `translate`, and all negotiation and reply-translation calls.
  - `GROQ_MODEL` is still accepted as the old name for the vision model.
- `GROQ_FALLBACK_MODEL` (default `openai/gpt-oss-20b`): tried once for text-only calls after a 503, a timeout or an exhausted per-minute limit. It is never used for photo calls.
- **Rate limits:**
  - A per-minute 429 (RPM, TPM or OTPM) is waited out, using `retry-after` or Groq's "try again in Xs" (at most `RATE_LIMIT_MAX_WAIT_S`, default 30 s), then retried.
  - A per-day 429 fails fast as `ai_quota`.
  - A 429 is never reported as "credits used up", even though Groq puts a billing link in it.
- **Pacing:** before each call, the app checks the tokens each model used in the last 60 s and waits if the call would exceed `GROQ_OTPM_BUDGET` (output tokens, vision model, default 900), `GROQ_TEXT_OTPM_BUDGET` (output tokens, text model, default off) or `GROQ_TPM_BUDGET` (all tokens, default 7200). Each node also has its own output-token ceiling, and reasoning is kept short (`reasoning_effort` "none" for Qwen, "low" for GPT-OSS). Generating a listing on the free tier can therefore take 1–2 minutes.
- `GROQ_VISION_MODELS` and `GROQ_JSON_SCHEMA_MODELS`: comma-separated capability lists from Groq's docs. Extend them if Groq adds models. Models not in the JSON-schema list use JSON-object mode, with the schema in the prompt and Pydantic validation.

Retries, fallback rules, error codes (`ai_credits_exhausted`, `ai_quota`, `ai_busy`), the daily cap and logging behave the same for both providers. Each `llm_calls` row records the `provider` and the exact model.

**Migration (once):** run [`supabase/migrations/002_provider.sql`](supabase/migrations/002_provider.sql) in the Supabase SQL Editor. It adds the `provider` column; until you run it, rows are still logged, just without the provider.

**Live check:** from `backend`, with the venv activated (makes 4 real Groq calls):

```powershell
python scripts\smoke_groq.py
```

**Experiments:** the provider and model can be chosen per run in code, independent of `.env`:

```python
from app import llm
with llm.overrides(provider="groq", model="qwen/qwen3.8-27b", allow_fallback=False):
    ...  # every LLM call in this block uses exactly that model
```

## Run the web app with the backend (Windows PowerShell)

You need Node.js 20.19 or newer. Use **two PowerShell windows**.

**Window 1: backend in fake-AI mode.** Fake mode makes no Gemini calls, so UI work costs no quota. Supabase is still used. From `backend`, with the venv activated:

```powershell
$env:LLM_MODE = "fake"; uvicorn app.main:app --reload
```

Leave out `$env:LLM_MODE = "fake";` (or open a fresh window) to use real Gemini. Fake replies are clearly marked (for example `[fake translation → en]`, `[हिन्दी] …`) and every fake call is logged in `llm_calls` with `model = 'fake'`, so it can never be mixed into experiment data.

**Window 2: frontend.** From `web`, the first time only:

```powershell
npm install
```

```powershell
Copy-Item .env.example .env
```

Then start the dev server:

```powershell
npm run dev
```

Open <http://localhost:5173>. Phone-sized layout: in the browser press F12, then Ctrl+Shift+M. For a demo on one device: create a seller, then use **Settings → Add another user** to create a buyer, and switch between them in **Settings**.

To open it on your phone (same Wi-Fi), run `npm run dev -- --host`, set `VITE_API_URL` in `web/.env` to `http://<your-PC-IP>:8000`, start the backend with `--host 0.0.0.0`, and add `http://<your-PC-IP>:5173` to `CORS_ORIGINS` in `backend/.env`.

### Build and end-to-end test

```powershell
npm run build
```

This type-checks and builds the PWA into `web/dist`.

```powershell
npm run test:e2e
```

This starts its own backend (fake AI, port 8001) and frontend (port 5174) and drives Microsoft Edge through: seller onboarding → add product → publish → buyer onboarding → offer → seller approves → buyer sees the reply → mock order. Screenshots are saved to `web/screenshots/`. Stop any server already using ports 8001/5174 first. The test creates real rows in your Supabase project; its users are named `E2E-…` so they can be cleaned up (see below).

```powershell
npm run test:pwa
```

This checks the **production build**:
- The service worker registers, the manifest and icons load, and the app shell works offline.
- No API response is ever cached.
- The wake-up flow works: a "Starting your app..." HTML page (with or without CORS headers) keeps the banner up until `/health` returns JSON. An API call that gets HTML is retried once. After 90 s the Retry button appears and works.

### Removing test data

From `backend` with the venv activated, first a dry run (shows what would be deleted, deletes nothing):

```powershell
python scripts\cleanup_test_data.py
```

Then really delete:

```powershell
python scripts\cleanup_test_data.py --yes
```

It only touches users whose names match the test patterns (`E2E-…`, `try_catalog script`, `try_negotiation seller (…)`, `buyer n0/n1/n2`, `Live Test`, and old e2e names like `Asha 123456`). Deleting a user also deletes their products, conversations, messages, orders and product photos.

## Deployment

The backend runs on **Voroa**: <https://kaarigar-api.onvoroa.com>. The frontend runs on **Vercel** (free). **Render** is documented below as the backup backend host. Everything deploys from GitHub, so push the repository first. Supabase stays as it is; make sure `supabase/schema.sql` has been run.

> **Keys:** `GEMINI_API_KEY` and `SUPABASE_SERVICE_KEY` go **only** into the backend host (Voroa, or Render if you use the backup). Never put them into Vercel: every `VITE_…` variable is built into the JavaScript that anyone can download.

### 1. Backend on Voroa (current)

The service uses these settings (the same on any host):

- **Repository / branch:** this repository, `main`
- **Root directory:** `backend`
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health check path:** `/health`
- **Python version:** 3.12 (from [`backend/.python-version`](backend/.python-version))
- **Environment variables:** every variable from the table below. `CORS_ORIGINS` must contain the Vercel URL.

Check it: <https://kaarigar-api.onvoroa.com/health> must show `{"status":"ok"}`. While the service is asleep, Voroa shows an HTML "Starting your app..." page instead. The web app recognises that page, shows "Waking up the server…" and continues once `/health` returns the JSON above.

### Backup: backend on Render

Use this if Voroa is unavailable. Afterwards, point `VITE_API_URL` on Vercel at the Render URL and redeploy the frontend.

1. Go to <https://dashboard.render.com>, sign in with GitHub.
2. Click **New +** → **Web Service** → choose your repository (click **Configure account** if it is not listed).
3. Fill in:
   - **Name:** `kaarigar-api` (your URL becomes `https://kaarigar-api.onrender.com`; if the name is taken, Render adds a suffix, so use the URL it shows you)
   - **Region:** Singapore
   - **Branch:** `main`
   - **Root Directory:** `backend`
   - **Runtime / Language:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type:** Free
4. Under **Environment Variables**, add every variable from the table below (for `CORS_ORIGINS` use `http://localhost:5173` for now; you change it after step 2).
5. Open **Advanced** and set **Health Check Path** to `/health`.
6. Click **Create Web Service** and wait until the log says **Live** (the first build takes a few minutes).
7. Open `https://<your-service>.onrender.com/health`. It must show `{"status":"ok"}`.

(Alternative: **New + → Blueprint** with this repository reads [`render.yaml`](render.yaml), which has the same settings; you still type the secret values.)

**Backend environment variables** (Voroa or Render):

| Variable | Value |
|---|---|
| `PYTHON_VERSION` | `3.12.6` (needed on Render; harmless elsewhere) |
| `LLM_MODE` | `live` |
| `GEMINI_API_KEY` | your Gemini key (secret) |
| `GEMINI_MODEL` | `gemini-3-flash-preview` |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.5-flash` |
| `ALLOW_FALLBACK` | `true` |
| `GEMINI_TIMEOUT_S` | `60` |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
| `SUPABASE_SERVICE_KEY` | Supabase **service_role** key (secret) |
| `CORS_ORIGINS` | your Vercel URL, e.g. `https://kaarigar-connect.vercel.app` (comma-separated if several) |
| `CORS_ORIGIN_REGEX` | optional, for Vercel preview links: `^https://kaarigar-connect-[a-z0-9-]+\.vercel\.app$` |
| `DAILY_LLM_CALL_LIMIT` | `300` (live Gemini calls per day, all users together; resets at midnight IST) |
| `AI_RATE_LIMIT_PER_MIN` | `10` (AI requests per minute per IP) |
| `MAX_UPLOAD_MB` | `8` |
| `TRUST_PROXY_HEADERS` | `true` (the host is behind a proxy; needed for per-IP limits) |

### 2. Frontend on Vercel

1. Go to <https://vercel.com/new>, sign in with GitHub, and **Import** your repository.
2. **Root Directory:** click **Edit** and choose `web`. The **Framework Preset** should say **Vite**. Leave the build settings alone ([`web/vercel.json`](web/vercel.json) sets them).
3. Open **Environment Variables** and add `VITE_API_URL` = `https://kaarigar-api.onvoroa.com` (no slash at the end; with the Render backup, use the Render URL).
4. Click **Deploy**. When it finishes, copy your URL (for example `https://kaarigar-connect.vercel.app`).
5. On the backend host (Voroa, or Render → your service → **Environment**), set `CORS_ORIGINS` to that Vercel URL and save (the backend restarts).
6. Open the Vercel URL. Create a seller, add a product, and refresh on a page like `/seller/inbox`: it must not show a 404.

`VITE_API_URL` is baked in at build time: if you change it, redeploy on Vercel (**Deployments** → **⋯** → **Redeploy**).

### Free-tier behaviour

- The free backend **goes to sleep** after a while without requests (Render: 15 minutes). While it starts, the host answers with an HTML "Starting your app..." page or not at all. The app only treats the server as awake when `/health` returns JSON `{"status":"ok"}`. Until then it shows "Waking up the server, this can take up to a minute…" and checks again every 3 seconds. An API call that gets HTML instead of JSON waits for the same wake-up and is then retried once. After 90 seconds without an answer, the banner shows "The server is not answering yet" with a **Retry** button.
- When the daily AI limit is reached, AI features answer "Daily AI limit reached, please try again tomorrow" until midnight India time. Browsing, chats and approving unedited replies keep working. Fake-mode calls never count.
- More than 10 AI requests per minute from one network get "Too many requests, wait a minute".

### Install the app on Android

1. Open the Vercel URL in **Chrome** on the phone.
2. Tap the **⋮** menu → **Add to Home screen** (on some phones: **Install app**) → **Install**.
3. Start Kaarigar Connect from the home screen icon: it opens full screen, like a normal app.

On iPhone: open the URL in **Safari** → **Share** → **Add to Home Screen**.

## Security

Real keys live only in `backend/.env` (local) and in the backend host's dashboard (Voroa, or Render as backup). `.env` is git-ignored. Never commit it.
