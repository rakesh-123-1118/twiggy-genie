from contextlib import asynccontextmanager
from typing import Any, Literal
import logging
import os
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from mcp.server.fastmcp import FastMCP, Context
from mcp.server.transport_security import TransportSecuritySettings
import core, agent, json
from fastapi.responses import StreamingResponse, FileResponse

logger = logging.getLogger(__name__)


def mcp_transport_security():
    allowed_hosts = {"localhost:*", "127.0.0.1:*", "[::1]:*"}
    allowed_hosts.update(host.strip() for host in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if host.strip())
    allowed_origins = {
        "http://localhost:*",
        "http://127.0.0.1:*",
        "http://[::1]:*",
    }
    allowed_origins.update(origin.strip() for origin in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if origin.strip())
    render_hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if render_hostname:
        allowed_hosts.add(render_hostname)
        allowed_origins.add("https://" + render_hostname)
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=sorted(allowed_hosts),
        allowed_origins=sorted(allowed_origins),
    )


mcp = FastMCP("twiggy", stateless_http=True, json_response=True,
              transport_security=mcp_transport_security())

class Item(BaseModel):
    dish_id: str
    name: str
    qty: int
    price: int
class Cart(BaseModel):
    items: list[Item]
    total: int
    delivery_fee: int
    grand_total: int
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
    food_category: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    rating: float
    eta_minutes: int

class MenuMatch(BaseModel):
    dish_id: str
    name: str
    food_category: str
    veg_type: str
    price: int
    rating: float
    eta_minutes: int
    restaurant_id: str
    restaurant: str
    cuisine: str
    match_type: str

class MenuSearch(BaseModel):
    query: str
    matches: list[MenuMatch]
    total_matches: int
    truncated: bool
class Restaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    matching_dishes: int
    distance_km: float
    eta_minutes: int
    top_dishes: list[Dish]

def token(x: Any) -> str:
    req = x if isinstance(x, Request) else x.request_context.request
    return req.headers.get("authorization", "").removeprefix("Bearer ").strip()

@mcp.tool()
def search_restaurants(ctx: Context, q: str | None = None, cuisine: str | None = None, category: str | None = None,
                       veg_only: bool = False, nonveg_only: bool = False, egg_only: bool = False,
                       jain_only: bool = False, max_price: int | None = None,
                       min_rating: float = 0, max_eta: int | None = None, min_spice: int | None = None,
                       max_spice: int | None = None, sort_by: Literal["rating", "distance", "eta"] = "rating",
                       limit: int = 10) -> list[Restaurant]:
    """Search open restaurants by name, dish name, cuisine, or food category. Results contain only safe matching dishes."""
    return core.search(core.auth(token(ctx))[1], cuisine, min_rating, limit=max(1, min(limit, 50)),
                       q=q, category=category, veg_only=veg_only,
                       nonveg_only=nonveg_only, egg_only=egg_only,
                       jain_only=jain_only,
                       max_price=max_price, max_eta=max_eta, min_spice=min_spice, max_spice=max_spice,
                       sort_by=sort_by)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str, veg_only: bool = False,
             nonveg_only: bool = False, egg_only: bool = False, jain_only: bool = False,
             min_spice: int | None = None, max_spice: int | None = None) -> list[Dish]:
    """Menu, limited to dishes safe for this user."""
    return core.menu(core.auth(token(ctx))[1], restaurant_id, veg_only=veg_only,
                     nonveg_only=nonveg_only, egg_only=egg_only, jain_only=jain_only,
                     min_spice=min_spice, max_spice=max_spice)

@mcp.tool()
def search_menu_items(ctx: Context, query: str, restaurant_name: str | None = None) -> MenuSearch:
    """Find safe exact or partial menu matches; disambiguate restaurant and item variants before adding."""
    return core.search_menu_items(core.auth(token(ctx))[1], query, restaurant_name)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set an exact cart quantity; quantity 0 removes the item. Use add_cart_item to add or increment."""
    return core.add(token(ctx), dish_id, quantity)

@mcp.tool()
def add_cart_item(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Add quantity more of a verified menu item to the existing cart."""
    return core.add_item(token(ctx), dish_id, quantity)

@mcp.tool()
def replace_cart_item(ctx: Context, old_dish_id: str, new_dish_id: str) -> Cart:
    """Replace a cart item with another safe item from the same restaurant, preserving quantity."""
    return core.replace_item(token(ctx), old_dish_id, new_dish_id)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return core.view(core.auth(token(ctx))[0])

@mcp.tool()
def clear_cart(ctx: Context) -> Cart:
    """Clear every item from the authenticated user's cart when explicitly requested."""
    return core.clear_cart(token(ctx))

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
def list_orders(ctx: Context) -> list[Order]:
    """List this user's recent simulated orders, newest first."""
    return core.order_history(token(ctx))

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


def find_llm_error(error):
    if isinstance(error, agent.LLMError):
        return error
    if isinstance(error, BaseExceptionGroup):
        for nested in error.exceptions:
            found = find_llm_error(nested)
            if found:
                return found
    return None


@app.exception_handler(core.Refused)
async def refused(_, e):
    return JSONResponse({"error": str(e)}, 401 if "bearer" in str(e) else 400)

class Profile(BaseModel):
    diet: Literal["veg", "nonveg", "jain", "eggetarian"]
    city: str = Field(min_length=1, max_length=50)
    allergens: list[str] = Field(default_factory=list, max_length=30)
    budget: int = Field(default=500, ge=0, le=100000)
    address: str = Field(default="", max_length=250)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
class Login(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=1, max_length=256)
class Signup(Login):
    password: str = Field(min_length=8, max_length=256)
    profile: Profile

@app.post("/api/eval/token")
async def eval_token(p: Profile):
    if os.getenv("EVAL_TOKEN_ENABLED", "false").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(status_code=404, detail="Test profile access is disabled.")
    return {"token": core.create_user(p.model_dump())}

@app.post("/api/signup")
async def signup(s: Signup):
    core.need(len(s.password) >= 8, "password needs 8+ characters")
    core.need(not core.db.execute("SELECT 1 FROM users WHERE email=?", (s.email,)).fetchone(), "email already registered")
    return {"token": core.create_user(s.profile.model_dump(), s.email, s.password)}

@app.post("/api/login")
async def log_in(l: Login):
    return {"token": core.login(l.email, l.password)}

@app.delete("/api/session")
async def log_out(req: Request):
    t = token(req)
    uid = core.auth(t)[0]
    SESSIONS.pop(uid, None)
    return core.logout(t)

@app.get("/api/profile")
async def get_profile(req: Request):
    return core.auth(token(req))[1]

@app.put("/api/profile")
async def put_profile(p: Profile, req: Request):
    return core.update_profile(token(req), p.model_dump())

class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    language: Literal["English", "Hindi", "Kannada", "Tamil"] = "English"
SESSIONS: dict = {}

@app.get("/healthz")
async def health():
    core.db.execute("SELECT 1")
    return {"status": "ok"}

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
            async for e in agent.turn(t, SESSIONS.setdefault(uid, {}), c.message, language=c.language):
                yield f"data: {json.dumps(e)}\n\n"
        except Exception as e:
            SESSIONS.pop(uid, None)
            provider_error = find_llm_error(e)
            if provider_error:
                logger.warning("Chat provider failure (%s)", provider_error.code)
                yield f"data: {json.dumps({'type': 'error', 'code': provider_error.code, 'message': provider_error.public_message})}\n\n"
                return
            logger.warning("Chat pipeline failed (%s)", type(e).__name__)
            message = "Genie could not complete that request. Please try again."
            yield f"data: {json.dumps({'type': 'error', 'code': 'chat_unavailable', 'message': message})}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream")

class CartItem(BaseModel):
    dish_id: str
    quantity: int = 1
class Place(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False

@app.get("/api/restaurants")
async def restaurants(req: Request, cuisine: str | None = Query(default=None, max_length=80),
                      q: str | None = Query(default=None, max_length=100),
                      category: str | None = Query(default=None, max_length=40),
                      veg_only: bool = False, nonveg_only: bool = False, egg_only: bool = False,
                      jain_only: bool = False,
                      max_price: int | None = Query(default=None, ge=0, le=100000),
                      min_rating: float = Query(default=0, ge=0, le=5),
                      max_eta: int | None = Query(default=None, ge=0, le=1440),
                      min_spice: int | None = Query(default=None, ge=0, le=5),
                      max_spice: int | None = Query(default=None, ge=0, le=5),
                      sort_by: Literal["rating", "distance", "eta"] = "rating",
                      limit: int = Query(default=20, ge=1, le=50)):
    return core.search(core.auth(token(req))[1], cuisine, min_rating, limit=limit, q=q, category=category,
                       veg_only=veg_only, nonveg_only=nonveg_only, egg_only=egg_only,
                       jain_only=jain_only, max_price=max_price, max_eta=max_eta,
                       min_spice=min_spice, max_spice=max_spice, sort_by=sort_by)

@app.get("/api/restaurants/{rid}")
async def restaurant_detail(rid: str, req: Request):
    return core.restaurant_detail(core.auth(token(req))[1], rid)

@app.get("/api/restaurants/{rid}/menu")
async def rest_menu(rid: str, req: Request):
    return core.menu(core.auth(token(req))[1], rid)

@app.post("/api/cart")
async def rest_add(i: CartItem, req: Request):
    return core.add(token(req), i.dish_id, i.quantity)

@app.post("/api/cart/add")
async def rest_add_item(i: CartItem, req: Request):
    return core.add_item(token(req), i.dish_id, i.quantity)

@app.delete("/api/cart")
async def rest_clear_cart(req: Request):
    return core.clear_cart(token(req))

@app.post("/api/orders/preview")
async def rest_preview(req: Request):
    return core.preview(token(req))

@app.get("/api/orders")
async def rest_orders(req: Request):
    return core.order_history(token(req))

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
