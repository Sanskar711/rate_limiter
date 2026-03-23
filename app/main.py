from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from redis.asyncio import Redis

from app.config import settings
from app.rate_limiter import SlidingWindowRateLimiter, rate_limit


@asynccontextmanager
async def lifespan(app: FastAPI):
    redis = Redis.from_url(settings.redis_url, encoding="utf-8", decode_responses=True)
    app.state.redis = redis
    app.state.rate_limiter = SlidingWindowRateLimiter(redis, prefix=settings.rate_limit_prefix)
    try:
        yield
    finally:
        await redis.aclose()


app = FastAPI(title="Rate Limiter", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/limited", dependencies=[Depends(rate_limit(limit=10, window_seconds=60))])
async def limited():
    return {"message": "ok"}


@app.get("/very-limited", dependencies=[Depends(rate_limit(limit=3, window_seconds=10))])
async def very_limited():
    return {"message": "ok"}

