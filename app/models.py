from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import relationship
from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=True)
    name = Column(String(120), nullable=False, default="Guest User")
    diet = Column(String(32), nullable=False, default="veg")  # veg | jain | eggetarian | nonveg
    allergens = Column(JSON, nullable=False, default=list)
    city = Column(String(64), nullable=False, default="Bengaluru")
    delivery_address = Column(String(500), nullable=False, default="MG Road, Bengaluru")
    lat = Column(Float, nullable=False, default=12.9716)
    lng = Column(Float, nullable=False, default=77.5946)
    budget = Column(Integer, nullable=True)
    is_eval = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(String(16), primary_key=True)  # R001..R120
    name = Column(String(200), nullable=False)
    city = Column(String(64), nullable=False, index=True)
    cuisine = Column(String(64), nullable=False, index=True)
    description = Column(String(1000), nullable=False, default="")
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    rating = Column(Float, nullable=False)
    open_hours = Column(String(32), nullable=False)
    is_open = Column(Boolean, nullable=False, default=True)
    price_band = Column(Integer, nullable=False)

    dishes = relationship("Dish", back_populates="restaurant", cascade="all, delete-orphan")


class Dish(Base):
    __tablename__ = "dishes"

    id = Column(String(16), primary_key=True)  # D0001..D3000
    restaurant_id = Column(String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    veg_type = Column(String(16), nullable=False, index=True)  # veg | egg | nonveg
    jain_friendly = Column(Boolean, nullable=False, default=False)
    spice_level = Column(Integer, nullable=False, default=0)  # 0..5
    allergens = Column(JSON, nullable=False, default=list)
    price = Column(Integer, nullable=False)
    prep_minutes = Column(Integer, nullable=False)
    rating = Column(Float, nullable=False)

    restaurant = relationship("Restaurant", back_populates="dishes")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("user_id", "dish_id", name="uq_cart_user_dish"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id = Column(String(16), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    dish = relationship("Dish")


class OrderQuote(Base):
    __tablename__ = "order_quotes"

    confirmation_id = Column(String(64), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(16), nullable=False)
    items_snapshot = Column(JSON, nullable=False)
    total_amount = Column(Integer, nullable=False)
    eta_minutes = Column(Integer, nullable=False)
    requires_reconfirm = Column(Boolean, nullable=False, default=False)
    status = Column(String(24), nullable=False, default="ACTIVE")  # ACTIVE | USED | INVALIDATED
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class QuoteApproval(Base):
    __tablename__ = "quote_approvals"

    confirmation_id = Column(String(64), ForeignKey("order_quotes.confirmation_id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    confirmations_count = Column(Integer, nullable=False, default=0)
    last_turn_id = Column(String(64), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class Order(Base):
    __tablename__ = "orders"

    id = Column(String(32), primary_key=True)
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(16), ForeignKey("restaurants.id"), nullable=False)
    confirmation_id = Column(String(64), nullable=False)
    items_snapshot = Column(JSON, nullable=False)
    total_amount = Column(Integer, nullable=False)
    delivery_address = Column(String(500), nullable=False)
    eta_minutes = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="PLACED")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
