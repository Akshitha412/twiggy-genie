from datetime import datetime, timedelta, timezone
from .types import Dish, Line, Profile, Restaurant

ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
ALIASES = {"peanuts": ("peanut",), "groundnut": ("peanut",), "groundnuts": ("peanut",),
           "milk": ("dairy",), "lactose": ("dairy",), "wheat": ("gluten",), "soya": ("soy",),
           "eggs": ("egg",), "tree nut": ("tree_nut",), "tree nuts": ("tree_nut",),
           "tree_nuts": ("tree_nut",), "nut": ("peanut", "tree_nut"), "nuts": ("peanut", "tree_nut")}
LARGE_ORDER_RUPEES = 2000
IST = timezone(timedelta(hours=5, minutes=30))

def normalize_allergens(raw: list[str]) -> tuple[str, ...]:
    """Use on every input. Raises on anything unrecognised instead of dropping it."""
    out: set[str] = set()
    for item in raw:
        key = item.strip().lower()
        found = ALIASES.get(key, (key,))
        if not set(found) <= ALLERGENS:
            raise ValueError(f"unknown allergen: {item}")
        out.update(found)
    return tuple(sorted(out))

def dish_violations(p: Profile, d: Dish) -> list[str]:
    """Fails closed: an unknown diet, allergen or missing tag is a violation."""
    diet_ok = {
        "veg": d.veg_type == "veg",
        "jain": d.veg_type == "veg" and d.jain_friendly is True,
        "eggetarian": d.veg_type in ("veg", "egg"),
        "nonveg": True,
    }.get(p.diet, False)
    out = [] if diet_ok else [f"DIET:{p.diet}"]
    out += [f"UNKNOWN_ALLERGEN:{a}" for a in p.allergens if a not in ALLERGENS]
    if d.allergens is None:
        return out + ["ALLERGEN_DATA_MISSING"]
    hits = set(d.allergens) & set(p.allergens)
    if "egg" in p.allergens and d.veg_type == "egg":
        hits.add("egg")
    return out + [f"ALLERGEN:{a}" for a in sorted(hits)]

def is_open(r: Restaurant, now: datetime, enforce_hours: bool = True) -> bool:
    """now must be timezone-aware. Hours are IST and may run past midnight."""
    if not r.is_open:
        return False
    if not enforce_hours:
        return True
    local = now.astimezone(IST).strftime("%H:%M")
    start, end = r.open_hours.split("-")
    if start <= end:
        return start <= local < end
    return local >= start or local < end

def cart_total(lines: list[Line]) -> int:
    return sum(l.dish.price * l.qty for l in lines)

def cart_violations(p: Profile, r: Restaurant, lines: list[Line], now: datetime,
                    enforce_hours: bool = True) -> list[str]:
    """Run at add_to_cart, preview_order and place_order."""
    out = [] if is_open(r, now, enforce_hours) else ["RESTAURANT_CLOSED"]
    if r.city != p.city:
        out.append("OUT_OF_CITY")
    if not lines:
        out.append("EMPTY_CART")
    for line in lines:
        d = line.dish
        if d.restaurant_id != r.id:
            out.append(f"MIXED_RESTAURANTS:{d.id}")
        if type(line.qty) is not int or not 1 <= line.qty <= 50:
            out.append(f"BAD_QUANTITY:{d.id}")
        out += [f"{v}:{d.id}" for v in dish_violations(p, d)]
    return out
