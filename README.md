# Twiggy Genie
Food ordering from any MCP client or from Genie, Twiggy's web chat.

- Live app: https://twiggy-genie-wtvn.onrender.com
- MCP endpoint: https://twiggy-genie-wtvn.onrender.com/mcp (Streamable HTTP, bearer token)

## Run locally
1. Copy `.env.example` to `.env`; set `JWT_SECRET` (32+ characters) and `GROQ_API_KEY`.
2. `docker compose up -d --build`, then open http://localhost:8000 (API docs at `/docs`).

Settings: `GROQ_MODEL` (default `openai/gpt-oss-120b`), `ENFORCE_HOURS`, `SIM_STEP_SECONDS` (30).

## Test token
    POST /api/eval/token
    {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
Each call creates a new user. Send `Authorization: Bearer <token>`; it lasts 24 hours.

## MCP client
Run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the `/mcp` URL and add the
`Authorization` header. Tools: search_restaurants, get_menu, add_to_cart, view_cart, preview_order,
place_order, track_order, cancel_order.

## Tests and evals
    cd backend && pip install -r requirements.txt && python -m pytest -q
    python evals/run.py --url http://localhost:8000 --fresh

## Eval results
| Run | Model | Passed | Constraint violations |
|---|---|---|---|
| 1 | gpt-oss-120b | 14/27 (one request errored) | 0 |
| 2 | gpt-oss-20b, revised instructions | 23/28 | 0 |

Run 2 averaged 2.9 tool calls, 2.4 s median first reply and $0.00049 per intent (estimate at
$0.075 / $0.30 per million tokens). Both the model and the instructions changed between runs, so the
gain cannot be credited to either one alone. Runs used `ENFORCE_HOURS=false`.

**One failure and the change.** In run 1 Genie often asked for the city, which was already in the
profile. The model had never been given the profile. We added it and limited when Genie may ask.

**Remaining failures.** Intent 5: no open Pune restaurant has a suitable paneer biryani, so the
above-₹2,000 step was never reached (it is covered by a unit test). Intents 9, 16, 23 (Jain,
gluten free): Genie asked another question or gave no final answer. Intent 20: no open Mumbai restaurant is listed under Desserts, yet Genie suggested raising the price.

The "refuse or alternative" check matches words in the reply, so it is lenient.

## Limitations
- The free host sleeps when idle and loses its SQLite data on restart or redeploy.
- `ENFORCE_HOURS=false` on the live server; restaurants with `is_open=false` are still refused.
- Chat history is in memory. Replies arrive whole; tool calls stream as they happen.
- The eval token endpoint is public, as the test contract requires.

Preference memory: say "my usual" to repeat your most frequent order; safety checks and "yes" still apply.

Live order tracking: status changes are pushed over Server-Sent Events (GET /api/orders/{id}/events).

## Test login
`demo@twiggygenie.app` / `demo-password-123` (vegetarian, peanut allergy, Bengaluru). Shared by all visitors.

## Feature status
| Feature | Status |
|---|---|
| M1 sign-up, log-in, profile | Done |
| M2 search, carts, order lifecycle | Done |
| M3 MCP server, 8 tools | Done, checked with MCP Inspector |
| M4 Genie agent | Done; see eval failures |
| M5 guardrails in code | Done, with tests |
| M6 evals | Done; numbers predate the later allergy, search and "usual" changes |
| G1 streaming | Partial: tool calls stream, reply text arrives whole |
| G2 usual order, G3 SSE tracking | Done |
| Bonus: voice (Chrome), Hinglish | Built |
| Group orders, weather or time suggestions | Not built |

## AI usage log
- Claude (Anthropic): generated most of the code, tests and documents, and helped debug from my logs and screenshots.
- My work: local setup, running tests and evals, deployment on Render, manual testing.
- The app itself uses a Groq-hosted model for the Genie chat.
