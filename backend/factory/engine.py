"""Agent engine boundary.

Ticket 02 replaces this with the full adapter. For now the boundary has one method so the
application and its tests are already wired through it.
"""
from typing import Protocol

import httpx


class Engine(Protocol):
    async def ping(self) -> bool:
        """True when the agent engine is reachable."""


class OpenHandsEngine:
    def __init__(self, base_url: str):
        self._base_url = base_url.rstrip("/")

    async def ping(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                r = await client.get(f"{self._base_url}/alive")
            return r.status_code == 200
        except httpx.HTTPError:
            return False
