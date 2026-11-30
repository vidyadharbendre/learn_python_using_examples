"""shopclient — the reference solution for capstone 02 (an async SDK for the Shop API).

The names below are the public API the capstone's tests use.
"""

from .client import AsyncShopClient, ClientConfig, ClientStats
from .errors import (
    CircuitOpen,
    InvalidRequest,
    InvalidResponse,
    NotFound,
    RateLimited,
    ServerError,
    ShopError,
    TransportError,
    Unauthorized,
)
from .models import Page, Product, ProductIn
from .resilience import BreakerState, CircuitBreaker, TokenBucket

__all__ = [
    "AsyncShopClient",
    "BreakerState",
    "CircuitBreaker",
    "CircuitOpen",
    "ClientConfig",
    "ClientStats",
    "InvalidRequest",
    "InvalidResponse",
    "NotFound",
    "Page",
    "Product",
    "ProductIn",
    "RateLimited",
    "ServerError",
    "ShopError",
    "TokenBucket",
    "TransportError",
    "Unauthorized",
]
