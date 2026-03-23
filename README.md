# FastAPI + Redis Sliding-Window Rate Limiter

Custom, per-route rate limiting implemented with Redis sorted sets (sliding window log) and a Lua script for atomicity.

## Quickstart (local)

1) Start Redis:

```bash
docker compose up -d redis
```

2) Install dependencies:

```bash
python -m pip install -e ".[dev]"
```

3) Run the API:

```bash
uvicorn app.main:app --reload
```

4) Try it:

```bash
curl -i http://127.0.0.1:8000/limited
```

The example endpoint `GET /limited` is set to `10 requests / 60 seconds` (see `app/main.py`).

## Configuration

Copy `.env.example` to `.env` and adjust as needed.

- `REDIS_URL` (default `redis://localhost:6379/0`)
- `RATE_LIMIT_PREFIX` (default `rate`)

## How it works

For each `(identifier, route, method)` we keep a Redis sorted set:

- score: request timestamp (ms)
- member: unique value (timestamp + random suffix)

On each request (Lua script):

1) remove entries older than `window_ms`
2) check `ZCARD` against `limit`
3) if allowed, add the new timestamp entry
4) compute reset time from the oldest entry in the set

## Running with Docker

```bash
docker compose up --build
```

## Tests

Integration tests require Redis:

```bash
pytest -m integration
```
