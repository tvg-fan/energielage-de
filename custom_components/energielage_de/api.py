"""Abruf der Energy-Charts-API mit Rücksicht auf das Anfragelimit."""

from __future__ import annotations

import asyncio
import json
from time import monotonic
from typing import Any

import aiohttp

from .const import API_BASE, MIN_INTERVAL_S


class ApiError(Exception):
    """Abruf fehlgeschlagen."""


class NoData(ApiError):
    """Die API kennt für diese Anfrage keine Daten."""


class Unreachable(ApiError):
    """Die API antwortet nicht oder meldet einen Serverfehler."""


class RateLimited(ApiError):
    """HTTP 429, mit der verlangten Wartezeit."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"Limit erreicht, neuer Versuch in {retry_after:.0f} s")
        self.retry_after = retry_after


class EnergyChartsClient:
    """Lässt höchstens alle 31 Sekunden eine Anfrage zu."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._next = 0.0

    def wait_time(self) -> float:
        """Sekunden bis zur nächsten erlaubten Anfrage."""
        return max(0.0, self._next - monotonic())

    async def get(self, endpoint: str, params: dict[str, str]) -> dict[str, Any]:
        """Eine Anfrage, wartet vorher das Limit ab."""
        await asyncio.sleep(self.wait_time())
        self._next = monotonic() + MIN_INTERVAL_S
        try:
            async with self._session.get(
                f"{API_BASE}/{endpoint}",
                params=params,
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                if resp.status == 429:
                    try:
                        wait = float(resp.headers.get("Retry-After", 60))
                    except ValueError:
                        wait = 60.0
                    wait = min(max(wait, 5.0), 3600.0)
                    self._next = monotonic() + max(wait, MIN_INTERVAL_S)
                    raise RateLimited(wait)
                if resp.status == 404:
                    raise NoData(f"{endpoint} {params}: keine Daten")
                if resp.status >= 500:
                    raise Unreachable(f"HTTP {resp.status}")
                if resp.status != 200:
                    raise ApiError(f"{endpoint} {params}: HTTP {resp.status}")
                return json.loads(await resp.read())
        except TimeoutError as err:
            raise Unreachable("keine Antwort innerhalb von 60 Sekunden") from err
        except aiohttp.ClientError as err:
            raise Unreachable(repr(err)) from err
        except ValueError as err:
            raise ApiError(f"{endpoint} {params}: {err!r}") from err
