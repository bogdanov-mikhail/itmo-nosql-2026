"""Тесты модели сессий: детерминизм, схема строк, воронка, суточная волна, конверсии."""
import datetime as dt
from collections import defaultdict

import pytest

from spa_events.catalog import SERVICES
from spa_events.simulator import EVENT_COLUMNS, Simulator, day_factor

T0 = dt.datetime(2026, 11, 16, tzinfo=dt.timezone.utc).timestamp()
DAY = 86400
FUNNEL = ["page_view", "service_view", "add_to_cart", "checkout_start", "purchase"]
PRICES = {s.slug: s.price for s in SERVICES}

# индексы колонок EVENT_COLUMNS
TIME, TYPE, SID, _, PAGE, SERVICE, UTM, DEVICE, _, _, REVENUE = range(11)


def group_sessions(rows):
    sessions = defaultdict(list)
    for row in rows:
        sessions[row[SID]].append(row)
    return sessions


@pytest.fixture(scope="module")
def week_rows():
    return Simulator(seed=42).events_for_window(T0, T0 + 7 * DAY)


def test_catalog_prices():
    assert PRICES == {
        "classic-massage": 3500,
        "oil-massage": 4200,
        "spa-day": 9900,
        "facial-care": 5600,
        "hammam": 3800,
        "couples-program": 12900,
    }


def test_columns_spec():
    assert EVENT_COLUMNS == (
        "event_time", "event_type", "session_id", "user_id", "page", "service",
        "utm_source", "device", "browser", "is_new_user", "revenue",
    )


def test_deterministic():
    a = Simulator(seed=42).events_for_window(T0, T0 + 3600)
    b = Simulator(seed=42).events_for_window(T0, T0 + 3600)
    assert a == b
    assert len(a) > 0


def test_columns():
    rows = Simulator(seed=42).events_for_window(T0, T0 + 3600)
    for row in rows:
        assert len(row) == 11
        assert isinstance(row[TIME], dt.datetime)
        assert row[TIME].tzinfo is not None
        assert isinstance(row[SID], int)
        assert isinstance(row[REVENUE], int) and row[REVENUE] >= 0
        assert row[TYPE] in FUNNEL


def test_session_ids_monotonic():
    sim = Simulator(seed=42, first_session_id=1000)
    rows1 = sim.events_for_window(T0, T0 + 3600)
    rows2 = sim.events_for_window(T0 + 3600, T0 + 7200)
    ids1 = [r[SID] for r in rows1]
    ids2 = [r[SID] for r in rows2]
    # строки сессии идут подряд; сессии — в строго возрастающем порядке id
    assert ids1 == sorted(ids1)
    assert ids2 == sorted(ids2)
    assert list(dict.fromkeys(ids1)) == sorted(set(ids1))
    assert list(dict.fromkeys(ids2)) == sorted(set(ids2))
    assert min(ids1) >= 1000
    assert min(ids2) > max(ids1)
    assert sim.next_session_id == max(ids2) + 1


def test_funnel_order(week_rows):
    for sid, rows in group_sessions(week_rows).items():
        types = [r[TYPE] for r in rows]
        # сессия начинается с 1–3 просмотров страниц, дальше — воронка без пропусков
        head = 0
        while head < len(types) and types[head] == "page_view":
            head += 1
        assert 1 <= head <= 3, f"сессия {sid}: {types}"
        assert types[head:] == FUNNEL[1 : 1 + len(types) - head], f"сессия {sid}: {types}"
        if types[-1] == "purchase":
            last = rows[-1]
            assert last[SERVICE] in PRICES
            assert last[REVENUE] == PRICES[last[SERVICE]]


def test_daily_wave(week_rows):
    day = sum(1 for r in week_rows if r[TYPE] == "page_view" and r[TIME].hour == 12)
    night = sum(1 for r in week_rows if r[TYPE] == "page_view" and r[TIME].hour == 3)
    assert night > 0
    assert day >= 2 * night


def test_conversion_range(week_rows):
    sessions = group_sessions(week_rows)
    total = len(sessions)
    purchases = sum(1 for rows in sessions.values() if rows[-1][TYPE] == "purchase")
    bounces = sum(1 for rows in sessions.values() if len(rows) == 1)
    assert 0.03 <= purchases / total <= 0.12
    assert 0.15 <= bounces / total <= 0.35


def test_device_mix(week_rows):
    sessions = group_sessions(week_rows)
    by_device = defaultdict(lambda: [0, 0])  # device -> [sessions, purchases]
    for rows in sessions.values():
        device = rows[0][DEVICE]
        by_device[device][0] += 1
        if rows[-1][TYPE] == "purchase":
            by_device[device][1] += 1
    total = len(sessions)
    mobile_share = by_device["mobile"][0] / total
    assert 0.5 <= mobile_share <= 0.7
    conv_mobile = by_device["mobile"][1] / by_device["mobile"][0]
    conv_desktop = by_device["desktop"][1] / by_device["desktop"][0]
    assert conv_mobile < conv_desktop


def test_day_variation():
    rows = Simulator(seed=42).events_for_window(T0, T0 + 14 * DAY)
    per_day = defaultdict(set)
    for r in rows:
        per_day[r[TIME].date()].add(r[SID])
    counts = [len(s) for s in per_day.values()]
    assert len(counts) == 14
    assert 600 < sum(counts) / 14 < 1600  # масштаб одной студии: ~1000 визитов в день
    assert max(counts) / min(counts) > 1.3  # дни заметно отличаются друг от друга


def test_weekend_boost():
    rows = Simulator(seed=42).events_for_window(T0, T0 + 14 * DAY)
    per_day = defaultdict(set)
    for r in rows:
        per_day[r[TIME].date()].add(r[SID])
    weekend = [len(s) for d, s in per_day.items() if d.weekday() >= 5]
    weekday = [len(s) for d, s in per_day.items() if d.weekday() <= 3]
    assert sum(weekend) / len(weekend) > sum(weekday) / len(weekday)


def test_page_weights(week_rows):
    counts = defaultdict(int)
    for r in week_rows:
        if r[TYPE] == "page_view":
            counts[r[PAGE]] += 1
    total = sum(counts.values())
    assert counts["/"] / total > 0.25  # главная — самая посещаемая
    assert max(counts.values()) / min(counts.values()) > 1.5  # не равномерно


def test_multi_page_sessions(week_rows):
    sessions = group_sessions(week_rows)
    multi = 0
    for rows in sessions.values():
        n_pages = sum(1 for r in rows if r[TYPE] == "page_view")
        assert 1 <= n_pages <= 3
        if n_pages >= 2:
            multi += 1
    assert 0.2 < multi / len(sessions) < 0.6


def test_promo_days():
    days = [dt.date(2026, 11, 16) + dt.timedelta(days=i) for i in range(14)]
    promos = [d for d in days if day_factor(d)[1]]
    assert 1 <= len(promos) <= 2  # 1–2 промо-дня на две недели
    for d in promos:
        assert day_factor(d)[0] >= 1.4
    # в промо-день доля рекламного трафика выше обычной (~0.20)
    promo = promos[0]
    t0 = dt.datetime(promo.year, promo.month, promo.day, tzinfo=dt.timezone.utc).timestamp()
    rows = Simulator(seed=42).events_for_window(t0, t0 + DAY)
    sessions = group_sessions(rows)
    ads = sum(1 for rows_s in sessions.values() if rows_s[0][UTM] == "ads")
    assert ads / len(sessions) > 0.35
