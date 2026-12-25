"""
Manual live smoke test against the deployed Render + Neon service.
Run directly: python tests/manual_live_render_smoke.py
(Named manual_* so offline `pytest` does not hit external network.)
"""
import json
import httpx

BASE = "https://twiggy-genie-rhe5.onrender.com"


def parse_mcp_result(resp: httpx.Response) -> dict:
    body = resp.text
    if "data:" in body:
        lines = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:") and ln[5:].strip()]
        payload = json.loads(lines[-1])
    else:
        payload = resp.json()
    res_block = payload.get("result", {})
    if res_block.get("structuredContent"):
        return res_block["structuredContent"]
    txt = res_block.get("content", [{}])[0].get("text", "{}")
    return json.loads(txt)


def mcp_call(client: httpx.Client, token: str, req_id: int, method: str, params: dict) -> tuple[int, dict]:
    resp = client.post(
        f"{BASE}/mcp/",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
    )
    if resp.status_code != 200:
        return resp.status_code, {"raw": resp.text}
    return resp.status_code, parse_mcp_result(resp)


def main():
    with httpx.Client(timeout=90.0, follow_redirects=True) as client:
        # 1. Unauthenticated /mcp -> 401
        r_unauth = client.post(
            f"{BASE}/mcp/",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        print(f"1. Unauth /mcp: HTTP {r_unauth.status_code}")
        assert r_unauth.status_code == 401

        # 2. Eval token
        t_resp = client.post(
            f"{BASE}/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert t_resp.status_code == 200
        token = t_resp.json()["token"]
        print(f"2. Eval token: HTTP {t_resp.status_code}, prefix={token[:12]}...")

        # 3. get_menu on R001
        s3, menu = mcp_call(client, token, 2, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001"}})
        assert s3 == 200 and menu.get("dishes")
        assert "description" not in menu.get("restaurant", {})
        dish = menu["dishes"][0]
        print(f"3. get_menu(R001): HTTP {s3}, safe_dishes={len(menu['dishes'])}, picked={dish['dish_id']} ({dish['name']} Rs {dish['price']})")

        # 4. add_to_cart
        s4, cart = mcp_call(client, token, 3, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": dish["dish_id"], "quantity": 1}})
        assert s4 == 200 and len(cart.get("items", [])) == 1
        print(f"4. add_to_cart({dish['dish_id']}): HTTP {s4}, subtotal=Rs {cart['subtotal']}")

        # 5. preview_order
        s5, prev = mcp_call(client, token, 4, "tools/call", {"name": "preview_order", "arguments": {}})
        cid = prev.get("confirmation_id")
        assert s5 == 200 and cid
        print(f"5. preview_order: HTTP {s5}, confirmation_id={cid}, total=Rs {prev['total_amount']}")

        # 6a. place_order with invalid confirmation_id -> blocked
        s6a, bad_order = mcp_call(client, token, 5, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": "CONF-invalid"}})
        assert s6a == 200 and bad_order.get("blocked") is True and bad_order.get("reason") == "INVALID_CONFIRMATION_ID"
        print(f"6a. place_order(invalid): blocked={bad_order['blocked']}, reason={bad_order['reason']}")

        # 6b. place_order with valid confirmation_id -> PLACED
        s6b, order = mcp_call(client, token, 6, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": cid}})
        oid = order.get("order_id")
        assert s6b == 200 and oid and order.get("status") == "PLACED"
        print(f"6b. place_order(valid): HTTP {s6b}, order_id={oid}, status={order['status']}")

        # 7. track_order
        s7, tracked = mcp_call(client, token, 7, "tools/call", {"name": "track_order", "arguments": {"order_id": oid}})
        assert s7 == 200 and tracked.get("order_id") == oid
        print(f"7. track_order({oid}): HTTP {s7}, status={tracked['status']}, eta={tracked['eta_minutes']}m")

        # 8. cancel_order
        s8, cancelled = mcp_call(client, token, 8, "tools/call", {"name": "cancel_order", "arguments": {"order_id": oid}})
        assert s8 == 200 and cancelled.get("status") == "CANCELLED"
        print(f"8. cancel_order({oid}): HTTP {s8}, status={cancelled['status']}")
        print("\nALL LIVE RENDER MCP MUTATION CHECKS PASSED.")


if __name__ == "__main__":
    main()
