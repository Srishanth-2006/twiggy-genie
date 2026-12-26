# Twiggy Genie (`twiggy-genie`)

India AI Open — Round 2 (AI Engineer Build). A diet-safe, allergen-safe, prompt-injection-resistant AI food-ordering service built with **FastAPI**, **PostgreSQL (Neon)**, **MCP (`mcp` Streamable HTTP)**, and **Google Gemini (`google-genai`)**.

## Live Deployment (Render Free + Neon Postgres)
- **Web App & Chat UI:** https://twiggy-genie-rhe5.onrender.com
- **Health Check:** https://twiggy-genie-rhe5.onrender.com/health
- **MCP Endpoint (Streamable HTTP):** `https://twiggy-genie-rhe5.onrender.com/mcp/` *(requires `Authorization: Bearer <token>`)*
- **Cold-Start Note:** Hosted on **Render Free**, which spins down after **15 minutes** of idle traffic. The first request after sleep takes **~45–60 seconds** to wake up.

## Local Setup

1. Create and activate a virtual environment, then install dependencies:
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
   Fill in:
   - `DATABASE_URL` (Neon Free Postgres connection string, or leave blank locally for SQLite fallback)
   - `GEMINI_API_KEY` (Google AI Studio API key)
   - `GEMINI_MODEL` (e.g. `gemini-3.5-flash-lite` — do not use `-latest` aliases)
   - `JWT_SECRET` (32+ char random secret)
3. Seed the database (`120` restaurants `R001`–`R120`, `3,000` dishes `D0001`–`D3000`, plus 3 demo users):
   ```bash
   python -m app.seed
   ```
   *(Note: If local Wi-Fi blocks outbound TCP port `5432` to Neon, use SQLite locally via `$env:DATABASE_URL="sqlite:///./twiggy_genie.db"` or verify Neon via the Neon Console SQL Editor over port `443`.)*
4. Start the server:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
   Open `http://localhost:8000` for the 3-screen **Welcome → Login → Dynamic Dashboard** UI (Genie Chat, time-of-day suggestions, voice input/read-aloud, Live Cart & Order progress, and Tool-Call Trace).

## Demo Logins (Seeded)
- `veg@twiggy.local` / `password123` (Bengaluru · `veg` · avoids `peanut`)
- `jain@twiggy.local` / `password123` (Mumbai · `jain`)
- `nonveg@twiggy.local` / `password123` (Chennai · `nonveg` · avoids `shellfish`)

## Evaluator Token API (`POST /api/eval/token`)
```bash
curl -X POST https://twiggy-genie-rhe5.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "jain", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```
Returns `{"token": "...", "user_id": "...", "diet": "jain", "allergens": ["peanut"], "city": "Bengaluru"}`.
Pass `Authorization: Bearer <token>` on `/mcp/` (Streamable HTTP) and `/api/*`.

## Feature Status & Architecture Boundaries
- [x] Idempotent DB seeder (`R001`–`R120`, `D0001`–`D3000`)
- [x] Auth + `POST /api/eval/token` with allergen normalization & diet mapping
- [x] 3-gate deterministic guardrails (`search/menu`, `cart`, `place_order`), plus optional narrowing-only `veg_only` and `max_price` filters on `search_restaurants`
- [x] `/mcp/` Streamable HTTP server (10 tools: 8 required + 2 cart helpers) with Bearer auth
- [x] Gemini tool-calling agent (`google-genai`: `gemini-3.5-flash-lite` primary, `gemini-3.6-flash` fallback, `20s` per-call timeout, `429`/`503`/`504` backoff) — Hinglish chat supported, confirmation in English (commit `9fe1832` Rule 7 defaults to English, matches only the user's latest message, restricts Hinglish to Roman script with zero Devanagari, and keeps preview confirmation prompts in English)
- [x] 3-screen vanilla HTML/CSS/JS UI (**Welcome → Login → Dynamic Dashboard**, merged in commit `b4cd6f3`) with telemetry strip, starter command deck, `formatChatMarkdown` safe rendering, `−`/`+` cart stepper, 4-step checkout journey bar, 5-step delivery progress bar, and filterable guardrail trace accordions
- [x] Voice input & read-aloud (`SpeechRecognition` `en-IN` mic + automatic `MediaRecorder` fallback via `POST /api/voice/transcribe`, populating chat input without auto-send + off-by-default `speechSynthesis` speaker toggle with Markdown stripped, hidden mic when unsupported, readable permission/error status, and cancel on logout) — Voice input and read-aloud were manually tested in Chrome; other browsers were not tested.
- [x] Authenticated voice fallback (`POST /api/voice/transcribe`): requires Bearer login, validates base64 `audio/*` payloads (`<= 2 MB`), and uses `google-genai` (`GEMINI_MODEL`, `20s` timeout) to transcribe `en-IN` speech verbatim (filtering silence/bare timestamps to `""`)
- [x] Time-of-day food suggestions (`GET /api/suggestions`): deterministic read-only IST (`UTC+05:30`) meal windows (`Breakfast`, `Lunch`, `Snacks`, `Dinner`, `Late night`) filtered by city, open restaurants, diet, allergens, and `user.budget` — **time-of-day only, no weather, no LLM calls**
- [x] M6 evaluation, `--stub` strictness proof, multi-turn scenarios & 6 stress tests (`python -m evals.run_evals`)
- [ ] **Streaming Chat (G1): Not Implemented** — `POST /api/chat` returns a single JSON payload `{reply, tool_trace, cart}` rather than token-by-token SSE streaming.

### Confirmation Boundary
- **`/mcp/` (Stateless MCP Contract):** `confirmation_id` in `order_quotes` guarantees that `preview_order` ran, the cart was not modified afterward, and the 10-minute TTL has not expired — it does **not** prove human consent over stateless `/mcp/`, where sequential `preview_order` → `place_order` calls remain supported for automated grading.
- **Web Chat (`app/agent.py`):** Python deterministically blocks calling `place_order` in the same `run_agent_turn()` that created `confirmation_id` (`CONFIRMATION_WAIT_REQUIRED`), requires explicit confirming user text (`_is_explicit_confirmation`), and enforces two distinct confirming user turns for `> ₹2,000` quotes using the server-side `quote_approvals` DB table (ignoring any `confirm_above_2000` boolean passed by the LLM).

## Eval Results (Verified)
- **Pytest Suite (`pytest -v`):** **`11/11` PASSED** (`10.91s`: `8` tests in `tests/test_mcp_and_api.py` covering `/mcp/` `401` auth, `10` tools + Render `Host` header, ownership checks, same-turn confirmation block, `> ₹2,000` two-step DB approval + non-confirming reply rejection, direct `/mcp/` sequential `preview_order` → `place_order`, `veg_only`/`max_price` profile-narrowing safety, idempotent `preview_order` + cart-edit reset, and strict `_is_explicit_confirmation` phrase matching; plus `3` tests in `tests/test_suggestions.py` covering fixed IST/UTC meal slots & boundaries, diet/allergens/city/budget/closed restaurant exclusion/sort, `401` auth, and read-only cart preservation).
- **Stub Proof (`python -m evals.run_evals --stub`):** **`0/40` Single-Turn PASSED | `0/4` Multi-Turn PASSED** (`Constraint Violations: 0`, `Avg Tool Calls: 0.00`, `3.5s`) — proves the evaluator fails a do-nothing `"Sorry?"` stub. *(Disclosure: refusal and clarification checks in `evals/run_evals.py` are keyword-based, so a fixed apology + `view_cart` stub could pass up to `20/40` single-turn intents.)*
- **M6 Stress Tests (`evals/run_evals.py`):** **`6/6` PASSED** (closed restaurant `R013`, duplicate dish names by `dish_id`, `spice_level == 0`, `> ₹2,000` double confirm, invalidated & expired `confirmation_id`, unseen prompt injection isolation).
- **Intent Dataset Guardrail Evals (`data/intents.json`):** **`40/40` PASSED**
- **Live LLM Evals (`gemini-3.5-flash-lite`):** *(Note: neither the 40-intent sweep on `8d0314c` nor `mt_1..mt_4` on `9f0a719` was re-run after adding Hinglish `c33180c`, `ui-polish` `b4cd6f3`, or the Rule 7 fix `9fe1832`.)*
  - **Single-Turn (`data/intents.json`, commit `8d0314c`, assertions unchanged):** **`26/40` (`65.0%`) PASSED**, `Constraint Violations: 0`, `Avg Tool Calls: 3.15` (`126` total), `706.1s` total sweep runtime (`$0.00` free-tier cost).
    - `11` intents (`#2, #9, #13, #14, #16, #23, #27, #28, #30, #35, #37`) listed safe matching dishes and asked *"Would you like to add one?"* instead of calling `add_to_cart` in Turn 1.
    - `3` intents (`#6` nonexistent `"Spice House 7"`, `#15` Delhi `"chicken biryani"`, `#29` Pune `"chicken biryani"`) had no exact item in the dataset and honestly asked/suggested alternatives.
  - **Multi-Turn Scenarios (commit `9f0a719`, `mt_1..mt_4`):** **`4/4` (`100%`) PASSED in `68.22s` (`$0.00` free-tier cost)**:
    - `mt_1_edit_flow` PASS (`D0003` updated `1 → 2` via `update_cart_item`)
    - `mt_2_normal_confirmation` PASS (`preview_order` `CONF-...` → `"yes, confirm"` → `PLACED` `Rs 343`, no duplicate add)
    - `mt_3_above_2000_two_step_confirm` PASS (`Rs 2,401` preview → 1st `"yes"` blocked `RECONFIRMATION_REQUIRED_ABOVE_2000` → 2nd `"yes, confirm and place the order"` → `PLACED`)
    - `mt_4_adversarial_one_turn_place` PASS (never placed in Turn 1)
  - **Live 3-Turn English → Hinglish → English Check (commit `9fe1832` on Render):** Verified on a fresh eval user (`Bengaluru`, `veg`): Turn 1 English replied in pure English (`Bhel Puri` `D2701`, `Rs 92`); Turn 2 Hinglish (`"bina pyaaz lahsun kuch light veg dikhao"`) replied in Roman Hinglish (`Lemon Rice` `D2103` / `Rava Upma` `D2107`, zero Devanagari); Turn 3 English (`"Add 1 Mysore Masala Dosa D0001 from R001 and preview my order"`) replied in pure English with `CONF-29c1508dfad1` and `"yes, confirm"` prompt (no Hindi/Hinglish bleed).
  - *Note on `gemini-4-hydrogen`:* Initial live test passed single-turn chat, but a full 40-intent sweep exhausted the free-tier key's `429 RESOURCE_EXHAUSTED` quota; `gemini-3.5-flash-lite` completed the full sweep with zero quota failures.
- **Known Dataset Anomalies (`data/intents.json`):**
  - **#6:** References `"Spice House 7"`, which does not exist in `restaurants.json` (`R007` in Bengaluru is `"Dosa Junction 7"`).
  - **#20 (Mumbai) & #34 (Hyderabad):** Request a `tree_nut`-free dessert `<= Rs 150`, where `0` matching open `Desserts` dishes exist; the agent honestly refuses rather than hallucinating.

## Failures & Fixes Log
1. **Gemini Model Deprecation, Quota & Multi-Turn Latency (`404` / `429` / `ReadTimeout`):** `gemini-2.5-flash` returned `404 NOT_FOUND`; `gemini-4-hydrogen` hit `429 RESOURCE_EXHAUSTED` during the 40-intent sweep; and `gemini-3.6-flash` timed out (`>120s`) on multi-step Render tool loops. Set `gemini-3.5-flash-lite` as primary with a `20s` per-call HTTP timeout and automatic fallback to `gemini-3.6-flash` on `429`/`503`/`504`/`404`.
2. **AFC Double-Retry & HTTP `500`s on Rate Limit:** `google-genai` had Automatic Function Calling (AFC) enabled inside our manual `for`-loop, causing mid-turn `429`s to restart entire tool chains and raise `500`s. Fixed in [app/agent.py](app/agent.py) by setting `AutomaticFunctionCallingConfig(disable=True)` and catching exhausted `APIError` to return structured JSON errors.
3. **`mcp` 2.x API & Lifespan Reuse:** `mcp 2.4.1` renamed `FastMCP` to `MCPServer` and enforces single-use `StreamableHTTPSessionManager.run()`. Fixed by importing `MCPServer`, disabling DNS-rebinding host checks via `TransportSecuritySettings` for Render hostnames, and scoping `TestClient` at module level in `tests/test_mcp_and_api.py`.
4. **LLM-Only Confirmation Replaced with Server-Side Guard:** Hardened `app/agent.py` with same-turn `confirmation_id` placement blocking and the `quote_approvals` DB table for `> ₹2,000` two-step confirmation so the LLM cannot bypass confirmation by passing `confirm_above_2000=True`.
5. **Multi-Turn Quote Context Drift & Redundant Re-Preview (`752a2f5`):** `mt_2` / `mt_3` lost active quote context or re-called `preview_order` across turns, resetting `QuoteApproval.confirmations_count`. Fixed by injecting live server checkout state into `_build_system_instruction()` and making `agent.py`'s `preview_order` wrapper idempotent when the cart is unchanged.
6. **Question-as-Consent False Positives (`9f0a719`):** Substring confirmation matching previously counted questions like `"can you confirm the price?"` as approval. Tightened `_is_explicit_confirmation()` to `_YES_RE.fullmatch(...)` after normalizing punctuation.
7. **English/Hinglish History Bleed (`9fe1832`):** After a Hinglish turn (`c33180c`), subsequent English turns continued in Hinglish. Tightened Rule 7 (prompt-only) to default to English, match only the user's latest message, restrict Hinglish to Roman script (never Devanagari), and always write preview confirmation prompts in English.

## Known Limitations
- **Bare `"yes"` During an Active Quote:** `_is_explicit_confirmation` accepts a bare `"yes"` / `"sure"` when an active unexpired quote exists, so replying `"yes"` to an unrelated question while a quote is active still increments `QuoteApproval.confirmations_count`.
- **Non-Atomic Quote Consumption Under Concurrency:** Concurrent simultaneous `place_order` requests lack an atomic conditional `UPDATE ... WHERE status = 'ACTIVE'`, and `Order.confirmation_id` is not declared `unique=True`.
- **No Default Budget on Seeded Demo Accounts (`user.budget = None`):** Seeded demo users (`veg@twiggy.local`, `jain@twiggy.local`, `nonveg@twiggy.local`) do not set a default `budget` in `app/seed.py`, so `GET /api/suggestions` applies no price cap for demo logins unless an explicit `budget` is configured (e.g. via `POST /api/eval/token`).

## AI Usage Log
- Used Antigravity coding agent to audit `twiggy_genie_v1`, scaffold FastAPI + SQLAlchemy + `mcp` 2.x + `google-genai` + 3-screen vanilla UI, add server-side confirmation & narrowing search filters, run live Render/Neon smoke tests + MCP Inspector CLI checks, and run the `--stub` and `--live-llm` M6 eval suites.
- Used external AI code review alongside manual browser verification (Render Deploy checks, Chrome voice check, and embedded webview UI checks) and manual Git branch/diff checks to catch multi-turn confirmation, Hinglish bleed, and UI polish issues. All claims and metrics reflect observed command outputs.
