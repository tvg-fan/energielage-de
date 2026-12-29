"""Ersatzquelle SMARD."""

import asyncio
from datetime import date
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.energielage_de import calc, smard
from custom_components.energielage_de.api import NoData

DAY = date(2026, 12, 22)
T0 = calc.day_start(DAY) * 1000


def client(answer):
    """SMARD-Client, dessen Antworten `answer(ident, region, res, start)` liefert (None = 404)."""

    def get(url, timeout=None):
        name = url.rsplit("/", 1)[1].removesuffix(".json")
        ident, region, res, start = name.split("_")
        series = answer(int(ident), region, res, int(start))
        body = AsyncMock(return_value=json.dumps({"meta_data": {}, "series": series}).encode())
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=MagicMock(status=404 if series is None else 200, read=body))
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    return smard.SmardClient(MagicMock(get=get))


def week(value, n=672):
    return lambda start: [[start + i * 900_000, value] for i in range(n)]


def test_units_and_share():
    """MWh je Viertelstunde werden zu MW, der Anteil bezieht sich auf die Last."""
    c = client(lambda i, r, res, s: week(12_000 if i == 410 else 1_000)(s))
    raw = calc.parse_payload(asyncio.run(c.dataset("de", DAY, DAY)))[DAY]
    assert raw["k"]["wind_onshore"] == [4000.0] * 96
    assert raw["k"]["load"][0] == 48000
    assert raw["k"]["renewable_share_of_load"][0] == pytest.approx(50)
    row = calc.aggregate_day(DAY, raw, None, {}, None)
    assert row["gen"]["wind_onshore"] == 96_000  # 96 mal 1000 MWh


def test_gap_in_one_source_blanks_the_mix():
    """Fehlt ein Energieträger, ist der ganze Mix dieser Viertelstunde eine Lücke."""

    def answer(i, r, res, s):
        rows = week(1_000)(s)
        if i == 4071:
            rows = [[t, None if t == T0 else v] for t, v in rows]
        return rows

    raw = calc.parse_payload(asyncio.run(client(answer).dataset("de", DAY, DAY)))[DAY]
    assert calc.slot_mix(raw, 0) == {}
    assert calc.at(raw, "load", 0) == 4000
    assert calc.slot_mix(raw, 1)["gas"] == 4000


def test_missing_series():
    """Eine Reihe, die SMARD noch nicht hat, ist eine Lücke und hält den Rest nicht auf."""
    c = client(lambda i, r, res, s: None if i == 1225 else week(10)(s))
    raw = calc.parse_payload(asyncio.run(c.dataset("de", DAY, DAY)))[DAY]
    assert calc.slot_mix(raw, 0) == {}
    assert calc.at(raw, "load", 0) == 40
    with pytest.raises(NoData):
        asyncio.run(client(lambda *a: None).dataset("de", DAY, DAY))


def test_forecast_fills_wind_and_solar():
    """Prognose nur, wo die übrigen Träger gemessen sind, und als Schätzung vermerkt."""

    def answer(i, r, res, s):
        if i in (1225, 4067, 4068, 4359):
            return None
        if i in smard.FORECAST.values():
            return week(100)(s)
        rows = week(1_000)(s)
        return [[t, v if t < T0 + 10 * 900_000 else None] for t, v in rows]

    payload = asyncio.run(client(answer).dataset("de", DAY, DAY, fill=True))
    days = calc.parse_payload(payload)
    calc.mark_estimated(days, payload["estimated"])
    raw = days[DAY]
    assert raw["est"] == list(range(10))
    assert calc.at(raw, "wind_onshore", 9) == 400
    assert calc.at(raw, "wind_onshore", 10) is None
    assert calc.at(raw, "residual_load", 0) == 4000 - 1200
    raw["src"] = "smard"
    measured = {"iv": 15, "src": "smard", "k": {"wind_onshore": [500.0] * 5 + [None] * 91}}
    assert calc.merge_raw(raw, measured)["est"] == [5, 6, 7, 8, 9]


def test_flow_sign():
    """SMARD zählt Export positiv, das Dashboard Import."""
    c = client(lambda i, r, res, s: week({4737: 100, 4881: -600, 4740: 50}.get(i, 0))(s))
    raw = calc.parse_payload(asyncio.run(c.dataset("flow", DAY, DAY)))[DAY]
    row = calc.aggregate_day(DAY, None, raw, {}, None)
    assert row["imp"] == {"fr": 48_000}
    assert row["exp"] == {"at": 4_800}


def test_dst_week():
    """Der Block der Umstellungswoche wird über die Ortszeit gefunden."""
    starts = set()

    def answer(i, r, res, s):
        starts.add(s)
        return week(1, 676)(s)

    raw = calc.parse_payload(
        asyncio.run(client(answer).dataset("de", date(2026, 10, 25), date(2026, 10, 26)))
    )
    assert [len(r["k"]["solar"]) for r in raw.values()] == [100, 96]
    assert starts == {calc.day_start(date(2026, 10, 19)) * 1000, calc.day_start(date(2026, 10, 26)) * 1000}


def test_published_block_starts():
    """Von SMARD veröffentlichte Blockanfänge (Woche und Jahr)."""
    assert smard._ms(smard.week_start(date(2026, 12, 29))) == 1798412400000
    assert smard._ms(date(2026, 1, 1)) == 1767222000000


def test_caps():
    years = [{2024: 60_000, 2025: 72_000}, {2024: 9_000, 2025: 9_000}, {2024: 80_000, 2025: 92_000}]
    caps = smard.monthly_caps(years, date(2025, 6, 1))
    assert caps["2024-07"] == [66_000, 9_000, 86_000]
    assert caps["2025-06"] == [72_000, 9_000, 92_000]
    assert "2025-07" not in caps


def test_sources_never_mix():
    """Je Tag eine Quelle, und die Hauptquelle hat Vorrang."""
    ec = {"iv": 15, "k": {"others": [1.0, None], "load": [5.0, None]}}
    sm = {"iv": 15, "src": "smard", "k": {"load": [6.0, 7.0]}}
    short = {"iv": 15, "src": "smard", "k": {"load": [6.0, None]}}
    assert calc.merge_raw(ec, sm) is sm
    assert calc.merge_raw(ec, short) is ec
    assert calc.merge_raw(sm, ec) is ec
    assert calc.merge_raw(short, sm) == sm
