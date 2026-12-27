"""Rechenlogik."""

from datetime import date, datetime, timedelta

import pytest

from custom_components.energielage_de import calc
from custom_components.energielage_de.const import TZ


def raw(day, iv=15, **series):
    n = calc.day_slots(day) * 15 // iv
    return {"iv": iv, "k": {k: v if isinstance(v, list) else [v] * n for k, v in series.items()}}


def test_dst_days():
    assert calc.day_slots(date(2026, 3, 29)) == 92
    assert calc.day_slots(date(2026, 10, 25)) == 100
    assert calc.day_slots(date(2026, 7, 1)) == 96


@pytest.mark.parametrize("day,n", [(date(2026, 3, 29), 92), (date(2026, 10, 25), 100)])
def test_parse_dst(day, n):
    start = calc.day_start(day)
    data = [
        {"timestamp": datetime.fromtimestamp(start + i * 900, TZ).isoformat(), "values": {"load": i}}
        for i in range(n)
    ]
    out = calc.parse_payload({"interval_minutes": 15, "series": [{"id": "load"}], "data": data})
    assert list(out) == [day]
    assert out[day]["k"]["load"] == [float(i) for i in range(n)]


def test_energy_and_not_generation():
    day = date(2026, 7, 1)
    de = raw(day, solar=1000, load=2000, residual_load=1000, hydro_pumped_storage_consumption=-500,
             cross_border_electricity_trading=300, renewable_share_of_load=50)
    row = calc.aggregate_day(day, de, None, {}, (1000, 0, 1000))
    assert row["gen"] == {"solar": 24000.0}
    assert row["load"] == 48000.0
    assert row["re_load"] == 24000.0
    assert row["cf"] is None  # Wind fehlt, also keine Aussage


def test_import_export_separate_and_mix():
    day = date(2026, 7, 1)
    de = raw(day, wind_onshore=3000, fossil_gas=1000)
    flow = raw(day, france=2000, austria=-1500, poland=500)
    fr = raw(day, 60, nuclear=900, solar=100)
    row = calc.aggregate_day(day, de, flow, {"fr": fr}, None)
    assert row["imp"] == {"fr": 48000.0, "pl": 12000.0}
    assert row["exp"] == {"at": 36000.0}
    assert row["imix"] == {"nuclear": 43200.0, "solar": 4800.0, "unknown": 12000.0}
    assert row["xmix"] == {"wind_onshore": 27000.0, "gas": 9000.0}


def test_gap_is_not_zero():
    day = date(2026, 7, 1)
    vals = [None] * 48 + [100.0] * 48
    row = calc.aggregate_day(day, raw(day, solar=vals, load=vals), None, {}, None)
    assert row["n_load"] == 48 and row["load"] == 1200.0


def test_window_marks_every_contributing_slot():
    cf = [0.3] * 400 + [0.02] * 200 + [0.3] * 400
    means = calc.rolling_mean(cf)
    marks = calc.mark_windows(means, 0.06)
    # naive Gegenprobe
    want = [False] * len(cf)
    for i in range(191, len(cf)):
        if sum(cf[i - 191 : i + 1]) / 192 < 0.06:
            for j in range(i - 191, i + 1):
                want[j] = True
    assert marks == want and any(marks)
    ev = calc.find_events(0, cf, means, marks, 0.06)
    assert len(ev) == 1 and ev[0]["hours"] >= 48


def test_short_lull_is_no_event():
    cf = [0.3] * 400 + [0.01] * 96 + [0.3] * 400
    assert not any(calc.mark_windows(calc.rolling_mean(cf), 0.06))


def test_merge_keeps_known_values():
    day = date(2026, 7, 1)
    old, new = raw(day, load=5.0), raw(day, load=[None] * 95 + [7.0])
    assert calc.merge_raw(old, new)["k"]["load"] == [5.0] * 95 + [7.0]


def test_periods():
    assert calc.period_bounds("week", date(2026, 12, 27)) == (date(2026, 12, 21), date(2026, 12, 27))
    assert calc.period_bounds("month", date(2026, 12, 5)) == (date(2026, 12, 1), date(2026, 12, 31))
    assert calc.previous_period("month", date(2026, 1, 1)) == (date(2025, 12, 1), date(2025, 12, 31))
    assert calc.year_ago("week", date(2026, 12, 21))[0].weekday() == 0
    assert calc.year_ago("day", date(2024, 2, 29)) == (date(2023, 2, 28), date(2023, 2, 28))
    assert calc.month_after(date(2026, 12, 1)) == date(2027, 1, 1)
