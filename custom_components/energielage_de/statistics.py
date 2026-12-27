"""Schreibt Stundenwerte in die Langzeitstatistik von Home Assistant."""

from __future__ import annotations

from datetime import UTC, datetime

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.util.unit_conversion import PowerConverter

from .const import DOMAIN, GROUPS

NAMES = GROUPS | {
    "load": "Last",
    "residual_load": "Residuallast",
    "import": "Import",
    "export": "Export",
}


@callback
def push_statistics(
    hass: HomeAssistant, rows: dict[str, list[tuple[int, float, float, float]]]
) -> None:
    """Übergibt die Werte an den Recorder, vorhandene Stunden werden ersetzt."""
    if "recorder" not in hass.config.components:
        return
    for key, values in rows.items():
        async_add_external_statistics(
            hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.ARITHMETIC,
                has_sum=False,
                name=f"Deutschland {NAMES[key]}",
                source=DOMAIN,
                statistic_id=f"{DOMAIN}:{key}",
                unit_class=PowerConverter.UNIT_CLASS,
                unit_of_measurement=UnitOfPower.MEGA_WATT,
            ),
            [
                StatisticData(
                    start=datetime.fromtimestamp(ts, UTC), mean=mean, min=low, max=high
                )
                for ts, mean, low, high in values
            ],
        )
