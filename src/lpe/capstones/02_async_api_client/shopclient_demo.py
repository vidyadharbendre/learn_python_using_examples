"""A guided run of the reference SDK against the fake Shop API (no network needed).

python src/lpe/capstones/02_async_api_client/shopclient_demo.py
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

import httpx
import structlog
from fake_shop_server import API_KEY, FakeShopServer
from shopclient import AsyncShopClient, ClientConfig, NotFound, ProductIn, ShopError

from lpe.common.logging import configure_logging


async def main() -> None:
    configure_logging("ERROR")  # keep the demo output to our prints
    server = FakeShopServer(latency=0.002)
    ids = server.seed(12)
    config = ClientConfig(
        "https://shop.example.test",
        API_KEY,
        base_delay=0.01,
        max_concurrency=4,
        rate_limit=200,
        burst=5,
    )
    async with AsyncShopClient(config, transport=httpx.MockTransport(server)) as client:
        print("one product:     ", await client.get_product(ids[0]))
        names = [p.name async for p in client.iter_products(limit=5)]
        print(
            f"all products:     {len(names)} (pages of 5: {server.count('GET', '/v1/products')} list requests)"
        )

        server.fail_next("GET /v1/products/p_2", [503, 503])
        server.fail_next("GET /v1/products/p_3", [429], retry_after=0.01)
        results = await client.get_many([*ids[:4], "p_999"])
        print(
            "get_many:        ",
            [r.id if not isinstance(r, ShopError) else type(r).__name__ for r in results],
        )
        print(f"peak in flight:   {server.peak_in_flight} (max_concurrency=4)")

        server.fail_next("POST /v1/products", ["timeout"])
        created = await client.create_product(
            ProductIn(name="Mug", price=Decimal("8.50"), currency="EUR")
        )
        print(
            f"created after a timeout: {created.id}, products named Mug on the server: {sum(p['name'] == 'Mug' for p in server.products.values())}"
        )

        try:
            await client.get_product("p_999")
        except NotFound as err:
            print("not found:       ", err.to_dict())
        print("stats:           ", client.stats)
    structlog.reset_defaults()


if __name__ == "__main__":
    asyncio.run(main())
