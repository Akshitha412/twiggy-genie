import time
from app.db import connect
from app.simulator import tick
from test_api import auth, client  # noqa: F401 (client is a fixture)

def safe_dishes(client, h):
    return client.get("/api/restaurants?limit=30", headers=h).json()

def add(client, h, dish, qty=1, **extra):
    return client.post("/api/cart/items", headers=h, json={"dish_id": dish["dish_id"], "qty": qty, **extra})

def preview(client, h):
    return client.post("/api/orders/preview", headers=h).json()["confirmation_id"]

def place(client, h, cid):
    return client.post("/api/orders", headers=h, json={"confirmation_id": cid})

def test_order_lifecycle_and_reuse(client):
    h = auth(client)
    add(client, h, safe_dishes(client, h)[0]["dishes"][0])
    cid = preview(client, h)
    order = place(client, h, cid).json()
    assert order["status"] == "PLACED"
    assert place(client, h, cid).json()["error"] == "USED"
    con = connect()
    tick(con, time.time() + 1000, 30)
    con.close()
    url = f"/api/orders/{order['order_id']}"
    assert client.get(url, headers=h).json()["status"] == "DELIVERED"
    assert client.post(url + "/cancel", headers=h).json()["error"] == "CANNOT_CANCEL"
    assert client.get(url, headers=auth(client)).status_code == 404

def test_cancel(client):
    h = auth(client)
    add(client, h, safe_dishes(client, h)[0]["dishes"][0])
    order = place(client, h, preview(client, h)).json()
    assert client.post(f"/api/orders/{order['order_id']}/cancel", headers=h).json()["status"] == "CANCELLED"

def test_confirmation_is_required_and_private(client):
    h, other = auth(client), auth(client)
    dish = safe_dishes(client, h)[0]["dishes"][0]
    add(client, h, dish)
    add(client, other, dish)
    cid = preview(client, h)
    assert place(client, h, "made-up").json()["error"] == "INVALID"
    assert place(client, other, cid).json()["error"] == "INVALID"
    add(client, h, dish, 2)
    assert place(client, h, cid).json()["error"] == "CART_CHANGED"

def test_large_order_needs_a_second_id(client):
    h = auth(client)
    add(client, h, safe_dishes(client, h)[0]["dishes"][0], 50)
    first = place(client, h, preview(client, h)).json()
    assert first["status"] == "NEEDS_SECOND_CONFIRMATION"
    assert place(client, h, first["confirmation_id"]).json()["status"] == "PLACED"

def test_unsafe_dish_refused(client):
    h = auth(client, allergens=[])
    wide = auth(client, diet="nonveg", allergens=[])
    meat = next(d for r in safe_dishes(client, wide) for d in r["dishes"] if d["veg_type"] == "nonveg")
    assert add(client, h, meat).json()["error"] == "UNSAFE_OR_UNAVAILABLE"

def test_restriction_said_in_chat_sticks(client):
    h = auth(client, allergens=[])
    dairy = next(d for r in safe_dishes(client, h) for d in r["dishes"] if "dairy" in d["allergens"])
    assert add(client, h, dairy, avoid_allergens=["milk"]).status_code == 409
    assert add(client, h, dairy).status_code == 409
    assert all("dairy" not in d["allergens"] for r in safe_dishes(client, h) for d in r["dishes"])

def test_quantity_zero_removes_and_one_restaurant_only(client):
    h = auth(client)
    found = safe_dishes(client, h)
    a, b = found[0]["dishes"][0], found[1]["dishes"][0]
    add(client, h, a)
    assert add(client, h, b).json()["error"] == "CART_HAS_ANOTHER_RESTAURANT"
    assert add(client, h, b, replace_cart=True).json()["items"][0]["dish_id"] == b["dish_id"]
    assert add(client, h, b, 0).json()["items"] == []
