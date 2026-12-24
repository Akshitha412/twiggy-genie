# Twiggy Genie

## Run
1. Copy `.env.example` to `.env` and set `JWT_SECRET`.
2. `docker compose up -d --build`
3. Open http://localhost:8000/docs

## Test token
    POST /api/eval/token
    {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}

Send the returned token as `Authorization: Bearer <token>`. It lasts 24 hours.

## Cart and orders
- `POST /api/cart/items` sets a dish's quantity (0 removes it). `diet` and `avoid_allergens` can only tighten the profile.
- `POST /api/orders/preview` returns a single-use `confirmation_id`, valid for 5 minutes.
- `POST /api/orders` needs that id. Above Rs 2,000 it returns a second id and orders nothing yet.
- Orders advance one stage every `SIM_STEP_SECONDS` (default 30).

## MCP
Endpoint: `http://localhost:8000/mcp` (Streamable HTTP). Send `Authorization: Bearer <token>`,
using a token from `/api/eval/token`. To try it: `npx @modelcontextprotocol/inspector`.

## Genie
Set `GROQ_API_KEY` (and optionally `GROQ_MODEL`), then open `/`. The model has no `place_order` tool; code places the order after you reply yes.
