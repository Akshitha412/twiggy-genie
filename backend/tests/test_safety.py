import json, sqlite3
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import pytest
from app.domain.confirmation import TTL_SECONDS, hash_cart, issue, verify
from app.domain.eta import eta_minutes
from app.domain.guardrails import cart_violations, dish_violations, is_open, normalize_allergens
from app.domain.types import Dish, Line, Profile, Restaurant

ROOT = Path(__file__).parents[2]
load = lambda n: json.loads((ROOT / "data" / f"{n}.json").read_text())
DISHES = [Dish(**{**d, "allergens": tuple(d["allergens"])}) for d in load("dishes")]
RS = [Restaurant(**{k: r[k] for k in Restaurant.__annotations__}) for r in load("restaurants")]
VEG = Profile("veg", ("peanut",), "Bengaluru")
NOON = datetime(2026, 12, 22, 6, 30, tzinfo=timezone.utc)  # 12:00 IST

def test_allowed_dishes_respect_diet_and_allergen():
    ok = [d for d in DISHES if not dish_violations(Profile("jain", ("gluten",), "Delhi"), d)]
    assert ok and all(d.veg_type == "veg" and d.jain_friendly and "gluten" not in d.allergens for d in ok)

def test_allergen_spellings():
    assert normalize_allergens([" Peanuts "]) == ("peanut",)
    assert normalize_allergens(["nuts"]) == ("peanut", "tree_nut")
    with pytest.raises(ValueError):
        normalize_allergens(["sesame"])

def test_fails_closed():
    assert dish_violations(replace(VEG, allergens=("sesame",)), DISHES[0])
    assert dish_violations(VEG, replace(DISHES[0], allergens=None))
    assert dish_violations(replace(VEG, diet="vegan"), DISHES[0])

def test_hours():
    r = replace(RS[0], is_open=True, open_hours="18:00-02:00")
    assert not is_open(r, NOON)
    assert is_open(r, datetime(2026, 12, 22, 19, 30, tzinfo=timezone.utc))  # 01:00 IST
    assert not is_open(replace(r, is_open=False), NOON, enforce_hours=False)

def test_cart_rejects_mixed_and_bad_quantity():
    v = cart_violations(VEG, RS[0], [Line(DISHES[25], 0)], NOON)
    assert any(x.startswith("MIXED") for x in v) and any(x.startswith("BAD_QUANTITY") for x in v)

def test_confirmation():
    c = issue("u1", "R001", "home", [Line(DISHES[0], 1)], 0)
    assert verify(c, "u1", c.cart_hash, 1) == "OK"
    assert verify(c, "u2", c.cart_hash, 1) == "INVALID"
    assert verify(c, "u1", c.cart_hash, TTL_SECONDS) == "EXPIRED"
    assert verify(replace(c, used_at=1), "u1", c.cart_hash, 2) == "USED"
    assert verify(c, "u1", hash_cart("R001", "home", [Line(DISHES[0], 2)]), 1) == "CART_CHANGED"
    big = issue("u1", "R001", "home", [Line(DISHES[0], 10)], 0)
    assert verify(big, "u1", big.cart_hash, 1) == "NEEDS_SECOND_CONFIRMATION"

def test_eta():
    assert eta_minutes(10, (13.0, 77.6), (13.0, 77.6)) == 10
    assert eta_minutes(10, (13.0, 77.6), (13.05, 77.6)) > 30

def test_schema_loads():
    sqlite3.connect(":memory:").executescript((ROOT / "backend/app/schema.sql").read_text())
