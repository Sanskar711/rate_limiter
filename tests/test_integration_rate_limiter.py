import asyncio

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rate_limit_blocks_after_limit():
    transport = ASGITransport(app=app, lifespan="on")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(10):
            resp = await client.get("/limited", headers={"x-api-key": "abc"})
            assert resp.status_code == 200
        blocked = await client.get("/limited", headers={"x-api-key": "abc"})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rate_limit_resets_after_window():
    transport = ASGITransport(app=app, lifespan="on")
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for _ in range(3):
            resp = await client.get("/very-limited", headers={"x-api-key": "reset"})
            assert resp.status_code == 200
        blocked = await client.get("/very-limited", headers={"x-api-key": "reset"})
        assert blocked.status_code == 429
        await asyncio.sleep(11)
        ok = await client.get("/very-limited", headers={"x-api-key": "reset"})
        assert ok.status_code == 200
