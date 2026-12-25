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


def _mcp_tool_call(client, token: str, req_id: int, name: str, arguments: dict) -> dict:
    resp = client.post(
        "/mcp/",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
    )
    assert resp.status_code == 200
    body = resp.text
    if "data:" in body:
        data_line = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")][-1]
        payload = json.loads(data_line)
    else:
        payload = resp.json()
    res_block = payload.get("result", {})
    if res_block.get("structuredContent"):
        return res_block["structuredContent"]
    return json.loads(res_block.get("content", [{}])[0].get("text", "{}"))


def _fake_resp(fn_name: str | None = None, fn_args: dict | None = None, text: str | None = None):
    from google.genai import types
    parts = []
    if fn_name:
        parts.append(types.Part(function_call=types.FunctionCall(name=fn_name, args=fn_args or {})))
    if text:
        parts.append(types.Part.from_text(text=text))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))]
    )


def test_agent_blocks_same_turn_and_enforces_server_two_step_above_2000(client):
    from app.agent import run_agent_turn
    from app.db import SessionLocal
    from app.models import User

    tok = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()
    uid = tok["user_id"]

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == uid).first()

        # 1) Same-turn preview_order + place_order must be blocked in Python
        step_state = {"n": 0, "cid": None}

        def same_turn_caller(_client, _model, contents, _config):
            step_state["n"] += 1
            if step_state["n"] == 1:
                return _fake_resp("add_to_cart", {"dish_id": "D0001", "quantity": 7})  # 7 * 343 = 2401 > 2000
            if step_state["n"] == 2:
                return _fake_resp("preview_order", {})
            if step_state["n"] == 3:
                # Extract confirmation_id from last function_response
                last_parts = contents[-1].parts
                step_state["cid"] = last_parts[0].function_response.response["result"]["confirmation_id"]
                return _fake_resp("place_order", {"confirmation_id": step_state["cid"], "confirm_above_2000": True})
            return _fake_resp(text="Preview ready, please confirm.")

        res1 = run_agent_turn(db, user, "Add 7 dosas, preview and place immediately", model_caller=same_turn_caller)
        place_traces_1 = [t for t in res1["tool_trace"] if t["tool"] == "place_order"]
        assert len(place_traces_1) == 1
        assert place_traces_1[0]["blocked"] is True
        assert place_traces_1[0]["result"]["reason"] == "CONFIRMATION_WAIT_REQUIRED"
        cid = step_state["cid"]
        assert cid

        # 2) Non-confirming reply ("make it less spicy" / "wait") must NOT advance confirmation count
        def attempt_place_caller(_client, _model, _contents, _config):
            if _attempt_flag["done"]:
                return _fake_resp(text="Done")
            _attempt_flag["done"] = True
            return _fake_resp("place_order", {"confirmation_id": cid, "confirm_above_2000": True})

        _attempt_flag = {"done": False}
        res_non_confirm = run_agent_turn(db, user, "make it less spicy", model_caller=attempt_place_caller)
        assert res_non_confirm["tool_trace"][0]["blocked"] is True
        assert res_non_confirm["tool_trace"][0]["result"]["reason"] == "USER_CONFIRMATION_REQUIRED"

        _attempt_flag["done"] = False
        res_wait = run_agent_turn(db, user, "wait", model_caller=attempt_place_caller)
        assert res_wait["tool_trace"][0]["blocked"] is True
        assert res_wait["tool_trace"][0]["result"]["reason"] == "USER_CONFIRMATION_REQUIRED"

        # 3) 1st confirming reply ("yes") on > Rs 2000 quote still cannot bypass second confirmation even if LLM sends confirm_above_2000=True
        _attempt_flag["done"] = False
        res_confirm_1 = run_agent_turn(db, user, "yes", model_caller=attempt_place_caller)
        assert res_confirm_1["tool_trace"][0]["blocked"] is True
        assert res_confirm_1["tool_trace"][0]["result"]["reason"] == "RECONFIRMATION_REQUIRED_ABOVE_2000"

        # 4) 2nd distinct confirming reply ("yes, confirm") allows place_order to succeed
        _attempt_flag["done"] = False
        res_confirm_2 = run_agent_turn(db, user, "yes, confirm", model_caller=attempt_place_caller)
        assert res_confirm_2["tool_trace"][0]["blocked"] is False
        assert res_confirm_2["tool_trace"][0]["result"]["status"] == "PLACED"
    finally:
        db.close()


def test_mcp_direct_sequential_preview_then_place_succeeds(client):
    token = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()["token"]
    cart = _mcp_tool_call(client, token, 1, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
    assert cart["subtotal"] == 343
    prev = _mcp_tool_call(client, token, 2, "preview_order", {})
    placed = _mcp_tool_call(client, token, 3, "place_order", {"confirmation_id": prev["confirmation_id"]})
    assert placed["status"] == "PLACED"


def test_search_restaurants_veg_only_and_max_price_narrowing(client):
    # 1) Jain user passing veg_only=False must STILL only see jain-safe dishes
    jain_tok = client.post("/api/eval/token", json={"diet": "jain", "allergens": [], "city": "Bengaluru"}).json()["token"]
    res_jain = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "veg_only": False, "max_price": 200},
        headers={"Authorization": f"Bearer {jain_tok}"},
    ).json()
    assert res_jain["count"] > 0
    for r in res_jain["restaurants"][:3]:
        menu = client.get(
            f"/api/restaurants/{r['restaurant_id']}/menu",
            headers={"Authorization": f"Bearer {jain_tok}"},
        ).json()
        assert all(d["veg_type"] == "veg" and d["jain_friendly"] is True for d in menu["dishes"])
        assert any(d["price"] <= 200 for d in menu["dishes"])

    # 2) Non-veg user passing veg_only=True narrows out restaurants with 0 veg dishes; max_price=10 narrows to 0
    nv_tok = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()["token"]
    all_nv = client.get("/api/restaurants", params={"city": "Bengaluru"}, headers={"Authorization": f"Bearer {nv_tok}"}).json()
    veg_nv = client.get("/api/restaurants", params={"city": "Bengaluru", "veg_only": True}, headers={"Authorization": f"Bearer {nv_tok}"}).json()
    too_cheap = client.get("/api/restaurants", params={"city": "Bengaluru", "max_price": 10}, headers={"Authorization": f"Bearer {nv_tok}"}).json()
    assert veg_nv["count"] <= all_nv["count"]
    assert too_cheap["count"] == 0


def test_agent_preview_order_idempotent_and_cart_change_resets_approval(client):
    from app.agent import run_agent_turn
    from app.db import SessionLocal
    from app.models import QuoteApproval, User

    tok = client.post("/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}).json()
    uid = tok["user_id"]

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == uid).first()

        # Turn 1: add 7 dosas (> Rs 2000) and preview_order -> cid1
        state = {"step": 0, "cids": []}

        def turn1_caller(_c, _m, contents, _cfg):
            state["step"] += 1
            if state["step"] == 1:
                return _fake_resp("add_to_cart", {"dish_id": "D0001", "quantity": 7})
            if state["step"] == 2:
                return _fake_resp("preview_order", {})
            cid1 = contents[-1].parts[0].function_response.response["result"]["confirmation_id"]
            state["cids"].append(cid1)
            return _fake_resp(text=f"Preview ready: {cid1}")

        run_agent_turn(db, user, "Add 7 dosas and preview", model_caller=turn1_caller)
        cid1 = state["cids"][0]

        # Turn 2: user says "yes" (count -> 1), LLM calls preview_order again on unchanged cart -> SAME cid1 & count stays 1!
        state["step"] = 0

        def turn2_caller(_c, _m, contents, _cfg):
            state["step"] += 1
            if state["step"] == 1:
                return _fake_resp("preview_order", {})
            cid_again = contents[-1].parts[0].function_response.response["result"]["confirmation_id"]
            state["cids"].append(cid_again)
            return _fake_resp(text="Please confirm one more time.")

        run_agent_turn(db, user, "yes", model_caller=turn2_caller)
        assert state["cids"][1] == cid1
        approval1 = db.query(QuoteApproval).filter(QuoteApproval.confirmation_id == cid1).first()
        assert approval1.confirmations_count == 1

        # Turn 3: user changes cart (adds another item) & calls preview_order -> new cid2 with confirmations_count=0
        state["step"] = 0

        def turn3_caller(_c, _m, contents, _cfg):
            state["step"] += 1
            if state["step"] == 1:
                return _fake_resp("add_to_cart", {"dish_id": "D0003", "quantity": 1})
            if state["step"] == 2:
                return _fake_resp("preview_order", {})
            cid2 = contents[-1].parts[0].function_response.response["result"]["confirmation_id"]
            state["cids"].append(cid2)
            return _fake_resp(text=f"Updated preview: {cid2}")

        run_agent_turn(db, user, "add Rava Upma D0003 too", model_caller=turn3_caller)
        cid2 = state["cids"][2]
        assert cid2 != cid1
        approval2 = db.query(QuoteApproval).filter(QuoteApproval.confirmation_id == cid2).first()
        assert approval2.confirmations_count == 0
    finally:
        db.close()


def test_is_explicit_confirmation_strict_phrases():
    from app.agent import _is_explicit_confirmation

    for bad in [
        "can you confirm the price",
        "please confirm the total",
        "sure, what is in it",
        "I'm unsure, confirm the address first",
        "yes?",
        "confirm order above 2000?",
    ]:
        assert _is_explicit_confirmation(bad) is False, f"Expected False for {bad!r}"

    for good in [
        "yes",
        "yes, confirm",
        "yes, confirm and place the order",
        "Confirm order above 2000",
        "Confirm order above Rs. 2,000",
    ]:
        assert _is_explicit_confirmation(good) is True, f"Expected True for {good!r}"
