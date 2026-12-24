"""Talks to a real uvicorn server with the official MCP client."""
import asyncio, socket, threading, time
import httpx2, pytest, uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}

@pytest.fixture()
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "m.db"))
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("ENFORCE_HOURS", "false")
    from app.main import app
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    while not srv.started:
        assert thread.is_alive(), "server failed to start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join()

def token(url):
    return httpx2.post(f"{url}/api/eval/token", json=PROFILE).json()["token"]

def test_no_token_is_401(server):
    assert httpx2.post(f"{server}/mcp", json={}).status_code == 401

@pytest.mark.parametrize("mode", ["auto", "legacy"])  # new and older handshakes
def test_full_order_over_mcp(server, mode):
    async def run():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token(server)}"}) as http:
            async with Client(streamable_http_client(f"{server}/mcp", http_client=http), mode=mode) as mcp:
                tools = (await mcp.list_tools()).tools
                assert {t.name for t in tools} == {
                    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
                    "preview_order", "place_order", "track_order", "cancel_order"}
                assert all(t.input_schema and t.output_schema for t in tools)

                async def call(name, **args):
                    return await mcp.call_tool(name, args)

                found = (await call("search_restaurants", max_price=300)).structured_content
                dish = found["restaurants"][0]["dishes"][0]["dish_id"]
                await call("add_to_cart", dish_id=dish)
                assert (await call("place_order", confirmation_id="made-up")).is_error
                cid = (await call("preview_order")).structured_content["confirmation_id"]
                placed = (await call("place_order", confirmation_id=cid)).structured_content
                assert placed["status"] == "PLACED"
                done = await call("cancel_order", order_id=placed["order_id"])
                assert done.structured_content["status"] == "CANCELLED"
    asyncio.run(run())

def test_order_events_stream(server):
    h = {"Authorization": f"Bearer {token(server)}"}
    dish = httpx2.get(f"{server}/api/restaurants", headers=h).json()[0]["dishes"][0]["dish_id"]
    httpx2.post(f"{server}/api/cart/items", headers=h, json={"dish_id": dish})
    cid = httpx2.post(f"{server}/api/orders/preview", headers=h).json()["confirmation_id"]
    oid = httpx2.post(f"{server}/api/orders", headers=h, json={"confirmation_id": cid}).json()["order_id"]
    url = f"{server}/api/orders/{oid}/events"
    other = {"Authorization": f"Bearer {token(server)}"}
    assert httpx2.get(url, headers=other).status_code == 404
    with httpx2.stream("GET", url, headers=h, timeout=15) as r:
        lines = (line for line in r.iter_lines() if line.startswith("data: "))
        assert '"PLACED"' in next(lines)
        httpx2.post(f"{server}/api/orders/{oid}/cancel", headers=h)
        assert '"CANCELLED"' in next(lines)
