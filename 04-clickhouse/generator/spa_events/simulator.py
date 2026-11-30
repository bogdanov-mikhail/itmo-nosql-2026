"""Детерминированная модель сессий посетителей: суточная волна, профиль дней недели,
промо-дни и воронка с отвалами."""
import datetime as dt
import math
import random

from .catalog import (
    BASE_SESSIONS_PER_DAY, BROWSERS, DEVICES, PAGES, SERVICES, SOURCES, USER_POOL,
    WEEKDAY_FACTORS,
)

EVENT_COLUMNS: tuple[str, ...] = (
    "event_time", "event_type", "session_id", "user_id", "page", "service",
    "utm_source", "device", "browser", "is_new_user", "revenue",
)

UTC = dt.timezone.utc

# Суточная волна: пик около 14:00 UTC, ночью ~0,3 пика.
_WAVE = tuple(0.3 + 0.7 * math.exp(-((h - 14) ** 2) / 50) for h in range(24))
_NORM = sum(_WAVE) / 24


def _rate_per_second(hour: int, factor: float) -> float:
    return BASE_SESSIONS_PER_DAY / 86400 * _WAVE[hour] / _NORM * factor


def day_factor(day: dt.date) -> tuple[float, bool]:
    """Множитель трафика дня и признак промо-дня. Зависит только от даты,
    поэтому backfill и stream дают одинаковый профиль одного и того же дня."""
    rng = random.Random(day.toordinal())
    factor = WEEKDAY_FACTORS[day.weekday()] * rng.uniform(0.85, 1.15)
    promo = day.toordinal() % 9 == 4  # 1–2 промо-дня на две недели
    if promo:
        factor *= 1.6
    return factor, promo


# В промо-день рекламный трафик утроен (веса перенормируются).
_PROMO_SOURCES = tuple(
    (name, weight * (3.0 if name == "ads" else 1.0)) for name, weight in SOURCES
)


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam < 30:  # Кнут для малых окон (stream)
        limit, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= rng.random()
            if p <= limit:
                return k
            k += 1
    return max(0, round(rng.gauss(lam, math.sqrt(lam))))


def _weighted(rng: random.Random, pairs) -> str:
    x = rng.random() * sum(w for _, w in pairs)
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if x <= acc:
            return value
    return pairs[-1][0]


class Simulator:
    def __init__(self, seed: int | None = None, first_session_id: int = 1):
        self._rng = random.Random(seed)
        self._next_sid = first_session_id
        self._seen_users: list[int] = []

    @property
    def next_session_id(self) -> int:
        return self._next_sid

    def events_for_window(self, t0: float, t1: float) -> list[tuple]:
        rows: list[tuple] = []
        cur = t0
        while cur < t1:
            hour_end = (math.floor(cur / 3600) + 1) * 3600
            seg_end = min(hour_end, t1)
            hour = int(cur // 3600) % 24
            factor, promo = day_factor(dt.datetime.fromtimestamp(cur, tz=UTC).date())
            sources = _PROMO_SOURCES if promo else SOURCES
            n = _poisson(self._rng, _rate_per_second(hour, factor) * (seg_end - cur))
            starts = sorted(self._rng.uniform(cur, seg_end) for _ in range(n))
            for start in starts:
                rows.extend(self._session(start, sources))
            cur = seg_end
        return rows

    def _session(self, start: float, sources) -> list[tuple]:
        rng = self._rng
        sid = self._next_sid
        self._next_sid += 1

        if self._seen_users and rng.random() < 0.30:  # вернувшийся посетитель
            uid, is_new = rng.choice(self._seen_users), 0
        else:
            uid, is_new = rng.randrange(USER_POOL), 1
            self._seen_users.append(uid)

        device = _weighted(rng, DEVICES)
        source = _weighted(rng, sources)
        browser = _weighted(rng, BROWSERS)
        base = (start, sid, uid, source, device, browser, is_new)

        if rng.random() < 0.25:  # отказ: один просмотр страницы и уход
            return [self._row(start, "page_view", _weighted(rng, PAGES), "", 0, base)]

        # Неотказная сессия: 1–3 просмотра страниц, затем воронка.
        n_pages = rng.choices((1, 2, 3), weights=(0.5, 0.3, 0.2))[0]
        rows = []
        t = start
        for i in range(n_pages):
            if i:
                t += rng.uniform(5, 90)
            rows.append(self._row(t, "page_view", _weighted(rng, PAGES), "", 0, base))

        service = _weighted(rng, tuple((s.slug, s.weight) for s in SERVICES))
        price = next(s.price for s in SERVICES if s.slug == service)
        page = f"/services/{service}"
        steps = (("service_view", 1.0), ("add_to_cart", 0.30),
                 ("checkout_start", 0.60), ("purchase", 0.75))
        for event_type, prob in steps:
            if event_type != "service_view":
                if device == "mobile":  # на мобильных конверсия ниже
                    prob *= 0.7
                if rng.random() >= prob:
                    break
            t += rng.uniform(5, 90)
            revenue = price if event_type == "purchase" else 0
            rows.append(self._row(t, event_type, page, service, revenue, base))
        return rows

    @staticmethod
    def _row(ts, event_type, page, service, revenue, base) -> tuple:
        start, sid, uid, source, device, browser, is_new = base
        return (
            dt.datetime.fromtimestamp(ts, tz=UTC), event_type, sid, uid, page,
            service, source, device, browser, is_new, revenue,
        )
