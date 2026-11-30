"""Каталог услуг и веса распределений для симулятора."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    slug: str
    price: int  # целые рубли
    weight: float


SERVICES: tuple[Service, ...] = (
    Service("classic-massage", 3500, 0.30),
    Service("oil-massage", 4200, 0.25),
    Service("spa-day", 9900, 0.10),
    Service("facial-care", 5600, 0.15),
    Service("hammam", 3800, 0.12),
    Service("couples-program", 12900, 0.08),
)

PAGES: tuple[tuple[str, float], ...] = (
    ("/", 0.35), ("/services", 0.25), ("/prices", 0.15),
    ("/blog", 0.10), ("/about", 0.08), ("/contacts", 0.07),
)

SOURCES: tuple[tuple[str, float], ...] = (
    ("direct", 0.30), ("search", 0.35), ("ads", 0.20), ("social", 0.10), ("email", 0.05),
)
DEVICES: tuple[tuple[str, float], ...] = (
    ("mobile", 0.60), ("desktop", 0.35), ("tablet", 0.05),
)
BROWSERS: tuple[tuple[str, float], ...] = (
    ("chrome", 0.55), ("safari", 0.30), ("firefox", 0.08), ("edge", 0.07),
)

# Понедельник тише, пятница–воскресенье оживлённее (индексы 0–6 = пн–вс).
WEEKDAY_FACTORS: tuple[float, ...] = (0.75, 0.85, 0.95, 1.00, 1.15, 1.30, 1.20)

BASE_SESSIONS_PER_DAY = 1_000
USER_POOL = 3_000
