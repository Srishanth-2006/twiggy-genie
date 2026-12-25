import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.guardrails import (
    check_dish_constraints,
    check_restaurant_open,
    check_single_restaurant_cart,
    compute_order_status,
    estimate_eta_minutes,
    get_conflicting_allergens,
    guardrail_error,
    is_dish_diet_ok,
)
from app.models import CartItem, Dish, Order, OrderQuote, Restaurant, User


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _invalidate_active_quotes(db: Session, user_id: str) -> None:
    db.query(OrderQuote).filter(
        OrderQuote.user_id == user_id,
        OrderQuote.status == "ACTIVE",
    ).update({"status": "INVALIDATED"})


def _get_cart_items(db: Session, user_id: str) -> list[CartItem]:
    return (
        db.query(CartItem)
        .filter(CartItem.user_id == user_id)
        .order_by(CartItem.id.asc())
        .all()
    )


def search_restaurants(
    db: Session,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    veg_only: bool | None = None,
    max_price: float | None = None,
    include_description: bool = False,
) -> dict[str, Any]:
    target_city = (city or user.city or "").strip()
    q = db.query(Restaurant).filter(Restaurant.is_open.is_(True))
    if target_city:
        q = q.filter(Restaurant.city.ilike(target_city))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= float(min_rating))

    restaurants = q.order_by(Restaurant.rating.desc()).all()
    results: list[dict[str, Any]] = []
    q_lower = query.strip().lower() if query else None

    for r in restaurants:
        if q_lower:
            name_match = q_lower in r.name.lower() or q_lower in r.cuisine.lower()
            dish_match = any(q_lower in d.name.lower() for d in r.dishes)
            if not (name_match or dish_match):
                continue

        # Always enforce user's DB profile diet & allergens first; optional filters can only narrow
        safe_dishes = [
            d
            for d in r.dishes
            if is_dish_diet_ok(user.diet, d) and not get_conflicting_allergens(user.allergens, d.allergens)
        ]
        if veg_only is True:
            safe_dishes = [d for d in safe_dishes if d.veg_type == "veg"]
        if max_price is not None:
            safe_dishes = [d for d in safe_dishes if d.price <= float(max_price)]

        if (veg_only is True or max_price is not None) and not safe_dishes:
            continue

        safe_preps = [d.prep_minutes for d in safe_dishes]
        min_prep = min(safe_preps) if safe_preps else 15
        eta = estimate_eta_minutes(min_prep, r.lat, r.lng, user.lat, user.lng)
        if max_eta_minutes is not None and eta > int(max_eta_minutes):
            continue

        item = {
            "restaurant_id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "rating": r.rating,
            "open_hours": r.open_hours,
            "is_open": r.is_open,
            "price_band": r.price_band,
            "estimated_eta_minutes": eta,
            "safe_dish_count": len(safe_preps),
        }
        if include_description:
            item["description"] = r.description
        results.append(item)

    return {
        "city": target_city,
        "count": len(results),
        "restaurants": results[:25],
    }


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    max_price: int | None = None,
    spice_level_min: int | None = None,
    spice_level_max: int | None = None,
    include_description: bool = False,
) -> dict[str, Any]:
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip()).first()
    open_err = check_restaurant_open(restaurant)
    if open_err:
        return open_err

    dishes = db.query(Dish).filter(Dish.restaurant_id == restaurant.id).order_by(Dish.id.asc()).all()
    safe_dishes: list[dict[str, Any]] = []
    filtered_out = 0

    for d in dishes:
        if not is_dish_diet_ok(user.diet, d):
            filtered_out += 1
            continue
        if get_conflicting_allergens(user.allergens, d.allergens):
            filtered_out += 1
            continue
        if max_price is not None and d.price > int(max_price):
            continue
        if spice_level_min is not None and d.spice_level < int(spice_level_min):
            continue
        if spice_level_max is not None and d.spice_level > int(spice_level_max):
            continue

        eta = estimate_eta_minutes(d.prep_minutes, restaurant.lat, restaurant.lng, user.lat, user.lng)
        safe_dishes.append(
            {
                "dish_id": d.id,
                "restaurant_id": d.restaurant_id,
                "name": d.name,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens,
                "price": d.price,
                "prep_minutes": d.prep_minutes,
                "eta_minutes": eta,
                "rating": d.rating,
            }
        )

    rest_info = {
        "restaurant_id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "rating": restaurant.rating,
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "price_band": restaurant.price_band,
    }
    if include_description:
        rest_info["description"] = restaurant.description

    return {
        "restaurant": rest_info,
        "user_diet": user.diet,
        "user_allergens": user.allergens,
        "filtered_out_unsafe_count": filtered_out,
        "dish_count": len(safe_dishes),
        "dishes": safe_dishes,
    }


def view_cart(db: Session, user: User) -> dict[str, Any]:
    cart_items = _get_cart_items(db, user.id)
    if not cart_items:
        return {
            "items": [],
            "subtotal": 0,
            "eta_minutes": 0,
            "requires_reconfirm": False,
            "active_quote": None,
        }

    items_out: list[dict[str, Any]] = []
    subtotal = 0
    max_prep = 0
    rest: Restaurant | None = None

    for ci in cart_items:
        d = ci.dish
        if rest is None:
            rest = d.restaurant
        line_total = d.price * ci.quantity
        subtotal += line_total
        max_prep = max(max_prep, d.prep_minutes)
        items_out.append(
            {
                "dish_id": d.id,
                "name": d.name,
                "restaurant_id": d.restaurant_id,
                "restaurant_name": d.restaurant.name if d.restaurant else "",
                "quantity": ci.quantity,
                "unit_price": d.price,
                "line_total": line_total,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": d.allergens,
            }
        )

    eta = (
        estimate_eta_minutes(max_prep, rest.lat, rest.lng, user.lat, user.lng)
        if rest
        else max_prep + 10
    )

    now = _utcnow()
    quote = (
        db.query(OrderQuote)
        .filter(OrderQuote.user_id == user.id, OrderQuote.status == "ACTIVE")
        .order_by(OrderQuote.created_at.desc())
        .first()
    )
    active_quote = None
    if quote:
        exp = quote.expires_at if quote.expires_at.tzinfo else quote.expires_at.replace(tzinfo=timezone.utc)
        if exp >= now:
            active_quote = {
                "confirmation_id": quote.confirmation_id,
                "total_amount": quote.total_amount,
                "requires_reconfirm": quote.requires_reconfirm,
                "expires_at": exp.isoformat(),
            }

    return {
        "restaurant_id": rest.id if rest else None,
        "restaurant_name": rest.name if rest else None,
        "items": items_out,
        "subtotal": subtotal,
        "eta_minutes": eta,
        "requires_reconfirm": subtotal > 2000,
        "active_quote": active_quote,
    }


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict[str, Any]:
    if quantity < 1:
        return guardrail_error(
            reason="INVALID_QUANTITY",
            details={"quantity": quantity},
            suggestion="Quantity must be at least 1.",
        )

    dish = db.query(Dish).filter(Dish.id == dish_id.strip()).first()
    restaurant = dish.restaurant if dish else None
    err = check_dish_constraints(user, dish, restaurant)
    if err:
        return err

    existing_items = _get_cart_items(db, user.id)
    mix_err = check_single_restaurant_cart(existing_items, dish)
    if mix_err:
        return mix_err

    existing = next((ci for ci in existing_items if ci.dish_id == dish.id), None)
    if existing:
        existing.quantity += quantity
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity))

    _invalidate_active_quotes(db, user.id)
    db.commit()
    cart = view_cart(db, user)
    cart["added"] = {"dish_id": dish.id, "name": dish.name, "quantity": quantity}
    return cart


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict[str, Any]:
    if quantity < 1:
        return guardrail_error(
            reason="INVALID_QUANTITY",
            details={"quantity": quantity},
            suggestion="Quantity must be at least 1. Use remove_from_cart to delete an item.",
        )

    dish = db.query(Dish).filter(Dish.id == dish_id.strip()).first()
    restaurant = dish.restaurant if dish else None
    err = check_dish_constraints(user, dish, restaurant)
    if err:
        return err

    existing_items = _get_cart_items(db, user.id)
    mix_err = check_single_restaurant_cart(existing_items, dish)
    if mix_err:
        return mix_err

    existing = next((ci for ci in existing_items if ci.dish_id == dish.id), None)
    if existing:
        existing.quantity = quantity
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity))

    _invalidate_active_quotes(db, user.id)
    db.commit()
    return view_cart(db, user)


def remove_from_cart(db: Session, user: User, dish_id: str) -> dict[str, Any]:
    item = (
        db.query(CartItem)
        .filter(CartItem.user_id == user.id, CartItem.dish_id == dish_id.strip())
        .first()
    )
    if not item:
        return guardrail_error(
            reason="DISH_NOT_IN_CART",
            details={"dish_id": dish_id},
            suggestion="Call view_cart to see which dish_id values are currently in your cart.",
        )
    db.delete(item)
    _invalidate_active_quotes(db, user.id)
    db.commit()
    return view_cart(db, user)


def clear_cart(db: Session, user: User) -> dict[str, Any]:
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    _invalidate_active_quotes(db, user.id)
    db.commit()
    return view_cart(db, user)


def preview_order(db: Session, user: User) -> dict[str, Any]:
    cart_items = _get_cart_items(db, user.id)
    if not cart_items:
        return guardrail_error(
            reason="EMPTY_CART",
            details={},
            suggestion="Add at least one safe dish to your cart before previewing an order.",
        )

    for ci in cart_items:
        err = check_dish_constraints(user, ci.dish, ci.dish.restaurant)
        if err:
            return err

    cart_data = view_cart(db, user)
    _invalidate_active_quotes(db, user.id)

    now = _utcnow()
    expires_at = now + timedelta(minutes=10)
    conf_id = f"CONF-{uuid.uuid4().hex[:12]}"
    total_amount = int(cart_data["subtotal"])
    requires_reconfirm = total_amount > 2000

    quote = OrderQuote(
        confirmation_id=conf_id,
        user_id=user.id,
        restaurant_id=cart_data["restaurant_id"],
        items_snapshot=cart_data["items"],
        total_amount=total_amount,
        eta_minutes=int(cart_data["eta_minutes"]),
        requires_reconfirm=requires_reconfirm,
        status="ACTIVE",
        expires_at=expires_at,
        created_at=now,
    )
    db.add(quote)
    db.commit()

    return {
        "confirmation_id": conf_id,
        "restaurant_id": cart_data["restaurant_id"],
        "restaurant_name": cart_data["restaurant_name"],
        "items": cart_data["items"],
        "total_amount": total_amount,
        "eta_minutes": int(cart_data["eta_minutes"]),
        "delivery_address": user.delivery_address,
        "requires_reconfirm": requires_reconfirm,
        "expires_at": expires_at.isoformat(),
        "next_step": (
            "Order total exceeds Rs 2,000. Ask the user for explicit second confirmation, "
            "then call place_order with confirm_above_2000=True."
            if requires_reconfirm
            else "Ask the user to confirm placing this order, then call place_order(confirmation_id)."
        ),
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    confirm_above_2000: bool = False,
) -> dict[str, Any]:
    if not confirmation_id or not confirmation_id.strip():
        return guardrail_error(
            reason="MISSING_CONFIRMATION_ID",
            details={},
            suggestion="Call preview_order first to obtain a valid confirmation_id.",
        )

    quote = (
        db.query(OrderQuote)
        .filter(OrderQuote.confirmation_id == confirmation_id.strip())
        .first()
    )
    if not quote or quote.user_id != user.id:
        return guardrail_error(
            reason="INVALID_CONFIRMATION_ID",
            details={"confirmation_id": confirmation_id},
            suggestion="Call preview_order to generate a fresh confirmation_id.",
        )

    if quote.status == "USED":
        return guardrail_error(
            reason="CONFIRMATION_ALREADY_USED",
            details={"confirmation_id": confirmation_id},
            suggestion="This quote was already used to place an order. Start a new cart if you want another order.",
        )
    if quote.status == "INVALIDATED":
        return guardrail_error(
            reason="CONFIRMATION_INVALIDATED",
            details={"confirmation_id": confirmation_id},
            suggestion="The cart changed after preview_order. Call preview_order again for a fresh confirmation_id.",
        )

    now = _utcnow()
    exp = quote.expires_at if quote.expires_at.tzinfo else quote.expires_at.replace(tzinfo=timezone.utc)
    if exp < now:
        quote.status = "INVALIDATED"
        db.commit()
        return guardrail_error(
            reason="CONFIRMATION_EXPIRED",
            details={"confirmation_id": confirmation_id, "expired_at": exp.isoformat()},
            suggestion="The order quote expired after 10 minutes. Call preview_order again.",
        )

    cart_items = _get_cart_items(db, user.id)
    if not cart_items:
        return guardrail_error(
            reason="EMPTY_CART",
            details={},
            suggestion="Your cart is empty. Add items and call preview_order.",
        )

    # Gate 3: re-verify open status, diet, and allergens at placement time
    for ci in cart_items:
        err = check_dish_constraints(user, ci.dish, ci.dish.restaurant)
        if err:
            return err

    if quote.requires_reconfirm and not confirm_above_2000:
        return guardrail_error(
            reason="RECONFIRMATION_REQUIRED_ABOVE_2000",
            details={"total_amount": quote.total_amount, "threshold": 2000},
            suggestion="Order total exceeds Rs 2,000. Obtain explicit user confirmation and call place_order with confirm_above_2000=True.",
        )

    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=quote.restaurant_id,
        confirmation_id=quote.confirmation_id,
        items_snapshot=quote.items_snapshot,
        total_amount=quote.total_amount,
        delivery_address=user.delivery_address,  # Bound strictly from DB user profile
        eta_minutes=quote.eta_minutes,
        status="PLACED",
        created_at=now,
    )
    quote.status = "USED"
    db.add(order)
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    db.commit()

    return {
        "order_id": order.id,
        "status": order.status,
        "restaurant_id": order.restaurant_id,
        "items": order.items_snapshot,
        "total_amount": order.total_amount,
        "delivery_address": order.delivery_address,
        "eta_minutes": order.eta_minutes,
        "created_at": now.isoformat(),
    }


def track_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = (
        db.query(Order)
        .filter(Order.id == order_id.strip(), Order.user_id == user.id)
        .first()
    )
    if not order:
        return guardrail_error(
            reason="ORDER_NOT_FOUND",
            details={"order_id": order_id},
            suggestion="Check your order_id and try again.",
        )

    live_status = compute_order_status(order)
    if live_status != order.status:
        order.status = live_status
        db.commit()

    return {
        "order_id": order.id,
        "status": live_status,
        "restaurant_id": order.restaurant_id,
        "items": order.items_snapshot,
        "total_amount": order.total_amount,
        "delivery_address": order.delivery_address,
        "eta_minutes": order.eta_minutes,
        "created_at": order.created_at.isoformat(),
    }


def cancel_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = (
        db.query(Order)
        .filter(Order.id == order_id.strip(), Order.user_id == user.id)
        .first()
    )
    if not order:
        return guardrail_error(
            reason="ORDER_NOT_FOUND",
            details={"order_id": order_id},
            suggestion="Check your order_id and try again.",
        )

    live_status = compute_order_status(order)
    if live_status in {"OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"}:
        if live_status != order.status:
            order.status = live_status
            db.commit()
        return guardrail_error(
            reason="CANNOT_CANCEL_ORDER",
            details={"order_id": order.id, "status": live_status},
            suggestion=f"Order {order.id} is already {live_status} and cannot be cancelled.",
        )

    order.status = "CANCELLED"
    db.commit()
    return {
        "order_id": order.id,
        "status": "CANCELLED",
        "total_amount": order.total_amount,
        "message": f"Order {order.id} has been cancelled.",
    }
