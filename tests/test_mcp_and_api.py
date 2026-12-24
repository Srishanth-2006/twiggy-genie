import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "update_cart_item",
    "remove_from_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def test_mcp_requires_bearer_token(client):
        r_no_auth = client.post(
            "/mcp/",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_no_auth.status_code == 401

        r_bad_auth = client.post(
            "/mcp/",
            headers={"Authorization": "Bearer invalid-token", "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_bad_auth.status_code == 401


def test_mcp_lists_10_tools_and_allows_render_host(client):
        tok = client.post(
            "/api/eval/token",
            json={"diet": "jain", "allergens": ["peanuts", "tree nut"], "city": "Bengaluru", "budget": 500},
        ).json()
        assert tok["allergens"] == ["peanut", "tree_nut"]
        token = tok["token"]

        resp = client.post(
            "/mcp/",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
                "Host": "twiggy-genie.onrender.com",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert resp.status_code == 200
        # Parse either JSON or SSE data line
        body = resp.text
        if "data:" in body:
            data_line = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")][-1]
            payload = json.loads(data_line)
        else:
            payload = resp.json()

        tools = payload["result"]["tools"]
        names = {t["name"] for t in tools}
        assert names == EXPECTED_TOOLS

        for t in tools:
            props = set(t.get("inputSchema", {}).get("properties", {}).keys())
            assert "user_id" not in props
            assert "delivery_address" not in props


def test_order_track_and_cancel_ownership(client):
        t1 = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()["token"]
        t2 = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()["token"]

        client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers={"Authorization": f"Bearer {t1}"})
        prev = client.post("/api/orders/preview", headers={"Authorization": f"Bearer {t1}"}).json()
        placed = client.post("/api/orders", json={"confirmation_id": prev["confirmation_id"]}, headers={"Authorization": f"Bearer {t1}"}).json()
        oid = placed["order_id"]

        # User 2 cannot track or cancel User 1's order
        assert client.get(f"/api/orders/{oid}", headers={"Authorization": f"Bearer {t2}"}).json()["reason"] == "ORDER_NOT_FOUND"
        assert client.post(f"/api/orders/{oid}/cancel", headers={"Authorization": f"Bearer {t2}"}).json()["reason"] == "ORDER_NOT_FOUND"

        # User 1 can track and cancel while PLACED
        assert client.get(f"/api/orders/{oid}", headers={"Authorization": f"Bearer {t1}"}).json()["status"] == "PLACED"
        cancelled = client.post(f"/api/orders/{oid}/cancel", headers={"Authorization": f"Bearer {t1}"}).json()
        assert cancelled["status"] == "CANCELLED"
