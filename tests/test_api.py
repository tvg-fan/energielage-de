"""Anfragelimit."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.energielage_de.api import EnergyChartsClient, RateLimited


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
