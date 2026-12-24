# Architecture

    Browser (Genie page) -> /api/chat -> agent -> Groq
                                           |
    MCP clients ------------------------> /mcp (8 tools)
                                           |
    REST /api/* ----------------> commerce.py, orders.py -> domain/ rules -> SQLite

One FastAPI service. Genie calls the same MCP tools as outside clients, over HTTP with the user's token.

## Safety is in code
- Diet and allergen checks run at add, preview and place. Unknown values are refused.
- Diet or allergy statements in chat can only tighten the profile.
- Restaurant descriptions are never returned by any tool, so instructions hidden there do not reach the model.

## Why the confirmation id lives in code
`preview_order` stores an id bound to the user, cart, prices and address. It lasts 5 minutes and works
once; consuming it and creating the order share one transaction. Above ₹2,000 the first attempt returns
a second id and orders nothing.

An id cannot prove a person agreed. In Genie the model has no `place_order` tool: the server places the
order only when the next user message is an explicit yes. External MCP clients must get consent themselves.

## Ask or act
Genie acts when the request names a food, meal, diet or price, because the preview lets the user correct
it. It asks one question when there is nothing to act on. This is a model instruction, not a code guarantee.

## Data and lifecycle
SQLite, seeded at start-up. ETA is preparation time plus road distance (straight line x 1.3) at 20 km/h.
A background task moves orders PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED.
Cancelling is allowed while PLACED or ACCEPTED.
