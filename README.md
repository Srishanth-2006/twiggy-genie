# Twiggy Genie (`twiggy-genie`)

India AI Open — Round 2 (AI Engineer Build). A diet-safe, allergen-safe, prompt-injection-resistant AI food-ordering service built with **FastAPI**, **PostgreSQL (Neon)**, **MCP (`mcp` Streamable HTTP)**, and **Google Gemini (`google-genai`)**.

## Setup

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
   - `GEMINI_MODEL` (e.g. `gemini-4-hydrogen` — do not use `-latest` aliases)
   - `JWT_SECRET` (32+ char random secret)
3. Seed the database (`120` restaurants `R001`–`R120`, `3,000` dishes `D0001`–`D3000`, plus 3 demo users):
   ```bash
   python -m app.seed
   ```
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
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "jain", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```
Returns `{"token": "...", "user_id": "...", "diet": "jain", "allergens": ["peanut"], "city": "Bengaluru"}`.
Use `Authorization: Bearer <token>` on `/mcp` (Streamable HTTP) and `/api/*`.

## Feature Status
- [x] Idempotent DB seeder (`R001`–`R120`, `D0001`–`D3000`)
- [x] Auth + `POST /api/eval/token` with allergen normalization & diet mapping
- [x] 3-gate deterministic guardrails (`search/menu`, `cart`, `place_order`)
- [x] `/mcp` Streamable HTTP server (10 tools: 8 required + 2 cart helpers) with Bearer auth
- [x] Gemini tool-calling agent (`google-genai`) with `429` exponential backoff
- [x] Split-screen vanilla HTML/CSS/JS UI with live cart & guardrail trace
- [x] M6 evaluation & 6 stress-test suite (`python -m evals.run_evals`)

## Eval Results (Placeholder — Update After Running `--live-llm`)
- Deterministic Guardrails & 6 Stress Tests: run `python -m evals.run_evals`
- Live Gemini End-to-End (`intents.json`): run `python -m evals.run_evals --live-llm`

## AI Usage Log (Placeholder)
- Document prompts, architecture decisions, and manual verification steps here before final submission.
