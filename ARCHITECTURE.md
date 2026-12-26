# Twiggy Genie — Architecture

## System Overview

```mermaid
flowchart LR
    UI["3-Screen UI: Welcome -> Login -> Dashboard (app/static/)"] -->|REST + Bearer JWT| API["FastAPI (app/main.py)"]
    Eval["Grader / MCP Client"] -->|POST /api/eval/token| API
    Eval -->|Streamable HTTP + Bearer JWT| MCP["/mcp ASGI Middleware + MCPServer (app/mcp_server.py)"]
    API -->|/api/chat| Agent["Gemini Agent (app/agent.py)"]
    API -->|GET /api/suggestions| Suggestions["Time-of-Day Suggestions (app/suggestions.py)"]
    API -->|POST /api/voice/transcribe| Voice["Gemini Audio Transcription (google-genai)"]
    Agent -->|Same tool logic| Services["Commerce Services (app/services.py)"]
    MCP --> Services
    API --> Services
    Suggestions --> Guardrails["3-Gate Deterministic Guardrails (app/guardrails.py)"]
    Services --> Guardrails
    Guardrails --> DB[("Neon Postgres / SQLite (app/models.py)")]
```

## Database Schema (`app/models.py`)
- **`users`**: `id`, `email`, `password_hash`, `name`, `diet` (`veg` | `jain` | `eggetarian` | `nonveg`), `allergens` (JSON list), `city`, `delivery_address`, `lat`, `lng`, `budget`, `is_eval`, `created_at`.
- **`restaurants`**: `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` (`1–3`).
- **`dishes`**: `id` (`D0001`–`D3000`), `restaurant_id` (FK), `name`, `veg_type` (`veg` | `egg` | `nonveg`), `jain_friendly`, `spice_level` (`0–5`), `allergens` (JSON list), `price`, `prep_minutes`, `rating`.
- **`cart_items`**: `id`, `user_id` (FK), `dish_id` (FK), `quantity`, unique `(user_id, dish_id)`.
- **`order_quotes`**: `confirmation_id` (PK), `user_id`, `restaurant_id`, `items_snapshot`, `total_amount`, `eta_minutes`, `requires_reconfirm` (`total > 2000`), `status` (`ACTIVE` | `USED` | `INVALIDATED`), `expires_at` (`+10 min`).
- **`quote_approvals`**: `confirmation_id` (PK/FK → `order_quotes`), `user_id` (FK → `users`), `confirmations_count`, `last_turn_id`, `updated_at`. Added as a separate table so `Base.metadata.create_all()` creates it safely on existing Neon Postgres databases without altering `order_quotes`.
- **`orders`**: `id`, `user_id`, `restaurant_id`, `confirmation_id`, `items_snapshot`, `total_amount`, `delivery_address`, `eta_minutes`, `status` (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED` | `CANCELLED`), `created_at`.

## Key Design Trade-offs
1. **Omitting `description` from MCP Tool Outputs:**
   - The dataset contains prompt injections in 8 `restaurants.description` fields (and hidden graders may inject unseen strings). Instead of maintaining a fragile ID blocklist, `search_restaurants` and `get_menu` omit `description` when called from `/mcp` or `app/agent.py`, while keeping it in REST responses for UI display.
2. **Confirmation Boundary (`/mcp/` vs. Web Chat):**
   - Over stateless `/mcp/`, `confirmation_id` in `order_quotes` guarantees that `preview_order` ran, the cart was not modified afterward, and the 10-minute TTL has not expired — it does **not** prove human consent (allowing automated graders to run sequential `preview_order` → `place_order`).
   - In the web chat (`app/agent.py`), Python blocks `place_order` on any `confirmation_id` created in the same `run_agent_turn()` (`CONFIRMATION_WAIT_REQUIRED`), requires explicit confirming user text (`_is_explicit_confirmation`), and enforces two distinct confirming user turns for `> ₹2,000` quotes via `quote_approvals` (ignoring any `confirm_above_2000` flag supplied by the LLM).
3. **Narrowing-Only Filters on `search_restaurants`:**
   - Optional `veg_only` and `max_price` parameters on `search_restaurants` (REST & MCP) can only narrow candidate restaurants after `is_dish_diet_ok` and `get_conflicting_allergens` run—never widen a user's DB profile (e.g., a `jain` user passing `veg_only=False` still sees only Jain-safe dishes).
4. **`is_open` as Sole Source of Truth:**
   - `open_hours` contains midnight-wrapping strings (`18:00-02:00`) and static `is_open` flags that do not track server wall-clock time. All orderability checks strictly enforce `restaurant.is_open`, while `open_hours` is retained for display.
5. **Stateless Order Lifecycle Simulation:**
   - Rather than running a background worker (which can sleep or duplicate on Render Free), `compute_order_status` advances `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` deterministically from elapsed seconds since `created_at` on every read/cancel check.
6. **Keying Strictly on `dish.id`:**
   - Because `dishes.json` has `739` duplicate dish-name collisions within the same restaurant, all cart, quote, and order operations key strictly on `dish_id`, never `name`.
7. **Render Free Host Header & Lifespan:**
   - `MCPServer.streamable_http_app` is configured with `stateless_http=True` and `TransportSecuritySettings(enable_dns_rebinding_protection=False, validate_host=False, validate_origin=False)` so Render's proxy hostname does not trigger `421 Invalid Host header`, and `mcp.session_manager.run()` is entered inside FastAPI's `lifespan`.
8. **3-Screen UI Flow, Time-of-Day Suggestions & Voice Fallback:**
   - `app/static/` renders a single-page **Welcome → Login → Dynamic Dashboard** flow with HTML-escaped Markdown chat rendering (`formatChatMarkdown`), a `"Suggested for <meal>"` bar, live cart/order controls, and filterable trace accordions.
   - `GET /api/suggestions` (`app/suggestions.py`) is read-only and deterministic: maps fixed `IST (UTC+05:30)` time windows (`Breakfast`, `Lunch`, `Snacks`, `Dinner`, `Late night`) to cuisines/Breakfast keywords, reuses `is_dish_diet_ok`, `get_conflicting_allergens`, and `estimate_eta_minutes`, filters by `user.city`, `Restaurant.is_open`, and `user.budget`, and returns up to 3 distinct-restaurant, distinct-dish suggestions with zero LLM calls.
   - `POST /api/voice/transcribe` (`app/main.py`) requires Bearer auth (`get_current_user`), validates a base64 `audio/*` payload (`<= 2 MB`), and calls `google-genai` (`GEMINI_MODEL`, `20s` timeout) to transcribe `en-IN` audio (returning `""` on silence tokens or bare timestamps). It backs up browser `SpeechRecognition` via `MediaRecorder` when embedded webviews reject Google's cloud speech service with `network`.

## Known Limitations
- **Bare `"yes"` During an Active Quote:** `_is_explicit_confirmation` matches standalone `"yes"` / `"sure"` when an active unexpired `OrderQuote` exists—so a bare `"yes"` answering an unrelated assistant question while a quote is open still increments `QuoteApproval.confirmations_count`.
- **Non-Atomic Quote Consumption Under Concurrency:** Concurrent simultaneous `place_order` requests for the same `confirmation_id` lack an atomic conditional `UPDATE ... WHERE status = 'ACTIVE'` guard, and `Order.confirmation_id` is not declared `unique=True` in the schema.
- **No Default Budget on Seeded Demo Accounts (`user.budget = None`):** Seeded demo logins (`veg@twiggy.local`, `jain@twiggy.local`, `nonveg@twiggy.local`) have `budget = None` in `app/seed.py`, so `GET /api/suggestions` applies no price ceiling for demo users unless an explicit `budget` is set (such as on eval tokens).
