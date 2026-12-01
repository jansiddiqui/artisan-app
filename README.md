# Artisan Market Linkage App (CSE473 Group 6)

A mobile-first web app (PWA) that helps small Indian artisans sell online:

1. **Photo → product listing**: AI extracts visible attributes from a photo, asks the artisan for facts the photo can't show, and writes a grounded listing in English, Hindi and Punjabi.
2. **Buyer ↔ artisan negotiation assistant**: AI translates buyer messages and drafts replies, while a deterministic pricing engine enforces the artisan's price floor. Nothing is sent without the artisan's approval.

Stack: FastAPI + LangGraph + Gemini (`google-genai`) + Supabase on the backend; React + Vite PWA on the frontend (`web/`, coming in a later phase). See [CLAUDE.md](CLAUDE.md) for the full spec.

## Repo layout

```
backend/    FastAPI app (app/), tests (tests/), requirements.txt
web/        React + Vite PWA (later phase)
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

### Gemini model settings (`backend/.env`)

- `GEMINI_MODEL`: the main model.
- `GEMINI_FALLBACK_MODEL`: tried once if the main model fails all 3 attempts with 503/504 or a timeout. Each `llm_calls` row records the model actually used.
- `ALLOW_FALLBACK=false`: **set this for every experiment run** so all results come from one model.
- `GEMINI_TIMEOUT_S`: per-attempt timeout (default 60).

## Security

Real keys live only in `backend/.env`, which is git-ignored. Never commit it.
