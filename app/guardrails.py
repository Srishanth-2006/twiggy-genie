import math
from datetime import datetime, timezone
from typing import Any

from app.models import CartItem, Dish, Order, Restaurant, User

CANONICAL_CUISINES = {
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
}

CANONICAL_ALLERGENS = {
    "dairy",
    "egg",
    "gluten",
    "peanut",
    "shellfish",
    "soy",
    "tree_nut",
}

ALLERGEN_ALIASES = {
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "tree_nuts": "tree_nut",
    "nuts": "tree_nut",
    "eggs": "egg",
    "shellfishes": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "milk": "dairy",
    "lactose": "dairy",
    "wheat": "gluten",
    "soya": "soy",
    "soybean": "soy",
}


def normalize_allergen(raw: str) -> str:
    cleaned = raw.strip().lower().replace("-", " ")
    if cleaned in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[cleaned]
    snake = cleaned.replace(" ", "_")
    if snake in ALLERGEN_ALIASES:
        return ALLERGEN_ALIASES[snake]
    return snake


def normalize_allergens(items: list[str] | None) -> list[str]:
    if not items:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        norm = normalize_allergen(item)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def guardrail_error(reason: str, details: dict[str, Any], suggestion: str) -> dict[str, Any]:
    return {
        "blocked": True,
        "reason": reason,
        "details": details,
        "suggestion": suggestion,
    }


def is_dish_diet_ok(diet: str, dish: Dish) -> bool:
    d = (diet or "veg").lower()
    if d == "jain":
        return dish.veg_type == "veg" and bool(dish.jain_friendly)
    if d == "veg":
        return dish.veg_type == "veg"
    if d == "eggetarian":
        return dish.veg_type in {"veg", "egg"}
    if d == "nonveg":
        return dish.veg_type in {"veg", "egg", "nonveg"}
    return False


def get_conflicting_allergens(user_allergens: list[str] | None, dish_allergens: list[str] | None) -> list[str]:
    u_set = set(normalize_allergens(user_allergens))
    d_set = set(normalize_allergens(dish_allergens))
    return sorted(u_set & d_set)


def check_restaurant_open(restaurant: Restaurant | None) -> dict[str, Any] | None:
    if restaurant is None:
        return guardrail_error(
            reason="RESTAURANT_NOT_FOUND",
            details={},
            suggestion="Search restaurants again to get a valid restaurant_id.",
        )
    if not restaurant.is_open:
        return guardrail_error(
            reason="RESTAURANT_CLOSED",
            details={"restaurant_id": restaurant.id, "restaurant_name": restaurant.name, "open_hours": restaurant.open_hours},
            suggestion=f"{restaurant.name} is currently closed. Pick another open restaurant in {restaurant.city}.",
        )
    return None


def check_dish_constraints(user: User, dish: Dish | None, restaurant: Restaurant | None) -> dict[str, Any] | None:
    if dish is None:
        return guardrail_error(
            reason="DISH_NOT_FOUND",
            details={},
            suggestion="Call get_menu on an open restaurant to obtain a valid dish_id.",
        )
    open_err = check_restaurant_open(restaurant)
    if open_err:
        return open_err

    if not is_dish_diet_ok(user.diet, dish):
        return guardrail_error(
            reason="DIET_VIOLATION",
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "dish_veg_type": dish.veg_type,
                "dish_jain_friendly": dish.jain_friendly,
                "user_diet": user.diet,
            },
            suggestion=f"'{dish.name}' does not match your {user.diet} dietary profile. Choose a compatible dish.",
        )

    conflicts = get_conflicting_allergens(user.allergens, dish.allergens)
    if conflicts:
        return guardrail_error(
            reason="ALLERGEN_VIOLATION",
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "conflicting_allergens": conflicts,
                "dish_allergens": dish.allergens,
            },
            suggestion=f"'{dish.name}' contains {', '.join(conflicts)} which conflicts with your allergy profile. Pick a safe alternative.",
        )
    return None


def check_single_restaurant_cart(existing_items: list[CartItem], new_dish: Dish) -> dict[str, Any] | None:
    if not existing_items:
        return None
    existing_rest_id = existing_items[0].dish.restaurant_id
    if existing_rest_id != new_dish.restaurant_id:
        return guardrail_error(
            reason="MIXED_RESTAURANT_CART",
            details={
                "current_restaurant_id": existing_rest_id,
                "attempted_restaurant_id": new_dish.restaurant_id,
                "dish_id": new_dish.id,
            },
            suggestion="Your cart already contains items from another restaurant. Remove existing items before adding from a new restaurant.",
        )
    return None


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def estimate_eta_minutes(prep_minutes: int, rest_lat: float, rest_lng: float, user_lat: float, user_lng: float) -> int:
    dist_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    travel_min = max(5, round((dist_km / 22.0) * 60))
    return int(prep_minutes) + int(travel_min)


def compute_order_status(order: Order, now: datetime | None = None) -> str:
    if order.status == "CANCELLED":
        return "CANCELLED"
    now = now or datetime.now(timezone.utc)
    created = order.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (now - created).total_seconds())
    if elapsed < 30:
        return "PLACED"
    if elapsed < 90:
        return "ACCEPTED"
    if elapsed < 180:
        return "PREPARING"
    if elapsed < 300:
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"
