"""Künstliche API-Antworten für Tests ohne Netz."""

from datetime import date, datetime, timedelta
import math

from custom_components.energielage_de import calc
from custom_components.energielage_de.const import COUNTRIES, TZ


def _wind(ts):
    """Wind mit einer Flaute vom 4. bis 8. November 2024 und einer alle 97 Tage."""
    d = (ts - calc.day_start(date(2024, 11, 4))) / 86400
    calm = 0 <= d < 4 or 0 <= (d % 97) < 2.6
    return 2500 if calm else 22000 + 14000 * math.sin(ts / 200000)


def fake_payload(endpoint, params):
    now = datetime.now(TZ).timestamp()
    if endpoint == "installed_power":
        return {
            "unit": "GW",
            "data": [
                {
                    "timestamp": f"{y}-{m:02d}-01T00:00:00+01:00",
                    "values": {"wind_onshore": 62 + (y - 2024) * 4, "wind_offshore": 9.2, "solar_ac": 85 + (y - 2024) * 15, "solar_dc": 99},
                }
                for y in (2023, 2024, 2025, 2026)
                for m in range(1, 13)
            ],
        }
    today = datetime.now(TZ).date()
    first = date.fromisoformat(params.get("start", today.isoformat()))
    last = date.fromisoformat(params.get("end", (today + timedelta(days=1)).isoformat()))
    a, b = calc.day_start(first), calc.day_start(last + timedelta(days=1))
    step = 3600 if params["country"] == "ch" else 900
    rows = []
    for ts in range(a, b, step):
        local = datetime.fromtimestamp(ts, TZ)
        h = local.hour + local.minute / 60
        season = 0.55 - 0.45 * math.cos(2 * math.pi * (local.timetuple().tm_yday - 10) / 365)
        sun = max(0, math.sin(math.pi * (h - 6) / 12)) * 48000 * season
        wind = _wind(ts)
        load = 48000 + 12000 * math.sin(math.pi * (h - 4) / 18) - (7000 if local.weekday() > 4 else 0)
        future = ts > now - 2700
        if endpoint == "cbpf":
            values = {s: round(1.6 * math.sin(ts / 30000 + i), 3) for i, s in enumerate(COUNTRIES)}
            values["sum"] = sum(values.values())
        elif endpoint == "public_power_forecast":
            values = {"x": {"solar": sun, "wind_onshore": wind * 0.85, "wind_offshore": wind * 0.15}[params["production_type"]]}
            future = False
        else:
            res = max(9000, load - wind - sun - 6500)
            scale = 1 if params["country"] == "de" else 0.3
            values = {
                "solar": sun, "wind_onshore": wind * 0.85, "wind_offshore": wind * 0.15,
                "biomass": 4300, "hydro_run_of_river": 1500, "fossil_gas": res * 0.35,
                "fossil_brown_coal_lignite": res * 0.4, "fossil_hard_coal": res * 0.2, "others": res * 0.05,
                "hydro_pumped_storage": 600, "hydro_pumped_storage_consumption": -700,
            }
            if params["country"] == "fr":
                values["nuclear"] = 150000
            values = {k: v * scale for k, v in values.items()}
            values |= {
                "cross_border_electricity_trading": -500, "load": load * scale,
                "residual_load": (load - wind - sun) * scale,
                "renewable_share_of_load": 100 * (wind + sun + 5800) / load,
                "renewable_share_of_generation": 60,
            }
        rows.append({
            "timestamp": local.isoformat(),
            "values": {k: None if future else round(v, 3) for k, v in values.items()},
        })
    return {
        "unit": "GW" if endpoint == "cbpf" else "MW",
        "interval_minutes": step // 60,
        "series": [{"id": k} for k in rows[0]["values"]],
        "data": rows,
    }
