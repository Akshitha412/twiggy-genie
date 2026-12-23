"""Business logic shared by the REST API and, later, the MCP tools."""
import json, os
from datetime import datetime, timezone
from .domain.eta import eta_minutes
from .domain.guardrails import dish_violations, is_open
from .domain.types import Dish, Profile, Restaurant

STRICTNESS = ["nonveg", "eggetarian", "veg", "jain"]

def profile_of(con, user) -> Profile:
    """The saved profile plus anything added in chat. Extras can only tighten it."""
    diet, allergens = user["diet"], set(json.loads(user["allergens"]))
    extra = con.execute("select * from cart_restrictions where user_id = ?", (user["id"],)).fetchone()
    if extra:
        diet = max(diet, extra["diet"] or diet, key=STRICTNESS.index)
        allergens |= set(json.loads(extra["allergens"]))
    return Profile(diet, tuple(sorted(allergens)), user["city"], user["budget"])

def _restaurant(row) -> Restaurant:
    values = {k: row[k] for k in Restaurant.__annotations__}
    return Restaurant(**{**values, "is_open": bool(values["is_open"])})

def _dish(row) -> Dish:
    values = {k: row[k] for k in Dish.__annotations__}
    return Dish(**{**values, "jain_friendly": bool(values["jain_friendly"]),
                   "allergens": tuple(json.loads(values["allergens"]))})

def _open(r: Restaurant) -> bool:
    return is_open(r, datetime.now(timezone.utc), os.getenv("ENFORCE_HOURS", "true") != "false")

def _view(d: Dish, r: Restaurant, user) -> dict:
    return {"dish_id": d.id, "name": d.name, "price": d.price, "spice_level": d.spice_level,
            "veg_type": d.veg_type, "allergens": list(d.allergens), "rating": d.rating,
            "eta_minutes": eta_minutes(d.prep_minutes, (r.lat, r.lng), (user["lat"], user["lng"]))}

def search(con, user, q=None, cuisine=None, veg=None, max_price=None, min_rating=None,
           max_eta=None, min_spice=None, limit=10, name=None) -> list[dict]:
    """Only open restaurants in the user's city, and only dishes this user may eat.
    Restaurant descriptions are untrusted and are never returned."""
    p, out = profile_of(con, user), []
    for row in con.execute("select * from restaurants where city = ? order by rating desc", (p.city,)):
        r = _restaurant(row)
        if not _open(r) or (name and name.lower() not in r.name.lower()) \
                or (cuisine and r.cuisine.lower() != cuisine.lower()) \
                or (min_rating is not None and r.rating < min_rating):
            continue
        matches = []
        for d in map(_dish, con.execute("select * from dishes where restaurant_id = ? order by rating desc", (r.id,))):
            if dish_violations(p, d) or (q and q.lower() not in d.name.lower()) \
                    or (veg and d.veg_type != "veg") \
                    or (max_price is not None and d.price > max_price) \
                    or (min_spice is not None and d.spice_level < min_spice):
                continue
            view = _view(d, r, user)
            if max_eta is None or view["eta_minutes"] <= max_eta:
                matches.append(view)
        if matches:
            out.append({"restaurant_id": r.id, "name": r.name, "cuisine": r.cuisine,
                        "rating": r.rating, "dishes": matches[:5]})
        if len(out) == limit:
            break
    return out

def menu(con, user, restaurant_id: str) -> dict | None:
    row = con.execute("select * from restaurants where id = ?", (restaurant_id,)).fetchone()
    if row is None:
        return None
    r, p = _restaurant(row), profile_of(con, user)
    dishes = [_dish(x) for x in con.execute("select * from dishes where restaurant_id = ?", (r.id,))]
    safe = [_view(d, r, user) for d in dishes if not dish_violations(p, d)]
    return {"restaurant_id": r.id, "name": r.name, "city": r.city, "is_open": _open(r),
            "delivers_to_you": r.city == p.city, "dishes": safe, "hidden_unsafe": len(dishes) - len(safe)}
