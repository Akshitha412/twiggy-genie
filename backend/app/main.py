import asyncio, json, logging, sqlite3, uuid
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from starlette.routing import Route
from pydantic import BaseModel, ConfigDict, Field
from . import commerce, db, mcp_server, orders, simulator
from . import agent
from .auth import bearer, check_password, current_user, get_db, hash_password, make_token, secret, user_from_token
from .domain.guardrails import normalize_allergens

@asynccontextmanager
async def lifespan(app: FastAPI):
    secret()  # refuse to start without one
    db.init()
    seed_demo_user()
    task = asyncio.create_task(simulator.run())
    server, app.state.mcp_app = mcp_server.build_app()
    async with server.session_manager.run():
        yield
    task.cancel()

app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
class McpEndpoint:
    """Serves /mcp exactly (no redirect) and rejects bad tokens with HTTP 401."""
    async def __call__(self, scope, receive, send):
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        scheme, _, token = header.partition(" ")
        con = db.connect()
        try:
            user = user_from_token(con, token) if scheme.lower() == "bearer" else None
        finally:
            con.close()
        if user is None:
            response = JSONResponse({"error": "Invalid or missing token"}, 401, {"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        await scope["app"].state.mcp_app(scope, receive, send)

app.router.routes.append(Route("/mcp", McpEndpoint()))
CITY_ALIASES = {"bangalore": "bengaluru", "bombay": "mumbai", "new delhi": "delhi", "madras": "chennai"}

class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str]
    city: str
    budget: int = Field(gt=0, le=100000)

class Signup(Profile):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=128)
    address: str = Field(min_length=3, max_length=300)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

class Login(BaseModel):
    email: str
    password: str = Field(max_length=128)

def create_user(con, p: Profile, email, password_hash, address, lat=None, lng=None) -> str:
    try:
        allergens = normalize_allergens(p.allergens)
    except ValueError as e:
        raise HTTPException(422, str(e))
    name = p.city.strip().lower()
    centre = con.execute("select city, avg(lat) lat, avg(lng) lng from restaurants "
                         "where lower(city) = ? group by city", (CITY_ALIASES.get(name, name),)).fetchone()
    if centre is None:
        raise HTTPException(422, f"Unsupported city: {p.city}")
    user_id = str(uuid.uuid4())
    try:
        with con:
            con.execute("insert into users (id,email,password_hash,diet,allergens,city,address,lat,lng,budget) "
                        "values (?,?,?,?,?,?,?,?,?,?)",
                        (user_id, email.lower(), password_hash, p.diet, json.dumps(allergens), centre["city"], address,
                         centre["lat"] if lat is None else lat, centre["lng"] if lng is None else lng, p.budget))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered")
    return user_id

DEMO_EMAIL, DEMO_PASSWORD = "demo@twiggygenie.app", "demo-password-123"  # public on purpose

def seed_demo_user():
    """Recreated on start, because the free host loses its database on restart."""
    con = db.connect()
    try:
        if not con.execute("select 1 from users where email = ?", (DEMO_EMAIL,)).fetchone():
            profile = Profile(diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
            create_user(con, profile, DEMO_EMAIL, hash_password(DEMO_PASSWORD), "12 MG Road")
    finally:
        con.close()

@app.get("/health")
def health(con=Depends(get_db)):
    return {"status": "ok", "dishes": con.execute("select count(*) from dishes").fetchone()[0]}

@app.post("/api/eval/token")
def eval_token(profile: Profile, con=Depends(get_db)):
    # "!" is not a valid hash format, and the .invalid email cannot be used to log in.
    user_id = create_user(con, profile, f"{uuid.uuid4()}@eval.invalid", "!", "City centre")
    return {"token": make_token(user_id)}

@app.post("/api/signup", status_code=201)
def signup(body: Signup, con=Depends(get_db)):
    if body.email.lower().endswith(".invalid"):
        raise HTTPException(422, "Invalid email")
    user_id = create_user(con, body, body.email, hash_password(body.password), body.address, body.lat, body.lng)
    return {"token": make_token(user_id)}

@app.post("/api/login")
def login(body: Login, con=Depends(get_db)):
    user = con.execute("select * from users where email = ?", (body.email.lower(),)).fetchone()
    if user is None or user["password_hash"] == "!" or not check_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Wrong email or password")
    return {"token": make_token(user["id"])}

@app.get("/api/me")
def me(user=Depends(current_user)):
    return {**{k: user[k] for k in ("diet", "city", "address", "budget")},
            "allergens": json.loads(user["allergens"])}

@app.get("/api/restaurants")
def restaurants(q: str | None = None, cuisine: str | None = None, veg: bool | None = None,
                max_price: int | None = None, min_rating: float | None = None, max_eta: int | None = None,
                min_spice: int | None = None, limit: int = Query(10, ge=1, le=30),
                user=Depends(current_user), con=Depends(get_db)):
    return commerce.search(con, user, q, cuisine, veg, max_price, min_rating, max_eta, min_spice, limit)

@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user=Depends(current_user), con=Depends(get_db)):
    result = commerce.menu(con, user, restaurant_id)
    if result is None:
        raise HTTPException(404, "Restaurant not found")
    return result

@app.exception_handler(orders.OrderError)
def order_error(_, e: orders.OrderError):
    status = 404 if e.code.endswith("NOT_FOUND") else 409
    return JSONResponse({"error": e.code, "violations": e.violations}, status)

class CartItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dish_id: str
    qty: int = Field(1, ge=0, le=50)
    replace_cart: bool = False
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    avoid_allergens: list[str] = []

class Placement(BaseModel):
    confirmation_id: str

@app.get("/api/cart")
def view_cart(user=Depends(current_user), con=Depends(get_db)):
    return orders.view_cart(con, user)

@app.post("/api/cart/items")
def add_to_cart(item: CartItem, user=Depends(current_user), con=Depends(get_db)):
    return orders.add_to_cart(con, user, **item.model_dump())

@app.delete("/api/cart", status_code=204)
def clear_cart(user=Depends(current_user), con=Depends(get_db)):
    orders.clear_cart(con, user)

@app.post("/api/orders/preview")
def preview_order(user=Depends(current_user), con=Depends(get_db)):
    return orders.preview_order(con, user)

@app.post("/api/orders")
def place_order(body: Placement, user=Depends(current_user), con=Depends(get_db)):
    return orders.place_order(con, user, body.confirmation_id)

@app.get("/api/orders/{order_id}")
def track_order(order_id: str, user=Depends(current_user), con=Depends(get_db)):
    return orders.track_order(con, user, order_id)

@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str, user=Depends(current_user), con=Depends(get_db)):
    return orders.cancel_order(con, user, order_id)

@app.get("/")
def home():
    return FileResponse(Path(__file__).parent / "static" / "index.html")

class Message(BaseModel):
    message: str = Field(min_length=1, max_length=1000)

@app.post("/api/chat")
def chat(body: Message, user=Depends(current_user), cred: HTTPAuthorizationCredentials = Depends(bearer),
         con=Depends(get_db)):
    past = orders.usual(con, user)
    async def stream():
        try:
            async for event in agent.chat(user["id"], cred.credentials, body.message,
                                          f"city {user['city']}, diet {user['diet']}, allergies {user['allergens']}", past):
                yield json.dumps(event) + "\n"
        except Exception:
            logging.exception("chat failed")
            yield json.dumps({"type": "reply", "text": "Genie is unavailable right now. Please try again."}) + "\n"
    return StreamingResponse(stream(), media_type="application/x-ndjson")

@app.get("/api/orders/{order_id}/events")
def order_events(order_id: str, user=Depends(current_user), con=Depends(get_db)):
    """Server-Sent Events: one message per status change, closed when the order is finished."""
    orders.track_order(con, user, order_id)  # 404 before streaming if it isn't this user's order

    async def stream():
        last, quiet = None, 0
        while True:
            own = db.connect()
            try:
                order = orders.track_order(own, user, order_id)
            finally:
                own.close()
            if order["status"] != last:
                last, quiet = order["status"], 0
                yield f"data: {json.dumps(order)}\n\n"
                if last in ("DELIVERED", "CANCELLED"):
                    return
            elif (quiet := quiet + 1) % 15 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

@app.get("/api/usual")
def get_usual(user=Depends(current_user), con=Depends(get_db)):
    return orders.usual(con, user)
