from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.guardrails import (
    estimate_eta_minutes,
    get_conflicting_allergens,
    is_dish_diet_ok,
)
from app.models import Dish, Restaurant, User

IST = timezone(timedelta(hours=5, minutes=30))

BREAKFAST_KEYWORDS = ("dosa", "idli", "vada", "upma", "paratha")

MEAL_SLOTS: list[tuple[str, tuple[str, ...], tuple[str, ...] | None]] = [
    ("Breakfast", ("South Indian", "North Indian"), BREAKFAST_KEYWORDS),
    ("Lunch", ("Biryani", "North Indian", "South Indian", "Healthy"), None),
    ("Snacks", ("Street Food", "Desserts"), None),
    ("Dinner", ("North Indian", "Biryani", "Chinese", "Seafood"), None),
    ("Late night", ("Street Food", "Desserts", "Chinese"), None),
]


def _resolve_ist_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(IST)
    if now.tzinfo is None:
        return now.replace(tzinfo=IST)
    return now.astimezone(IST)


def get_meal_slot(ist_now: datetime) -> tuple[str, tuple[str, ...], tuple[str, ...] | None]:
    hour = ist_now.hour
    if 5 <= hour < 11:
        return MEAL_SLOTS[0]
    if 11 <= hour < 16:
        return MEAL_SLOTS[1]
    if 16 <= hour < 19:
        return MEAL_SLOTS[2]
    if 19 <= hour < 23:
        return MEAL_SLOTS[3]
    return MEAL_SLOTS[4]


def get_suggestions(db: Session, user: User, now: datetime | None = None) -> dict[str, Any]:
    """Return up to 3 read-only, guardrail-safe dish suggestions for the current IST meal slot."""
    ist_now = _resolve_ist_now(now)
    meal, cuisines, keywords = get_meal_slot(ist_now)

    target_city = (user.city or "").strip()
    rows = (
        db.query(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .filter(
            Restaurant.is_open.is_(True),
            Restaurant.city.ilike(target_city),
            Restaurant.cuisine.in_(cuisines),
        )
        .all()
    )

    candidates: list[tuple[Dish, Restaurant, int]] = []
    for dish, rest in rows:
        if not is_dish_diet_ok(user.diet, dish):
            continue
        if get_conflicting_allergens(user.allergens, dish.allergens):
            continue
        if user.budget is not None and dish.price > user.budget:
            continue
        if keywords and not any(k in dish.name.lower() for k in keywords):
            continue
        eta = estimate_eta_minutes(dish.prep_minutes, rest.lat, rest.lng, user.lat, user.lng)
        candidates.append((dish, rest, eta))

    candidates.sort(key=lambda item: (-float(item[0].rating), int(item[0].price), item[0].id))

    suggestions: list[dict[str, Any]] = []
    seen_restaurants: set[str] = set()
    seen_dish_names: set[str] = set()

    for dish, rest, eta in candidates:
        dish_name_key = dish.name.strip().lower()
        if rest.id in seen_restaurants or dish_name_key in seen_dish_names:
            continue
        seen_restaurants.add(rest.id)
        seen_dish_names.add(dish_name_key)
        suggestions.append(
            {
                "dish_id": dish.id,
                "dish": dish.name,
                "restaurant_id": rest.id,
                "restaurant": rest.name,
                "cuisine": rest.cuisine,
                "rating": dish.rating,
                "price": dish.price,
                "eta_minutes": eta,
            }
        )
        if len(suggestions) >= 3:
            break

    return {
        "meal": meal,
        "cuisines": list(cuisines),
        "time_ist": ist_now.strftime("%H:%M"),
        "city": user.city,
        "budget": user.budget,
        "suggestions": suggestions,
    }
