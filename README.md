# Twiggy Genie

## Run
1. Copy `.env.example` to `.env` and set `JWT_SECRET`.
2. `docker compose up -d --build`
3. Open http://localhost:8000/docs

## Test token
    POST /api/eval/token
    {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}

Send the returned token as `Authorization: Bearer <token>`. It lasts 24 hours.
