"""Kalender mit den erkannten Dunkelflauten."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import TZ
from .entity import EnergielageEntity
from .hub import EnergielageConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnergielageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Kalender anlegen."""
    async_add_entities([DunkelflautenKalender(entry.runtime_data, "dunkelflauten")])


def _event(item: dict[str, Any]) -> CalendarEvent:
    low = f"{item['min48']:.1f}".replace(".", ",")
    return CalendarEvent(
        start=datetime.fromtimestamp(item["start"], TZ),
        end=datetime.fromtimestamp(item["end"], TZ),
        summary="Dunkelflaute",
        description=(
            f"Dauer {item['hours']:.0f} Stunden, tiefstes 48-Stunden-Mittel {low} %"
            " der installierten Wind- und Solarleistung"
        ),
    )


class DunkelflautenKalender(EnergielageEntity, CalendarEntity):
    """Ein Termin je Ereignis."""

    @property
    def event(self) -> CalendarEvent | None:
        """Laufendes Ereignis."""
        events = self.hub.events
        return _event(events[-1]) if events and events[-1]["open"] else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Ereignisse im angefragten Zeitraum."""
        a, b = start_date.timestamp(), end_date.timestamp()
        return [_event(e) for e in self.hub.events if e["start"] < b and e["end"] > a]
