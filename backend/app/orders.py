"""Cart, confirmation and order rules. REST now, MCP tools next: both call these."""
import json, time, uuid
from contextlib import contextmanager
from dataclasses import astuple
from . import commerce
from .domain.confirmation import Confirmation, hash_cart, issue, verify
from .domain.eta import eta_minutes
from .domain.guardrails import LARGE_ORDER_RUPEES, cart_total, cart_violations, normalize_allergens
from .domain.types import Line

class OrderError(Exception):
    def __init__(self, code: str, violations: list[str] | None = None):
        super().__init__(code)
        self.code, self.violations = code, violations or []

@contextmanager
def tx(con):
    con.execute("begin immediate")  # one writer at a time
    try:
        yield
    except BaseException:
        con.rollback()
        raise
    con.commit()

def _load(con, user):
    cart = con.execute("select * from carts where user_id = ?", (user["id"],)).fetchone()
    if cart is None:
        return None, []
    r = commerce._restaurant(con.execute("select * from restaurants where id = ?",
                                         (cart["restaurant_id"],)).fetchone())
    rows = con.execute("select d.*, c.qty from cart_items c join dishes d on d.id = c.dish_id "
                       "where c.user_id = ? order by d.id", (user["id"],))
    return r, [Line(commerce._dish(x), x["qty"]) for x in rows]

def _check(con, user, r, lines):
    problems = cart_violations(commerce.profile_of(con, user), r, lines, commerce.datetime.now(commerce.timezone.utc),
                               commerce.os.getenv("ENFORCE_HOURS", "true") != "false")
    if problems:
        raise OrderError("UNSAFE_OR_UNAVAILABLE", problems)

def view_cart(con, user) -> dict:
    r, lines = _load(con, user)
    p = commerce.profile_of(con, user)
    items = [{"dish_id": l.dish.id, "name": l.dish.name, "qty": l.qty, "price": l.dish.price,
              "line_total": l.dish.price * l.qty} for l in lines]
    total = cart_total(lines)
    return {"restaurant_id": r.id if r else None, "restaurant": r.name if r else None, "items": items,
            "total": total, "over_budget": bool(p.budget and total > p.budget),
            "eta_minutes": eta_minutes(max(l.dish.prep_minutes for l in lines), (r.lat, r.lng),
                                       (user["lat"], user["lng"])) if lines else None,
            "applied_diet": p.diet, "applied_allergens": list(p.allergens)}

def _restrict(con, user, diet, avoid):
    if diet is None and not avoid:
        return
    if diet is not None and diet not in commerce.STRICTNESS:
        raise OrderError("UNKNOWN_DIET")
    try:
        new = set(normalize_allergens(avoid or []))
    except ValueError as e:
        raise OrderError("UNKNOWN_ALLERGEN", [str(e)])
    old = con.execute("select * from cart_restrictions where user_id = ?", (user["id"],)).fetchone()
    if old:
        new |= set(json.loads(old["allergens"]))
        diet = max(diet or old["diet"], old["diet"] or diet, key=commerce.STRICTNESS.index) \
            if (diet or old["diet"]) else None
    with tx(con):
        con.execute("insert or replace into cart_restrictions values (?,?,?)",
                    (user["id"], diet, json.dumps(sorted(new))))

def add_to_cart(con, user, dish_id: str, qty: int = 1, replace_cart: bool = False,
                diet: str | None = None, avoid_allergens: list[str] | None = None) -> dict:
    """qty is the new quantity for this dish, not an increment. qty=0 removes it."""
    if type(qty) is not int or not 0 <= qty <= 50:
        raise OrderError("BAD_QUANTITY")
    _restrict(con, user, diet, avoid_allergens)  # kept even if the add below is refused
    with tx(con):
        row = con.execute("select * from dishes where id = ?", (dish_id,)).fetchone()
        if row is None:
            raise OrderError("DISH_NOT_FOUND")
        d = commerce._dish(row)
        cart = con.execute("select restaurant_id from carts where user_id = ?", (user["id"],)).fetchone()
        if qty == 0:
            con.execute("delete from cart_items where user_id = ? and dish_id = ?", (user["id"], d.id))
            con.execute("delete from carts where user_id = ? and not exists "
                        "(select 1 from cart_items where user_id = ?)", (user["id"], user["id"]))
        else:
            r = commerce._restaurant(con.execute("select * from restaurants where id = ?",
                                                 (d.restaurant_id,)).fetchone())
            _check(con, user, r, [Line(d, qty)])
            if cart and cart["restaurant_id"] != r.id:
                if not replace_cart:
                    raise OrderError("CART_HAS_ANOTHER_RESTAURANT")
                con.execute("delete from carts where user_id = ?", (user["id"],))
            con.execute("insert or ignore into carts values (?,?)", (user["id"], r.id))
            con.execute("insert into cart_items values (?,?,?) on conflict (user_id, dish_id) "
                        "do update set qty = excluded.qty", (user["id"], d.id, qty))
    return view_cart(con, user)

def clear_cart(con, user) -> None:
    with tx(con):
        con.execute("delete from carts where user_id = ?", (user["id"],))
        con.execute("delete from cart_restrictions where user_id = ?", (user["id"],))

def _save(con, c: Confirmation):
    con.execute("insert into confirmations values (?,?,?,?,?,?,?)", astuple(c))

def preview_order(con, user) -> dict:
    with tx(con):
        r, lines = _load(con, user)
        if not lines:
            raise OrderError("EMPTY_CART")
        _check(con, user, r, lines)
        c = issue(user["id"], r.id, user["address"], lines, time.time())
        _save(con, c)
        return {**view_cart(con, user), "address": user["address"], "confirmation_id": c.id,
                "expires_in_seconds": int(c.expires_at - time.time()),
                "large_order": c.total > LARGE_ORDER_RUPEES}

def place_order(con, user, confirmation_id: str) -> dict:
    with tx(con):  # check, consume and insert together, so one id can never place two orders
        row = con.execute("select * from confirmations where id = ?", (confirmation_id,)).fetchone()
        c = Confirmation(**{**dict(row), "second_step": bool(row["second_step"])}) if row else None
        r, lines = _load(con, user)
        now = time.time()
        verdict = verify(c, user["id"], hash_cart(r.id, user["address"], lines) if r else "", now)
        if verdict not in ("OK", "NEEDS_SECOND_CONFIRMATION"):
            raise OrderError(verdict)
        _check(con, user, r, lines)
        con.execute("update confirmations set used_at = ? where id = ?", (now, c.id))
        if verdict == "NEEDS_SECOND_CONFIRMATION":
            again = issue(user["id"], r.id, user["address"], lines, now, second_step=True)
            _save(con, again)
            return {"status": verdict, "confirmation_id": again.id, "total": again.total,
                    "message": f"Over Rs {LARGE_ORDER_RUPEES}. Nothing is ordered yet. Ask the user again."}
        order_id = str(uuid.uuid4())
        items = [{"dish_id": l.dish.id, "name": l.dish.name, "qty": l.qty, "price": l.dish.price} for l in lines]
        con.execute("insert into orders (id,user_id,restaurant_id,confirmation_id,items,total,address,created_at) "
                    "values (?,?,?,?,?,?,?,?)", (order_id, user["id"], r.id, c.id, json.dumps(items),
                                                 c.total, user["address"], int(now)))
        con.execute("delete from carts where user_id = ?", (user["id"],))
        con.execute("delete from cart_restrictions where user_id = ?", (user["id"],))
    return track_order(con, user, order_id)

def track_order(con, user, order_id: str) -> dict:
    row = con.execute("select * from orders where id = ? and user_id = ?", (order_id, user["id"])).fetchone()
    if row is None:
        raise OrderError("ORDER_NOT_FOUND")
    return {"order_id": row["id"], "status": row["status"], "total": row["total"],
            "items": json.loads(row["items"]), "address": row["address"]}

def cancel_order(con, user, order_id: str) -> dict:
    with tx(con):
        done = con.execute("update orders set status = 'CANCELLED' where id = ? and user_id = ? "
                           "and status in ('PLACED','ACCEPTED')", (order_id, user["id"])).rowcount
    order = track_order(con, user, order_id)
    if not done:
        raise OrderError("CANNOT_CANCEL", [order["status"]])
    return order

def usual(con, user) -> dict | None:
    """The order this user has repeated most (latest wins a tie). Cancelled orders don't count."""
    rows = con.execute("select o.items, o.restaurant_id, r.name from orders o join restaurants r "
                       "on r.id = o.restaurant_id where o.user_id = ? and o.status != 'CANCELLED' "
                       "order by o.created_at, o.rowid", (user["id"],))
    seen = {}
    for n, row in enumerate(rows):
        items = json.loads(row["items"])
        key = (row["restaurant_id"], tuple(sorted((i["dish_id"], i["qty"]) for i in items)))
        seen[key] = (seen.get(key, (0,))[0] + 1, n, {"restaurant": row["name"], "items": items})
    return max(seen.values(), key=lambda v: v[:2])[2] if seen else None
