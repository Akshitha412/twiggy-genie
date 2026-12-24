import pytest
from fastapi.testclient import TestClient

PROFILE = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}

@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("ENFORCE_HOURS", "false")
    from app.main import app
    with TestClient(app) as c:
        yield c

def auth(client, **changes):
    token = client.post("/api/eval/token", json={**PROFILE, **changes}).json()["token"]
    return {"Authorization": f"Bearer {token}"}

def test_import_and_restart(client):
    from app import db
    db.init()
    assert client.get("/health").json() == {"status": "ok", "dishes": 3000}

def test_eval_token_creates_fresh_users(client):
    a, b = auth(client), auth(client, diet="jain")
    assert a != b
    assert client.get("/api/me", headers=a).json()["allergens"] == ["peanut"]
    assert client.get("/api/me", headers=b).json()["diet"] == "jain"

@pytest.mark.parametrize("change", [{"diet": "vegan"}, {"allergens": ["sesame"]}, {"city": "Goa"},
                                    {"budget": -1}, {"extra": 1}])
def test_eval_token_rejects_bad_input(client, change):
    assert client.post("/api/eval/token", json={**PROFILE, **change}).status_code == 422

def test_protected_routes_need_a_valid_token(client):
    assert client.get("/api/restaurants").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer nope"}).status_code == 401

def test_search_and_menu_are_safe(client):
    h = auth(client)
    found = client.get("/api/restaurants?max_price=300&max_eta=45&min_spice=3", headers=h).json()
    dishes = [d for r in found for d in r["dishes"]]
    assert dishes and all(d["veg_type"] == "veg" and "peanut" not in d["allergens"]
                          and d["price"] <= 300 and d["eta_minutes"] <= 45 for d in dishes)
    menu = client.get("/api/restaurants/R001/menu", headers=h).json()
    assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in menu["dishes"])
    assert "description" not in menu

def test_signup_and_login(client):
    body = {**PROFILE, "email": "a@b.com", "password": "longpassword", "address": "12 MG Road"}
    assert client.post("/api/signup", json=body).status_code == 201
    assert client.post("/api/signup", json=body).status_code == 409
    assert client.post("/api/login", json={"email": "a@b.com", "password": "longpassword"}).status_code == 200
    assert client.post("/api/login", json={"email": "a@b.com", "password": "wrongpassword"}).status_code == 401

def test_demo_login(client):
    body = {"email": "demo@twiggygenie.app", "password": "demo-password-123"}
    assert client.post("/api/login", json=body).status_code == 200
