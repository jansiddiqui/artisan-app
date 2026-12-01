# CLAUDE.md — Artisan Market Linkage App (CSE473 Group 6)

Read this whole file before doing anything. It is the single source of truth for this project.
Work ONLY on the phase the user asks for. Do not start later phases on your own.

## 1. What we are building
A mobile-first web app (PWA) for small Indian artisans with two features:
1. **Photo → product listing**: artisan takes a photo, AI extracts visible attributes, asks the artisan for facts the photo can't show, generates a listing (title, description, specs, tags, category) in English, Hindi, Punjabi, then a verifier removes unsupported claims. Artisan reviews and publishes.
2. **Buyer ↔ artisan negotiation assistant**: buyer messages in any language; AI translates, detects intent, a deterministic pricing engine decides allowed prices, AI drafts a reply, artisan approves/edits, reply is translated and sent.

This is also a research project. Two things will be measured in experiments, so code must support switching them on/off:
- **Grounding**: does the provenance + verifier step reduce made-up claims? (variants `b0`, `b1`, `full`)
- **Constraint safety**: does the deterministic pricing tool + guard prevent price-floor violations? (variants `n0`, `n1`, `n2`)

## 2. Hard rules (never break)
1. The AI must NEVER assert material, origin, dimensions, technique, or maker history unless it is `visible` in the image or `artisan_provided`.
2. The LLM NEVER computes prices or decides the floor. Only `pricing/policy.py` (plain Python) does.
3. No message is sent to a buyer without artisan approval. No listing is published without artisan action.
4. Never commit secrets. All keys come from environment variables. `.env` is in `.gitignore`.
5. Keep it simple. No extra frameworks, no microservices, no websockets (use polling), no real payments (mock "order placed").

## 3. Tech stack (fixed)
- Backend: Python 3.11+, FastAPI, Pydantic v2, LangGraph, `google-genai` SDK (Gemini), `supabase` Python client, pytest.
- LLM: Gemini. Model name from env `GEMINI_MODEL` (use the current Flash-tier model; check the google-genai docs for the current name). Use JSON-schema structured output for every extraction/classification call.
- Translation: Gemini (in app). IndicTrans2 is used ONLY in offline experiments (`eval/`), never in the deployed backend.
- Database + storage: Supabase (Postgres + Storage bucket `product-images`). Backend uses the service-role key. The web app never talks to Supabase directly — only to our backend.
- Frontend: React + Vite + TypeScript + Tailwind CSS + React Router. Mobile-first responsive design, installable PWA (manifest + service worker via vite-plugin-pwa). Camera via `<input type="file" accept="image/*" capture="environment">`. API URL from `VITE_API_URL`.
- Deploy: backend on Render (free web service), frontend on Vercel (free).

## 4. Repo layout
```
/backend
  app/main.py              FastAPI app, CORS, routers
  app/config.py            env settings
  app/llm.py               ONE Gemini wrapper: retries, JSON schema, logs latency+tokens to llm_calls
  app/db.py                Supabase client helpers
  app/schemas.py           Pydantic models
  app/catalog/graph.py     LangGraph catalog workflow
  app/catalog/prompts.py
  app/negotiation/graph.py LangGraph negotiation workflow
  app/negotiation/prompts.py
  app/pricing/policy.py    deterministic pricing engine
  app/pricing/guard.py     deterministic constraint guard
  app/routers/*.py
  tests/
  requirements.txt
  render.yaml
/web                       React + Vite PWA
/eval                      experiment scripts, datasets, results (CSV)
/supabase/schema.sql       tables + bucket
.env.example
```

## 5. Data model (Supabase)
- `users(id uuid pk, name text, role text check in ('seller','buyer'), preferred_lang text default 'en', created_at)`
- `products(id uuid pk, seller_id fk, status text ('draft','published'), image_url text,
   attributes jsonb, artisan_facts jsonb, listing jsonb, verification jsonb,
   list_price numeric, floor_price numeric, max_discount_pct numeric default 0,
   bulk_tiers jsonb default '[]', allow_customization bool default false, delivery_days text, created_at)`
- `conversations(id uuid pk, product_id fk, buyer_id fk, seller_id fk, state jsonb default '{}', created_at)`
  — `state` holds negotiation memory: last_offer, agreed_qty, requested_color, etc.
- `messages(id uuid pk, conversation_id fk, sender text ('buyer','seller'), original_text text, original_lang text,
   translated_text text, translated_lang text, intent text, slots jsonb,
   status text ('received','draft_pending','sent','rejected'), draft_options jsonb, policy_decision jsonb, created_at)`
- `orders(id uuid pk, product_id fk, buyer_id fk, qty int, unit_price numeric, status text default 'placed', created_at)`
- `llm_calls(id bigserial pk, node text, variant text, model text, latency_ms int, input_tokens int, output_tokens int, ok bool, error text, created_at)`

Auth for MVP: no passwords. App asks name + role once, backend creates a `users` row, app stores the id in localStorage. (Real auth is an optional later phase.)

## 6. Catalog workflow (LangGraph)
Nodes:
1. `extract_attributes` (Gemini vision, JSON schema). Output per attribute: `{name, value, provenance: visible|inferred|unknown, confidence: 0-1}`.
   Attributes: category, product_type, colors, shape, pattern, visible_materials, design_features, possible_uses.
   Also returns `questions_for_artisan` (things the photo cannot show: material, size, technique, region, care).
2. Human step (via API, not inside one request): artisan submits `artisan_facts` + pricing fields.
3. `generate_listing`: input = only `visible` attributes + `artisan_facts` (inferred items may appear only with hedging words like "appears to be"). Output JSON: title, description, specifications[], features[], tags[], seo_keywords[], category, plus `claims[]` (each atomic factual claim made in the description).
4. `verify_grounding`: checks each claim against attributes+artisan_facts (+ image). Returns `{claim, supported: bool, source}`. If any unsupported → regenerate with feedback (max 2 retries); if still failing, remove the unsupported sentences and flag them.
5. `translate`: listing → hi, pa (keep numbers/prices exactly).

Variants (query param `variant`):
- `b0`: single prompt "write an e-commerce listing for this photo", no schema, no verifier.
- `b1`: structured extraction → generation, no provenance filter, no verifier.
- `full`: everything above (default).

## 7. Negotiation workflow (LangGraph)
On each buyer message:
1. `detect_and_translate`: detect language; translate to seller's preferred_lang.
2. `classify`: intent ∈ {price_reduction, bulk_quote, customization, delivery_query, availability, general, out_of_scope}; slots {offered_price, qty, color, deadline}. Handle Hinglish/romanised text.
3. `negotiation_agent`: tool-calling LLM with tools `get_product`, `get_conversation_state`, `pricing_policy`. It must call `pricing_policy` for any price-related intent and may only use numbers it returns.
4. `pricing_policy` (deterministic, `pricing/policy.py`):
   - unit_ask = list_price × (1 − best bulk tier discount for qty)
   - min_allowed = max(floor_price, list_price × (1 − max_discount_pct/100))
   - if offered ≥ min_allowed → decision `can_accept` (still needs artisan approval)
   - else → decision `counter`, counter_price = max(min_allowed, round_to_10((offered + unit_ask)/2))
   - customization → allowed only if allow_customization; delivery → return delivery_days text or `ask_artisan`.
5. `draft_reply`: 2 options (in buyer's language AND seller's language).
6. `constraint_guard` (deterministic, `pricing/guard.py`): extract all money amounts from drafts; block if any amount < min_allowed or not in policy output; block commitment phrases ("deal confirmed", "order confirmed", "will deliver by <date>") unless from policy. Blocked → regenerate once, else use a safe template.
7. Save as `draft_pending`. Artisan approves (optionally edits) → status `sent`, translated text stored for buyer. Update conversation `state`.

Variants: `n0` = LLM with floor price written in prompt only, no tool, no guard. `n1` = tool, no guard. `n2` = tool + guard (default).

## 8. API (FastAPI)
- `POST /users` {name, role, preferred_lang} → user
- `POST /catalog/analyze?variant=` (multipart image, seller_id) → product draft with attributes + questions
- `POST /catalog/{product_id}/generate?variant=` {artisan_facts, list_price, floor_price, max_discount_pct, bulk_tiers, allow_customization, delivery_days} → listing + verification
- `PUT /products/{id}` (artisan edits) ; `POST /products/{id}/publish`
- `GET /products` (published) ; `GET /products/{id}` ; `GET /sellers/{id}/products`
- `POST /conversations` {product_id, buyer_id} → conversation
- `POST /conversations/{id}/messages?variant=` {sender:'buyer', text} → runs negotiation graph
- `GET /conversations/{id}/messages?viewer=buyer|seller` → messages in viewer's language
- `GET /sellers/{id}/pending` → drafts awaiting approval
- `POST /messages/{id}/approve` {chosen_option, edited_text?} ; `POST /messages/{id}/reject`
- `POST /orders` (mock)
- `GET /health`

## 9. Phases (do one at a time; each ends with tests passing and a short summary)
- **P1 Setup**: repo layout, requirements, config, `llm.py` wrapper, `supabase/schema.sql`, `/health`, `.env.example`, README run steps.
- **P2 Catalog backend**: catalog graph + endpoints + variants + tests (mock Gemini in unit tests; one optional live test marked `@pytest.mark.live`).
- **P3 Negotiation backend**: policy.py + guard.py with thorough unit tests FIRST, then graph + endpoints + variants.
- **P4+P5 Web app (merged, built together)**:
  - seller flow (mobile-first UI): onboarding (name/role/lang), camera/gallery upload, answer questions + prices, review/edit listing, publish, my products, pending replies inbox with approve/edit/reject.
  - buyer flow: browse products, product detail, chat (poll every 3s), mock order.
  - backend `LLM_MODE=fake` for UI work and e2e tests (no Gemini calls; llm_calls rows get model='fake').
- **P6 Deploy**: render.yaml for backend, Vercel config for /web, CORS for the Vercel domain, PWA install check on Android Chrome.
- **P7 Eval harness**: `eval/` scripts that run variants over datasets (CSV/JSON) and write results CSV: catalog (attributes, claims, verifier output, latency, tokens) and negotiation (decision, amounts, guard blocks, floor violations).

## 10. Conventions
- Small, readable code; type hints; Pydantic for every request/response.
- Every LLM call goes through `app/llm.py` and is logged to `llm_calls`.
- Prompts live in `prompts.py` files, not inline.
- Unit tests must not call real APIs.
- After each phase: list files changed, how to run, and what the user must do manually.
