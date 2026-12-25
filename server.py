from contextlib import asynccontextmanager
from typing import Any
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from mcp.server.fastmcp import FastMCP, Context
from mcp.server.transport_security import TransportSecuritySettings
import core, agent, json
from fastapi.responses import StreamingResponse, FileResponse

mcp = FastMCP("twiggy", stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

class Item(BaseModel):
    dish_id: str
    name: str
    qty: int
    price: int
class Cart(BaseModel):
    items: list[Item]
    total: int
    warnings: list[str]
    restaurant_id: str | None = None
    restaurant: str | None = None
    eta_minutes: int | None = None
class Preview(Cart):
    confirmation_id: str
    expires_in_seconds: int
class Order(Cart):
    order_id: str
    status: str
class Dish(BaseModel):
    id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    rating: float
    eta_minutes: int
class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    matching_dishes: int
    top_dishes: list[Dish]

def token(x: Any) -> str:
    req = x if isinstance(x, Request) else x.request_context.request
    return req.headers.get("authorization", "").removeprefix("Bearer ").strip()

@mcp.tool()
def search_restaurants(ctx: Context, cuisine: str | None = None, veg_only: bool = False, max_price: int | None = None,
                       min_rating: float = 0, max_eta: int | None = None, min_spice: int | None = None,
                       max_spice: int | None = None) -> list[Restaurant]:
    """Open restaurants in the user's city with dishes safe for their diet and allergens. max_price is per dish."""
    return core.search(core.auth(token(ctx))[1], cuisine, min_rating, veg_only=veg_only, max_price=max_price,
                       max_eta=max_eta, min_spice=min_spice, max_spice=max_spice)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[Dish]:
    """Menu, limited to dishes safe for this user."""
    return core.menu(core.auth(token(ctx))[1], restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set a dish's quantity in the cart (0 removes it)."""
    return core.add(token(ctx), dish_id, quantity)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return core.view(core.auth(token(ctx))[0])

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Show this to the user and wait for an explicit yes before place_order."""
    return core.preview(token(ctx))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_high_value: bool = False) -> Order:
    """Place the previewed order, only after the user says yes."""
    return core.place(token(ctx), confirmation_id, confirm_high_value)

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Order status."""
    return core.track(token(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel while PLACED or ACCEPTED."""
    return core.cancel(token(ctx), order_id)

mcp_app = mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(_):
    agent.validate_llm_config()
    async with mcp.session_manager.run():
        yield

app = FastAPI(lifespan=lifespan)

@app.exception_handler(core.Refused)
async def refused(_, e):
    return JSONResponse({"error": str(e)}, 401 if "bearer" in str(e) else 400)

class Profile(BaseModel):
    diet: str
    city: str
    allergens: list[str] = []
    budget: int = 500
    address: str = ""
    lat: float | None = None
    lng: float | None = None
class Login(BaseModel):
    email: str
    password: str
class Signup(Login):
    profile: Profile

@app.post("/api/eval/token")
async def eval_token(p: Profile):
    return {"token": core.create_user(p.model_dump())}

@app.post("/api/signup")
async def signup(s: Signup):
    core.need(len(s.password) >= 8, "password needs 8+ characters")
    core.need(not core.db.execute("SELECT 1 FROM users WHERE email=?", (s.email,)).fetchone(), "email already registered")
    return {"token": core.create_user(s.profile.model_dump(), s.email, s.password)}

@app.post("/api/login")
async def log_in(l: Login):
    return {"token": core.login(l.email, l.password)}

class Chat(BaseModel):
    message: str
SESSIONS: dict = {}

@app.get("/")
async def home():
    return FileResponse("static/index.html")

@app.get("/api/cart")
async def cart(req: Request):
    return core.view(core.auth(token(req))[0])

@app.post("/api/chat")
async def chat(c: Chat, req: Request):
    t = token(req)
    uid = core.auth(t)[0]
    core.learn_allergies(t, c.message)
    async def stream():
        try:
            async for e in agent.turn(t, SESSIONS.setdefault(uid, {}), c.message):
                yield f"data: {json.dumps(e)}\n\n"
        except Exception:
            SESSIONS.pop(uid, None)
            yield 'data: {"type": "reply", "text": "Genie failed. Check the LLM settings and try again."}\n\n'
    return StreamingResponse(stream(), media_type="text/event-stream")

class CartItem(BaseModel):
    dish_id: str
    quantity: int = 1
class Place(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False

@app.get("/api/restaurants")
async def restaurants(req: Request, cuisine: str | None = None, veg_only: bool = False, max_price: int | None = None,
                      min_rating: float = 0, max_eta: int | None = None):
    return core.search(core.auth(token(req))[1], cuisine, min_rating, veg_only=veg_only, max_price=max_price, max_eta=max_eta)

@app.get("/api/restaurants/{rid}/menu")
async def rest_menu(rid: str, req: Request):
    return core.menu(core.auth(token(req))[1], rid)

@app.post("/api/cart")
async def rest_add(i: CartItem, req: Request):
    return core.add(token(req), i.dish_id, i.quantity)

@app.post("/api/orders/preview")
async def rest_preview(req: Request):
    return core.preview(token(req))

@app.post("/api/orders")
async def rest_place(p: Place, req: Request):
    return core.place(token(req), p.confirmation_id, p.confirm_high_value)

@app.get("/api/orders/{oid}")
async def rest_track(oid: str, req: Request):
    return core.track(token(req), oid)

@app.post("/api/orders/{oid}/cancel")
async def rest_cancel(oid: str, req: Request):
    return core.cancel(token(req), oid)

app.mount("/", mcp_app)
