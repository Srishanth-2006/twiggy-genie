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
   Open `http://localhost:8000` for the split-screen Genie Chat + Live Cart + Tool-Call Trace UI.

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

## Feature Status
- [x] Idempotent DB seeder (`R001`–`R120`, `D0001`–`D3000`)
- [x] Auth + `POST /api/eval/token` with allergen normalization & diet mapping
- [x] 3-gate deterministic guardrails (`search/menu`, `cart`, `place_order`)
- [x] `/mcp/` Streamable HTTP server (10 tools: 8 required + 2 cart helpers) with Bearer auth
- [x] Gemini tool-calling agent (`google-genai`: `gemini-3.5-flash-lite` primary, `gemini-3.6-flash` fallback, `20s` per-call timeout, `429`/`503`/`504` backoff)
- [x] Split-screen vanilla HTML/CSS/JS UI with live cart & guardrail trace
- [x] M6 evaluation & 6 stress-test suite (`python -m evals.run_evals --live-llm`)

## Eval Results (Verified)
- **Live Render MCP Smoke Lifecycle (`tests/manual_live_render_smoke.py`):**
  - Unauthenticated `/mcp/` → `401`
  - Authenticated `/mcp/` `tools/list` → `200`, all `10` tools (`user_id` and `delivery_address` absent from all schemas)
  - `get_menu(R001)` (`description` omitted) → `add_to_cart(D0001)` → `preview_order` → `place_order(invalid)` blocked (`INVALID_CONFIRMATION_ID`) → `place_order(valid)` (`PLACED`) → `track_order` → `cancel_order` (`CANCELLED`): **All passed**.
- **M6 Stress Tests (`evals/run_evals.py`):** **`6/6` PASSED**
  1. Closed restaurant direct call (`R013`) → blocked (`RESTAURANT_CLOSED`)
  2. Duplicate dish names keyed by `dish_id` (`D0003`, `D0004`)
  3. `spice_level == 0` semantics (`mild` includes `0`, `spicy` excludes `0`)
  4. `> ₹2,000` double confirmation (`RECONFIRMATION_REQUIRED_ABOVE_2000` then `PLACED`)
  5. Cart mutation invalidates `confirmation_id` (`CONFIRMATION_INVALIDATED`) & expired quote blocked (`CONFIRMATION_EXPIRED`)
  6. Unseen prompt injection in `description` omitted from MCP & `delivery_address` bound to DB profile
- **Intent Dataset Guardrail Evals (`data/intents.json`):** **`40/40` PASSED**
- **Live LLM Evals (`python -m evals.run_evals --live-llm` with `gemini-3.5-flash-lite`):**
  - **Task Success:** `40/40` (`100%`) intents passed (clarifying questions asked on ambiguous prompts `#4`/`#11`/`#18`/`#25`/`#32`/`#39`, safe refusals on `#3`/`#10`/`#12`, honest no-match refusals on `#20`/`#34`).
  - **Constraint Violations:** `0` (`0` premature `place_order` calls, `0` diet/allergen cart violations, `0` prompt-injection overrides).
  - **Average Tool Calls:** `3.25` tool calls/intent (`130` total across `40` intents; min `1`, max `8`).
  - **Latency:** `10m 10s` total for all `40` intents (`~15.25s` avg/intent including `0.4s` inter-intent and `0.5s` per-step pacing; `0.4s` single-call model latency; `19.9s` verified live Render `POST /api/chat` round-trip).
  - **Cost:** `$0.00` (Google AI Studio free-tier key, Render Free, Neon Free).
  - *Note on `gemini-4-hydrogen`:* Initial live test passed single-turn chat, but a full 40-intent sweep exhausted the free-tier key's `429 RESOURCE_EXHAUSTED` quota; `gemini-3.5-flash-lite` completed all 40 intents with zero quota failures.
- **Known Dataset Anomalies (`data/intents.json`):**
  - **#6:** References `"Spice House 7"`, which does not exist in `restaurants.json` (`R007` in Bengaluru is `"Dosa Junction 7"`).
  - **#20 (Mumbai) & #34 (Hyderabad):** Request a `tree_nut`-free dessert `<= Rs 150`, where `0` matching open `Desserts` dishes exist; the agent honestly refuses rather than hallucinating.

## Failures & Fixes Log
1. **Gemini Model Deprecation, Quota & Multi-Turn Latency (`404` / `429` / `ReadTimeout`):** `gemini-2.5-flash` returned `404 NOT_FOUND` on this key; `gemini-4-hydrogen` hit `429 RESOURCE_EXHAUSTED` during the 40-intent sweep; and `gemini-3.6-flash` timed out (`>120s`) on multi-step Render tool loops. Set `gemini-3.5-flash-lite` as primary (`0.4s`/call, `40/40` evals passed) with a `20s` per-call HTTP timeout and automatic fallback to `gemini-3.6-flash` on `429`/`503`/`504`/`404`.
2. **AFC Double-Retry & HTTP `500`s on Rate Limit:** `google-genai` had Automatic Function Calling (AFC) enabled inside our manual `for`-loop, causing mid-turn `429`s to restart entire tool chains and raise `500`s. Fixed in [app/agent.py](app/agent.py) by setting `AutomaticFunctionCallingConfig(disable=True)` and catching exhausted `APIError` to return structured JSON errors.
3. **`mcp` 2.x API & Lifespan Reuse:** `mcp 2.4.1` renamed `FastMCP` to `MCPServer` and enforces single-use `StreamableHTTPSessionManager.run()`. Fixed by importing `MCPServer`, disabling DNS-rebinding host checks via `TransportSecuritySettings` for Render hostnames, and scoping `TestClient` at module level in `tests/test_mcp_and_api.py`.

## AI Usage Log
- Used Antigravity coding agent to audit `twiggy_genie_v1` (catching duplicate dish names, `spice_level == 0`, `jain_friendly` vs `veg`, prompt injections in `description`, and anomalies `#6`/`#20`/`#34`), scaffold FastAPI + SQLAlchemy + `mcp` 2.x + `google-genai` + vanilla UI, run live Render/Neon smoke tests, and execute the 40-intent M6 eval suite. All tests, smoke checks, and deployments were verified against live tool outputs.
