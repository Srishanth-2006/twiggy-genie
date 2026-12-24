from typing import Any, Literal
from pydantic import BaseModel, Field


DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


class GuardrailError(BaseModel):
    blocked: bool = True
    reason: str
    details: dict[str, Any] = Field(default_factory=dict)
    suggestion: str


class SignupRequest(BaseModel):
    email: str
    password: str = Field(min_length=4)
    name: str = "User"
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    delivery_address: str = "MG Road, Bengaluru"


class LoginRequest(BaseModel):
    email: str
    password: str


class EvalTokenRequest(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int | None = None
    delivery_address: str | None = None


class EvalTokenResponse(BaseModel):
    token: str
    user_id: str
    diet: DietType
    allergens: list[str]
    city: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    history: list[dict[str, Any]] = Field(default_factory=list)


class CartMutateRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_above_2000: bool = False
