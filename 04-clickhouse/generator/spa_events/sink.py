"""Подключение к ClickHouse, батч-вставка с retry, backfill по дням."""
import datetime as dt
import logging
import os
import time

import clickhouse_connect
from clickhouse_connect.driver.exceptions import OperationalError

from .simulator import EVENT_COLUMNS

log = logging.getLogger("spa_events.sink")
UTC = dt.timezone.utc


def connect():
    # Привязка к базе default: на пустом сервере базы spa ещё нет, её создаёт
    # ensure_schema. Все запросы используют полное имя spa.events.
    return clickhouse_connect.get_client(
        host=os.environ.get("CH_HOST", "clickhouse"),
        port=int(os.environ.get("CH_PORT", "8123")),
        username=os.environ.get("CH_USER", "default"),
        password=os.environ.get("CH_PASSWORD", ""),
        database="default",
    )


class Sink:
    def __init__(self, client, retries: int = 5, backoff: float = 1.0):
        self._client = client
        self._retries = retries
        self._backoff = backoff

    def insert_events(self, rows: list[tuple]) -> int:
        if not rows:
            return 0
        for attempt in range(self._retries):
            try:
                self._client.insert(
                    "spa.events",
                    rows,
                    column_names=list(EVENT_COLUMNS),
                    settings={"async_insert": 0},
                )
                return len(rows)
            except OperationalError:
                if attempt == self._retries - 1:
                    raise
                delay = self._backoff * 2**attempt
                log.warning("вставка не удалась (попытка %d), повтор через %.0f с", attempt + 1, delay)
                time.sleep(delay)
        raise AssertionError("недостижимо")


def existing_days(client) -> set[dt.date]:
    rows = client.query("SELECT DISTINCT toDate(event_time) FROM spa.events").result_rows
    return {r[0] for r in rows}


def max_session_id(client) -> int:
    return int(client.query("SELECT max(session_id) FROM spa.events").result_rows[0][0])


def ensure_schema(client, sql_path: str) -> None:
    with open(sql_path, encoding="utf-8") as f:
        sql = f.read()
    for stmt in sql.split(";"):
        if stmt.strip():
            client.command(stmt)


def backfill(client, sink, sim, days: int, today: dt.date) -> int:
    """Заполняет дни [today-days, today-1], пропуская уже заполненные."""
    filled = existing_days(client)
    total = 0
    for offset in range(days, 0, -1):
        day = today - dt.timedelta(days=offset)
        if day in filled:
            log.info("день %s уже заполнен, пропускаю", day)
            continue
        midnight = dt.datetime.combine(day, dt.time(), tzinfo=UTC).timestamp()
        for hour in range(24):
            rows = sim.events_for_window(midnight + hour * 3600, midnight + (hour + 1) * 3600)
            # хвосты сессий за полночью отбрасываем: день должен быть заполнен ровно своими строками
            rows = [r for r in rows if r[0].date() == day]
            total += sink.insert_events(rows)
        log.info("день %s загружен", day)
    return total
