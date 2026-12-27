"""WebSocket-Befehle für die Dashboard-Karte."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import COUNTRY_NAMES, DOMAIN, TZ
from .hub import Hub

KINDS = vol.In(["day", "week", "month", "year"])


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as err:
        raise vol.Invalid("Datum im Format JJJJ-MM-TT erwartet") from err


def _today() -> date:
    return datetime.now(TZ).date()


COMMANDS: dict[str, tuple[dict, Callable[[Hub, dict[str, Any]], Any]]] = {
    "overview": ({}, lambda hub, m: hub.overview()),
    "period": (
        {vol.Required("kind"): KINDS, vol.Optional("date"): _date},
        lambda hub, m: hub.period(m["kind"], m.get("date") or _today()),
    ),
    "country": (
        {
            vol.Required("code"): vol.In(list(COUNTRY_NAMES)),
            vol.Required("kind"): KINDS,
            vol.Optional("date"): _date,
        },
        lambda hub, m: hub.country(m["code"], m["kind"], m.get("date") or _today()),
    ),
    "calendar": (
        {vol.Optional("year"): vol.All(int, vol.Range(2015, 2100))},
        lambda hub, m: hub.calendar(m.get("year") or _today().year),
    ),
    "day_cf": ({vol.Required("date"): _date}, lambda hub, m: hub.day_cf(m["date"])),
    "stats": ({}, lambda hub, m: hub.stats()),
    "check": ({}, lambda hub, m: hub.check()),
}


def _handler(name: str) -> Any:
    schema, func = COMMANDS[name]

    @websocket_api.websocket_command(
        {vol.Required("type"): f"{DOMAIN}/{name}", **schema}
    )
    @websocket_api.async_response
    async def handle(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            connection.send_error(msg["id"], "not_loaded", "Integration nicht geladen")
            return
        result = await hass.async_add_executor_job(func, entries[0].runtime_data, msg)
        connection.send_result(msg["id"], result)

    return handle


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Alle Befehle anmelden."""
    for name in COMMANDS:
        websocket_api.async_register_command(hass, _handler(name))
