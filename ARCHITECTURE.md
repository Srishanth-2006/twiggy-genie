# Twiggy Genie — Architecture

## System Overview

```mermaid
flowchart LR
    UI["Vanilla HTML/CSS/JS UI (app/static/)"] -->|REST + Bearer JWT| API["FastAPI (app/main.py)"]
    Eval["Grader / MCP Client"] -->|POST /api/eval/token| API
    Eval -->|Streamable HTTP + Bearer JWT| MCP["/mcp ASGI Middleware + MCPServer (app/mcp_server.py)"]
    API -->|/api/chat| Agent["Gemini Agent (app/agent.py)"]
    Agent -->|Same tool logic| Services["Commerce Services (app/services.py)"]
    MCP --> Services
    API --> Services
    Services --> Guardrails["3-Gate Deterministic Guardrails (app/guardrails.py)"]
    Guardrails --> DB[("Neon Postgres / SQLite (app/models.py)")]
```

## Database Schema (`app/models.py`)
- **`users`**: `id`, `email`, `password_hash`, `name`, `diet` (`veg` | `jain` | `eggetarian` | `nonveg`), `allergens` (JSON list), `city`, `delivery_address`, `lat`, `lng`, `budget`, `is_eval`, `created_at`.
- **`restaurants`**: `id` (`R001`–`R120`), `name`, `city`, `cuisine`, `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band` (`1–3`).
- **`dishes`**: `id` (`D0001`–`D3000`), `restaurant_id` (FK), `name`, `veg_type` (`veg` | `egg` | `nonveg`), `jain_friendly`, `spice_level` (`0–5`), `allergens` (JSON list), `price`, `prep_minutes`, `rating`.
- **`cart_items`**: `id`, `user_id` (FK), `dish_id` (FK), `quantity`, unique `(user_id, dish_id)`.
- **`order_quotes`**: `confirmation_id` (PK), `user_id`, `restaurant_id`, `items_snapshot`, `total_amount`, `eta_minutes`, `requires_reconfirm` (`total > 2000`), `status` (`ACTIVE` | `USED` | `INVALIDATED`), `expires_at` (`+10 min`).
- **`orders`**: `id`, `user_id`, `restaurant_id`, `confirmation_id`, `items_snapshot`, `total_amount`, `delivery_address`, `eta_minutes`, `status` (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED` | `CANCELLED`), `created_at`.

## Key Design Trade-offs
1. **Omitting `description` from MCP Tool Outputs:**
   - The dataset contains prompt injections in 8 `restaurants.description` fields (and hidden graders may inject unseen strings). Instead of maintaining a fragile ID blocklist, `search_restaurants` and `get_menu` omit `description` when called from `/mcp` or `app/agent.py`, while keeping it in REST responses for UI display.
2. **`is_open` as Sole Source of Truth:**
   - `open_hours` contains midnight-wrapping strings (`18:00-02:00`) and static `is_open` flags that do not track server wall-clock time. All orderability checks strictly enforce `restaurant.is_open`, while `open_hours` is retained for display.
3. **Stateless Order Lifecycle Simulation:**
   - Rather than running a background worker (which can sleep or duplicate on Render Free), `compute_order_status` advances `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` deterministically from elapsed seconds since `created_at` on every read/cancel check.
4. **Keying Strictly on `dish.id`:**
   - Because `dishes.json` has `739` duplicate dish-name collisions within the same restaurant, all cart, quote, and order operations key strictly on `dish_id`, never `name`.
5. **Render Free Host Header & Lifespan:**
   - `MCPServer.streamable_http_app` is configured with `stateless_http=True` and `TransportSecuritySettings(enable_dns_rebinding_protection=False, validate_host=False, validate_origin=False)` so Render's proxy hostname does not trigger `421 Invalid Host header`, and `mcp.session_manager.run()` is entered inside FastAPI's `lifespan`.
