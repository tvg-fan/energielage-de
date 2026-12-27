"""Einstellbare Schwellen der Dunkelflaute."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import EnergielageEntity
from .hub import EnergielageConfigEntry, Hub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnergielageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Zwei Schwellen anlegen."""
    hub = entry.runtime_data
    async_add_entities(
        [
            Threshold(hub, "schwelle_dunkelflaute", "low"),
            Threshold(hub, "schwelle_angespannt", "tense"),
        ]
    )


class Threshold(EnergielageEntity, NumberEntity):
    """Schwelle in Prozent der installierten Leistung."""

    _attr_native_min_value = 1
    _attr_native_max_value = 30
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub: Hub, key: str, name: str) -> None:
        super().__init__(hub, key)
        self._name = name

    @property
    def native_value(self) -> float:
        """Eingestellte Schwelle."""
        return getattr(self.hub, self._name)

    async def async_set_native_value(self, value: float) -> None:
        """Schwelle ändern."""
        await self.hub.async_set_threshold(self._name, value)
