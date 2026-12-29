"""Anfragelimit."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.energielage_de.api import ApiError, EnergyChartsClient, RateLimited, Unreachable


def test_rate_limit():
    """429 verlängert die Wartezeit auf den verlangten Wert."""
    resp = MagicMock(status=429, headers={"Retry-After": "90"})
    session = MagicMock()
    session.get.return_value.__aenter__ = AsyncMock(return_value=resp)
    session.get.return_value.__aexit__ = AsyncMock(return_value=False)
    client = EnergyChartsClient(session)
    with pytest.raises(RateLimited):
        asyncio.run(client.get("cbpf", {}))
    assert 85 < client.wait_time() <= 90


def _client(status=None, error=None):
    session = MagicMock()
    enter = AsyncMock(side_effect=error) if error else AsyncMock(return_value=MagicMock(status=status, headers={}))
    session.get.return_value.__aenter__ = enter
    session.get.return_value.__aexit__ = AsyncMock(return_value=False)
    return EnergyChartsClient(session)


@pytest.mark.parametrize("kw", [{"status": 503}, {"error": TimeoutError()}, {"error": aiohttp.ClientConnectionError()}])
def test_outage(kw):
    """Serverfehler, Zeitlimit und Verbindungsfehler gelten als Ausfall der Quelle."""
    with pytest.raises(Unreachable):
        asyncio.run(_client(**kw).get("cbpf", {}))


def test_bad_request_is_no_outage():
    """Eine falsche Anfrage hält die übrigen Abrufe nicht auf."""
    with pytest.raises(ApiError) as err:
        asyncio.run(_client(status=400).get("cbpf", {}))
    assert not isinstance(err.value, Unreachable)
