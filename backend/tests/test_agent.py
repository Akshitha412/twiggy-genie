import json
import httpx2
from app import agent
from test_mcp import server, token  # noqa: F401

def test_only_an_explicit_yes_places(server, monkeypatch):
    monkeypatch.setenv("PORT", server.rsplit(":", 1)[1])
    dish = None

    async def fake(messages, tools):
        assert "place_order" not in str(tools)
        if messages[-1]["role"] == "user" and "biryani" in messages[-1]["content"]:
            args = json.dumps({"dish_id": dish})
            return {"role": "assistant", "tool_calls": [{"id": "1", "type": "function",
                    "function": {"name": "add_to_cart", "arguments": args}}]}
        return {"role": "assistant", "content": "ok"}
    monkeypatch.setattr(agent, "llm", fake)
    h = {"Authorization": f"Bearer {token(server)}"}
    dish = httpx2.get(f"{server}/api/restaurants", headers=h).json()[0]["dishes"][0]["dish_id"]
    say = lambda m: httpx2.post(f"{server}/api/chat", headers=h, json={"message": m}, timeout=30).text
    assert "Reply yes" in say("biryani please")
    assert "Order placed" not in say("yes but wait")
    assert "Order placed" not in say("yes")  # the earlier preview was cancelled
    say("biryani please")
    assert "Order placed" in say("yes")

def test_restrictions_from_chat():
    s = {"avoid": set(), "diet": None, "cap": None}
    agent.restrictions("Jain food under ₹300, no peanuts, gluten-free", s)
    assert s == {"avoid": {"peanut", "gluten"}, "diet": "jain", "cap": 300}

def test_every_allergen_in_a_list_is_caught():
    for text, want in [("allergic to peanuts and dairy", {"peanut", "dairy"}),
                       ("no soy, gluten or eggs please", {"soy", "gluten", "egg"}),
                       ("I have peanut and soy allergies", {"peanut", "soy"}),
                       ("without nuts", {"peanut", "tree_nut"})]:
        s = {"avoid": set(), "diet": None, "cap": None}
        agent.restrictions(text, s)
        assert s["avoid"] == want, text

def test_search_ignores_diet_words_as_dish_names():
    assert agent.clean_search({"dish": "Jain gluten-free food", "cuisine": "Jain"}) == {}
    assert agent.clean_search({"dish": "paneer biryani", "cuisine": "Chinese"}) == {"dish": "paneer biryani", "cuisine": "Chinese"}

def test_usual_repeats_after_yes(server, monkeypatch):
    monkeypatch.setenv("PORT", server.rsplit(":", 1)[1])
    h = {"Authorization": f"Bearer {token(server)}"}
    say = lambda m: httpx2.post(f"{server}/api/chat", headers=h, json={"message": m}, timeout=30).text
    assert "no past orders" in say("my usual")
    dish = httpx2.get(f"{server}/api/restaurants", headers=h).json()[0]["dishes"][0]["dish_id"]
    httpx2.post(f"{server}/api/cart/items", headers=h, json={"dish_id": dish, "qty": 2})
    cid = httpx2.post(f"{server}/api/orders/preview", headers=h).json()["confirmation_id"]
    httpx2.post(f"{server}/api/orders", headers=h, json={"confirmation_id": cid})
    assert "Reply yes" in say("my usual")
    assert "Order placed" in say("yes")
