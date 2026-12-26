import base64
import os
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import services
from app.agent import run_agent_turn
from app.auth import (
    create_bearer_token,
    get_city_coords,
    get_current_user,
    hash_password,
    verify_password,
)
from app.db import SessionLocal, get_db, init_db
from app.guardrails import normalize_allergens
from app.mcp_server import create_mcp_asgi_app, mcp
from app.models import Restaurant, User
from app.schemas import (
    CartMutateRequest,
    ChatRequest,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    PlaceOrderRequest,
    SignupRequest,
)
from app.seed import seed_database
from app.suggestions import get_suggestions

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        if db.query(Restaurant).count() == 0:
            seed_database()
    finally:
        db.close()

    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", version="1.0.0", lifespan=lifespan)

# Mount MCP Streamable HTTP server at /mcp
app.mount("/mcp", create_mcp_asgi_app())

# Serve static frontend
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
def health():
    return {"status": "ok", "service": "twiggy-genie"}


# --- Auth & Eval Token ---

def _user_summary(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "diet": user.diet,
        "allergens": user.allergens,
        "city": user.city,
        "delivery_address": user.delivery_address,
        "budget": user.budget,
    }


@app.post("/api/auth/signup")
def signup(req: SignupRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == req.email.strip().lower()).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    lat, lng = get_city_coords(req.city)
    user = User(
        id=f"usr-{uuid.uuid4().hex[:12]}",
        email=req.email.strip().lower(),
        password_hash=hash_password(req.password),
        name=req.name.strip() or "User",
        diet=req.diet,
        allergens=normalize_allergens(req.allergens),
        city=req.city.strip(),
        delivery_address=req.delivery_address.strip(),
        lat=lat,
        lng=lng,
        is_eval=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": create_bearer_token(user), "user": _user_summary(user)}


@app.post("/api/auth/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email.strip().lower()).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"token": create_bearer_token(user), "user": _user_summary(user)}


@app.get("/api/auth/me")
def me(user: User = Depends(get_current_user)):
    return _user_summary(user)


@app.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(req: EvalTokenRequest, db: Session = Depends(get_db)):
    lat, lng = get_city_coords(req.city)
    norm_allergens = normalize_allergens(req.allergens)
    uid = f"eval-{uuid.uuid4().hex[:12]}"
    addr = (req.delivery_address or f"City Center, {req.city}").strip()
    user = User(
        id=uid,
        email=f"{uid}@eval.local",
        password_hash=None,
        name=f"Eval User ({req.diet})",
        diet=req.diet,
        allergens=norm_allergens,
        city=req.city.strip(),
        delivery_address=addr,
        lat=lat,
        lng=lng,
        budget=req.budget,
        is_eval=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_bearer_token(user)
    return EvalTokenResponse(
        token=token,
        user_id=user.id,
        diet=user.diet,
        allergens=user.allergens,
        city=user.city,
    )


# --- Commerce REST API ---

@app.get("/api/suggestions")
def rest_suggestions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_suggestions(db, user)


@app.get("/api/restaurants")
def rest_search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    veg_only: bool | None = None,
    max_price: float | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.search_restaurants(
        db,
        user,
        city=city,
        cuisine=cuisine,
        query=query,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        veg_only=veg_only,
        max_price=max_price,
        include_description=True,
    )


@app.get("/api/restaurants/{restaurant_id}/menu")
def rest_get_menu(
    restaurant_id: str,
    max_price: int | None = None,
    spice_level_min: int | None = None,
    spice_level_max: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.get_menu(
        db,
        user,
        restaurant_id=restaurant_id,
        max_price=max_price,
        spice_level_min=spice_level_min,
        spice_level_max=spice_level_max,
        include_description=True,
    )


@app.get("/api/cart")
def rest_view_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@app.post("/api/cart/items")
def rest_add_to_cart(
    req: CartMutateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.add_to_cart(db, user, dish_id=req.dish_id, quantity=req.quantity)


@app.patch("/api/cart/items/{dish_id}")
def rest_update_cart_item(
    dish_id: str,
    req: CartMutateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.update_cart_item(db, user, dish_id=dish_id, quantity=req.quantity)


@app.delete("/api/cart/items/{dish_id}")
def rest_remove_from_cart(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.remove_from_cart(db, user, dish_id=dish_id)


@app.delete("/api/cart")
def rest_clear_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.clear_cart(db, user)


@app.post("/api/orders/preview")
def rest_preview_order(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return services.preview_order(db, user)


@app.post("/api/orders")
def rest_place_order(
    req: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.place_order(
        db,
        user,
        confirmation_id=req.confirmation_id,
        confirm_above_2000=req.confirm_above_2000,
    )


@app.get("/api/orders/{order_id}")
def rest_track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.track_order(db, user, order_id=order_id)


@app.post("/api/orders/{order_id}/cancel")
def rest_cancel_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return services.cancel_order(db, user, order_id=order_id)


# --- Genie Chat Agent ---

@app.post("/api/chat")
def chat(
    req: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return run_agent_turn(db, user, message=req.message, history=req.history)


class VoiceTranscribeRequest(BaseModel):
    audio_base64: str
    mime_type: str = "audio/webm"


@app.post("/api/voice/transcribe")
def transcribe_voice(
    req: VoiceTranscribeRequest,
    user: User = Depends(get_current_user),
):
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured for voice transcription.")

    raw_b64 = (req.audio_base64 or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        audio_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 audio payload.")

    if not audio_bytes or len(audio_bytes) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Audio payload must be between 1 byte and 2 MB.")

    mime = (req.mime_type or "audio/webm").split(";")[0].strip().lower()
    if not mime.startswith("audio/"):
        raise HTTPException(status_code=400, detail="Unsupported audio MIME type.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=20000))
    transcribe_prompt = (
        "Transcribe the spoken audio strictly into English (Latin alphabet only, Indian English food-ordering accent). "
        "Output ONLY the exact words spoken by the user in English. "
        "NEVER translate into Hindi, NEVER switch to Hindi/Hinglish when English is spoken, and NEVER output Devanagari script. "
        "Use standard English spellings for Indian dishes (e.g., masala dosa, biryani, paneer). "
        "Do NOT guess or invent words; if there is only silence, static, or no clear human speech, output exactly NO_SPEECH."
    )
    try:
        resp = client.models.generate_content(
            model=model,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime),
                transcribe_prompt,
            ],
        )
        raw_text = (resp.text or "").strip()
        if re.search(r"[\u0900-\u097f]", raw_text):
            retry_resp = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime),
                    "Transcribe ONLY in English (ASCII/Latin script). No Hindi script, no Devanagari, no translation. Output NO_SPEECH if unclear.",
                ],
            )
            raw_text = re.sub(r"[\u0900-\u097f]+", "", (retry_resp.text or "")).strip()
        is_silence = raw_text.upper() in {"NO_SPEECH", "NONE", "SILENCE", '""', "''"} or bool(re.fullmatch(r"[\d:.\-\s]*", raw_text))
        text = "" if is_silence else raw_text
        return {"text": text}
    except APIError as exc:
        raise HTTPException(status_code=502, detail=f"Voice transcription unavailable ({exc}).")
