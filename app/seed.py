import json
from pathlib import Path
from app.db import SessionLocal, init_db
from app.models import Dish, Restaurant, User
from app.auth import hash_password, CITY_CENTERS
from app.guardrails import normalize_allergens

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def seed_database() -> tuple[int, int]:
    init_db()
    db = SessionLocal()
    try:
        with open(DATA_DIR / "restaurants.json", "r", encoding="utf-8") as f:
            restaurants_data = json.load(f)
        with open(DATA_DIR / "dishes.json", "r", encoding="utf-8") as f:
            dishes_data = json.load(f)

        existing_r = {r.id for r in db.query(Restaurant.id).all()}
        new_restaurants = []
        for r in restaurants_data:
            if r["id"] not in existing_r:
                new_restaurants.append(
                    Restaurant(
                        id=r["id"],
                        name=r["name"],
                        city=r["city"],
                        cuisine=r["cuisine"],
                        description=r.get("description", ""),
                        lat=float(r["lat"]),
                        lng=float(r["lng"]),
                        rating=float(r["rating"]),
                        open_hours=r["open_hours"],
                        is_open=bool(r["is_open"]),
                        price_band=int(r["price_band"]),
                    )
                )
        if new_restaurants:
            db.bulk_save_objects(new_restaurants)
            db.commit()

        existing_d = {d.id for d in db.query(Dish.id).all()}
        new_dishes = []
        for d in dishes_data:
            if d["id"] not in existing_d:
                new_dishes.append(
                    Dish(
                        id=d["id"],
                        restaurant_id=d["restaurant_id"],
                        name=d["name"],
                        veg_type=d["veg_type"],
                        jain_friendly=bool(d["jain_friendly"]),
                        spice_level=int(d["spice_level"]),
                        allergens=normalize_allergens(d.get("allergens", [])),
                        price=int(d["price"]),
                        prep_minutes=int(d["prep_minutes"]),
                        rating=float(d["rating"]),
                    )
                )
        if new_dishes:
            db.bulk_save_objects(new_dishes)
            db.commit()

        # Idempotent demo accounts for manual testing
        demo_users = [
            {
                "id": "demo-veg-blr",
                "email": "veg@twiggy.local",
                "password": "password123",
                "name": "Aarav (Veg, Peanut Allergy)",
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "delivery_address": "Indiranagar 100ft Rd, Bengaluru",
            },
            {
                "id": "demo-jain-bom",
                "email": "jain@twiggy.local",
                "password": "password123",
                "name": "Meera (Jain)",
                "diet": "jain",
                "allergens": [],
                "city": "Mumbai",
                "delivery_address": "Bandra West, Mumbai",
            },
            {
                "id": "demo-nonveg-chn",
                "email": "nonveg@twiggy.local",
                "password": "password123",
                "name": "Karthik (Non-Veg, Shellfish Allergy)",
                "diet": "nonveg",
                "allergens": ["shellfish"],
                "city": "Chennai",
                "delivery_address": "Adyar, Chennai",
            },
        ]
        for u in demo_users:
            if not db.query(User).filter(User.email == u["email"]).first():
                lat, lng = CITY_CENTERS[u["city"]]
                db.add(
                    User(
                        id=u["id"],
                        email=u["email"],
                        password_hash=hash_password(u["password"]),
                        name=u["name"],
                        diet=u["diet"],
                        allergens=u["allergens"],
                        city=u["city"],
                        delivery_address=u["delivery_address"],
                        lat=lat,
                        lng=lng,
                        is_eval=False,
                    )
                )
        db.commit()

        r_count = db.query(Restaurant).count()
        d_count = db.query(Dish).count()
        return r_count, d_count
    finally:
        db.close()


if __name__ == "__main__":
    r_cnt, d_cnt = seed_database()
    print(f"Seeded Twiggy Genie DB: {r_cnt} restaurants, {d_cnt} dishes.")
