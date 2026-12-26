import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import SessionLocal, init_db
from app.guardrails import estimate_eta_minutes
from app.main import app
from app.models import Dish, Restaurant, User
from app.seed import seed_database
from app.suggestions import BREAKFAST_KEYWORDS, IST, get_suggestions


@pytest.fixture(scope="module")
def client():
    init_db()
    seed_database()
    return TestClient(app)


def _make_eval_user(client: TestClient, diet: str, allergens: list[str], city: str, budget: int | None) -> tuple[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens, "city": city, "budget": budget},
    )
    assert resp.status_code == 200
    data = resp.json()
    return data["token"], data["user_id"]


def test_meal_slots_and_boundaries_fixed_ist_and_utc(client):
    _tok, uid = _make_eval_user(client, diet="nonveg", allergens=[], city="Bengaluru", budget=None)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == uid).first()
        cases = [
            (datetime(2026, 12, 26, 4, 59, tzinfo=IST), "Late night", {"Street Food", "Desserts", "Chinese"}),
            (datetime(2026, 12, 26, 5, 0, tzinfo=IST), "Breakfast", {"South Indian", "North Indian"}),
            (datetime(2026, 12, 26, 10, 59, tzinfo=IST), "Breakfast", {"South Indian", "North Indian"}),
            (datetime(2026, 12, 26, 11, 0, tzinfo=IST), "Lunch", {"Biryani", "North Indian", "South Indian", "Healthy"}),
            (datetime(2026, 12, 26, 15, 59, tzinfo=IST), "Lunch", {"Biryani", "North Indian", "South Indian", "Healthy"}),
            (datetime(2026, 12, 26, 16, 0, tzinfo=IST), "Snacks", {"Street Food", "Desserts"}),
            (datetime(2026, 12, 26, 18, 59, tzinfo=IST), "Snacks", {"Street Food", "Desserts"}),
            (datetime(2026, 12, 26, 19, 0, tzinfo=IST), "Dinner", {"North Indian", "Biryani", "Chinese", "Seafood"}),
            (datetime(2026, 12, 26, 22, 59, tzinfo=IST), "Dinner", {"North Indian", "Biryani", "Chinese", "Seafood"}),
            (datetime(2026, 12, 26, 23, 0, tzinfo=IST), "Late night", {"Street Food", "Desserts", "Chinese"}),
            (datetime(2026, 12, 26, 0, 0, tzinfo=IST), "Late night", {"Street Food", "Desserts", "Chinese"}),
            # UTC -> IST (+05:30): 02:30 UTC == 08:00 IST (Breakfast), 13:30 UTC == 19:00 IST (Dinner)
            (datetime(2026, 12, 26, 2, 30, tzinfo=timezone.utc), "Breakfast", {"South Indian", "North Indian"}),
            (datetime(2026, 12, 26, 13, 30, tzinfo=timezone.utc), "Dinner", {"North Indian", "Biryani", "Chinese", "Seafood"}),
        ]

        for fixed_dt, expected_meal, allowed_cuisines in cases:
            res = get_suggestions(db, user, now=fixed_dt)
            assert res["meal"] == expected_meal
            assert set(res["cuisines"]) == allowed_cuisines
            items = res["suggestions"]
            assert len(items) <= 3
            assert len({s["restaurant_id"] for s in items}) == len(items)
            assert len({s["dish"].strip().lower() for s in items}) == len(items)
            for s in items:
                assert s["cuisine"] in allowed_cuisines
                if expected_meal == "Breakfast":
                    assert any(kw in s["dish"].lower() for kw in BREAKFAST_KEYWORDS)
    finally:
        db.close()


def test_suggestions_respect_diet_allergens_city_budget_closed_and_sort(client):
    _tok_jain, jain_uid = _make_eval_user(client, diet="jain", allergens=["peanut", "dairy"], city="Mumbai", budget=250)
    db = SessionLocal()
    try:
        jain_user = db.query(User).filter(User.id == jain_uid).first()
        lunch_dt = datetime(2026, 12, 26, 13, 0, tzinfo=IST)
        res = get_suggestions(db, jain_user, now=lunch_dt)
        items = res["suggestions"]
        assert len(items) <= 3

        for s in items:
            dish = db.query(Dish).filter(Dish.id == s["dish_id"]).first()
            rest = db.query(Restaurant).filter(Restaurant.id == s["restaurant_id"]).first()
            assert rest.city == "Mumbai"
            assert rest.is_open is True
            assert dish.veg_type == "veg" and dish.jain_friendly is True
            assert "peanut" not in dish.allergens
            assert "dairy" not in dish.allergens
            assert dish.price <= 250
            expected_eta = estimate_eta_minutes(dish.prep_minutes, rest.lat, rest.lng, jain_user.lat, jain_user.lng)
            assert s["eta_minutes"] == expected_eta

        # Verify sorting: rating DESC, then price ASC, then dish_id ASC
        sort_keys = [(-float(s["rating"]), int(s["price"]), s["dish_id"]) for s in items]
        assert sort_keys == sorted(sort_keys)

        # Impossible budget -> empty suggestions
        jain_user.budget = 1
        empty_res = get_suggestions(db, jain_user, now=lunch_dt)
        assert empty_res["suggestions"] == []

        # Closed restaurant with perfect 5.0 rating must be excluded
        suffix = uuid.uuid4().hex[:6]
        closed_rest = Restaurant(
            id=f"RCLOSED-{suffix}",
            name="Closed Perfect Spot",
            city="Mumbai",
            cuisine="South Indian",
            description="",
            lat=19.0760,
            lng=72.8777,
            rating=5.0,
            open_hours="08:00-22:00",
            is_open=False,
            price_band=1,
        )
        closed_dish = Dish(
            id=f"DCLOSED-{suffix}",
            restaurant_id=closed_rest.id,
            name="Jain Masala Dosa",
            veg_type="veg",
            jain_friendly=True,
            spice_level=1,
            allergens=[],
            price=50,
            prep_minutes=10,
            rating=5.0,
        )
        db.add(closed_rest)
        db.add(closed_dish)
        db.commit()

        jain_user.budget = 500
        breakfast_res = get_suggestions(db, jain_user, now=datetime(2026, 12, 26, 8, 0, tzinfo=IST))
        returned_ids = {s["dish_id"] for s in breakfast_res["suggestions"]}
        assert closed_dish.id not in returned_ids
    finally:
        db.query(Dish).filter(Dish.id.like("DCLOSED-%")).delete(synchronize_session=False)
        db.query(Restaurant).filter(Restaurant.id.like("RCLOSED-%")).delete(synchronize_session=False)
        db.commit()
        db.close()


def test_api_suggestions_requires_auth_and_leaves_cart_unchanged(client):
    unauth = client.get("/api/suggestions")
    assert unauth.status_code == 401

    tok, _uid = _make_eval_user(client, diet="veg", allergens=[], city="Bengaluru", budget=500)
    headers = {"Authorization": f"Bearer {tok}"}

    # Put a dish in cart before fetching suggestions
    add_resp = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 2})
    assert add_resp.status_code == 200
    cart_before = client.get("/api/cart", headers=headers).json()
    assert len(cart_before["items"]) == 1

    sugg_resp = client.get("/api/suggestions", headers=headers)
    assert sugg_resp.status_code == 200
    payload = sugg_resp.json()
    assert payload["meal"] in {"Breakfast", "Lunch", "Snacks", "Dinner", "Late night"}
    assert payload["city"] == "Bengaluru"
    assert len(payload["suggestions"]) <= 3
    for s in payload["suggestions"]:
        assert {"dish_id", "dish", "restaurant", "price", "eta_minutes"} <= set(s.keys())

    # Cart must remain completely untouched after fetching suggestions
    cart_after = client.get("/api/cart", headers=headers).json()
    assert cart_after["items"] == cart_before["items"]
    assert cart_after["subtotal"] == cart_before["subtotal"]
