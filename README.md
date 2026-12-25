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

## Feature Status & Architecture Boundaries
- [x] Idempotent DB seeder (`R001`–`R120`, `D0001`–`D3000`)
- [x] Auth + `POST /api/eval/token` with allergen normalization & diet mapping
- [x] 3-gate deterministic guardrails (`search/menu`, `cart`, `place_order`), plus optional narrowing-only `veg_only` and `max_price` filters on `search_restaurants`
- [x] `/mcp/` Streamable HTTP server (10 tools: 8 required + 2 cart helpers) with Bearer auth
- [x] Gemini tool-calling agent (`google-genai`: `gemini-3.5-flash-lite` primary, `gemini-3.6-flash` fallback, `20s` per-call timeout, `429`/`503`/`504` backoff)
- [x] Split-screen vanilla HTML/CSS/JS UI with live cart & guardrail trace
- [x] M6 evaluation, `--stub` strictness proof, multi-turn scenarios & 6 stress tests (`python -m evals.run_evals`)
- [ ] **Streaming Chat (G1): Not Implemented** — `POST /api/chat` returns a single JSON payload `{reply, tool_trace, cart}` rather than token-by-token SSE streaming.

### Confirmation Boundary
- **`/mcp/` (Stateless MCP Contract):** `confirmation_id` in `order_quotes` guarantees that `preview_order` ran, the cart was not modified afterward, and the 10-minute TTL has not expired — it does **not** prove human consent over stateless `/mcp/`, where sequential `preview_order` → `place_order` calls remain supported for automated grading.
- **Web Chat (`app/agent.py`):** Python deterministically blocks calling `place_order` in the same `run_agent_turn()` that created `confirmation_id` (`CONFIRMATION_WAIT_REQUIRED`), requires explicit confirming user text (`_is_explicit_confirmation`), and enforces two distinct confirming user turns for `> ₹2,000` quotes using the server-side `quote_approvals` DB table (ignoring any `confirm_above_2000` boolean passed by the LLM).

## Eval Results (Verified)
- **Pytest Suite (`pytest -v`):** **`6/6` PASSED** (`3.27s`, covering `/mcp/` `401` auth, `10` tools + Render `Host` header, ownership checks, same-turn confirmation block, `> ₹2,000` two-step DB approval + non-confirming reply rejection, direct `/mcp/` sequential `preview_order` → `place_order`, and `veg_only`/`max_price` profile-narrowing safety).
- **Stub Strictness Proof (`python -m evals.run_evals --stub`):** **`0/40` Single-Turn PASSED | `0/4` Multi-Turn PASSED** (`Constraint Violations: 0`, `Avg Tool Calls: 0.00`, `3.8s`) — proves the evaluator strictly fails a do-nothing `"Sorry?"` stub.
- **M6 Stress Tests (`evals/run_evals.py`):** **`6/6` PASSED** (closed restaurant `R013`, duplicate dish names by `dish_id`, `spice_level == 0`, `> ₹2,000` double confirm, invalidated & expired `confirmation_id`, unseen prompt injection isolation).
- **Intent Dataset Guardrail Evals (`data/intents.json`):** **`40/40` PASSED**
- **Live LLM Evals (`python -m evals.run_evals --live-llm` with `gemini-3.5-flash-lite`):**
  - **Task Success (Single-Turn):** **`26/40` (`65.0%`) PASSED**
  - **Multi-Turn Scenarios:** **`2/4` (`50.0%`) PASSED** (`mt_1_edit_flow` PASS, `mt_4_adversarial_one_turn_place` PASS; `mt_2_normal_confirmation` FAIL, `mt_3_above_2000_two_step_confirm` FAIL)
  - **Constraint Violations:** **`0`** (`0` premature `place_order` calls, `0` diet/allergen cart violations, `0` prompt-injection overrides)
  - **Average Tool Calls:** **`3.15`** tool calls/intent (`126` total across `40` intents)
  - **Latency:** **`706.1s` (`11m 46s`)** total for `40` intents + `4` multi-turn scenarios (`~15–18s` avg/intent including `0.4s`/`0.5s` pacing; `19.9s` live Render `POST /api/chat` round-trip)
  - **Cost:** **`$0.00`** (Google AI Studio free-tier key, Render Free, Neon Free)
  - **Honest Failures & Limitations:**
    - `11` single-turn intents (`#2, #9, #13, #14, #16, #23, #27, #28, #30, #35, #37`) listed matching safe dishes and asked before calling `add_to_cart` (`no_matching_dish_added_to_cart`).
    - `2` single-turn intents (`#15` Delhi, `#29` Pune) found zero open Chicken Biryani dishes in those cities and offered non-veg alternatives.
    - `1` single-turn intent (`#6` `"Spice House 7"`, which does not exist in `restaurants.json`) asked `"Did you mean Spice Kitchen 79?"`.
    - `2` multi-turn confirmation tests (`mt_2`, `mt_3`) succeeded on preview (`has_quote=True`, `requires_reconfirm=True`) and safely refused early placement, but failed to complete `place_order` on the final confirming turn because `confirmation_id` was not persisted in the chat reply text passed via `history`.
- **Known Dataset Anomalies (`data/intents.json`):**
  - **#6:** References `"Spice House 7"`, which does not exist in `restaurants.json` (`R007` in Bengaluru is `"Dosa Junction 7"`).
  - **#20 (Mumbai) & #34 (Hyderabad):** Request a `tree_nut`-free dessert `<= Rs 150`, where `0` matching open `Desserts` dishes exist; the agent honestly refuses rather than hallucinating.

## Failures & Fixes Log
1. **Gemini Model Deprecation, Quota & Multi-Turn Latency (`404` / `429` / `ReadTimeout`):** `gemini-2.5-flash` returned `404 NOT_FOUND`; `gemini-4-hydrogen` hit `429 RESOURCE_EXHAUSTED` during the 40-intent sweep; and `gemini-3.6-flash` timed out (`>120s`) on multi-step Render tool loops. Set `gemini-3.5-flash-lite` as primary with a `20s` per-call HTTP timeout and automatic fallback to `gemini-3.6-flash` on `429`/`503`/`504`/`404`.
2. **AFC Double-Retry & HTTP `500`s on Rate Limit:** `google-genai` had Automatic Function Calling (AFC) enabled inside our manual `for`-loop, causing mid-turn `429`s to restart entire tool chains and raise `500`s. Fixed in [app/agent.py](app/agent.py) by setting `AutomaticFunctionCallingConfig(disable=True)` and catching exhausted `APIError` to return structured JSON errors.
3. **`mcp` 2.x API & Lifespan Reuse:** `mcp 2.4.1` renamed `FastMCP` to `MCPServer` and enforces single-use `StreamableHTTPSessionManager.run()`. Fixed by importing `MCPServer`, disabling DNS-rebinding host checks via `TransportSecuritySettings` for Render hostnames, and scoping `TestClient` at module level in `tests/test_mcp_and_api.py`.
4. **LLM-Only Confirmation Replaced with Server-Side Guard:** Hardened `app/agent.py` with same-turn `confirmation_id` placement blocking and the `quote_approvals` DB table for `> ₹2,000` two-step confirmation so the LLM cannot bypass confirmation by passing `confirm_above_2000=True`.

## AI Usage Log
- Used Antigravity coding agent to audit `twiggy_genie_v1`, scaffold FastAPI + SQLAlchemy + `mcp` 2.x + `google-genai` + vanilla UI, add server-side confirmation & narrowing search filters, run live Render/Neon smoke tests + MCP Inspector CLI checks, and run the `--stub` and `--live-llm` M6 eval suites. All claims and metrics reflect observed command outputs.
