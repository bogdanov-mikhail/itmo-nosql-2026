"""Тесты sink: батч-вставка, retry, идемпотентный backfill (fake client, без сети)."""
import datetime as dt
from types import SimpleNamespace

import pytest
from clickhouse_connect.driver.exceptions import OperationalError

from spa_events.simulator import EVENT_COLUMNS, Simulator
from spa_events.sink import Sink, backfill

T0 = dt.datetime(2026, 11, 16, tzinfo=dt.timezone.utc).timestamp()
UTC = dt.timezone.utc


class FakeClient:
    def __init__(self, fail_times=0, days=()):
        self.fail_times = fail_times
        self.attempts = 0
        self.inserts = []
        self.commands = []
        self._days = days

    def insert(self, table, data, column_names=None, settings=None):
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise OperationalError("соединение упало")
        self.inserts.append((table, data, column_names, settings))

    def query(self, sql):
        if "toDate(event_time)" in sql:
            rows = [(d,) for d in self._days]
        elif "max(session_id)" in sql:
            rows = [(0,)]
        else:
            rows = []
        return SimpleNamespace(result_rows=rows)

    def command(self, sql):
        self.commands.append(sql)


class RecordingSink:
    def __init__(self):
        self.calls = []

    def insert_events(self, rows):
        self.calls.append(rows)
        return len(rows)


def test_insert_batch_columns():
    rows = Simulator(seed=1).events_for_window(T0, T0 + 600)
    client = FakeClient()
    n = Sink(client, backoff=0).insert_events(rows)
    assert n == len(rows) > 0
    table, data, columns, settings = client.inserts[0]
    assert table == "spa.events"
    assert tuple(columns) == EVENT_COLUMNS
    assert data == rows
    assert settings["async_insert"] == 0


def test_retry_then_success():
    rows = Simulator(seed=1).events_for_window(T0, T0 + 600)
    client = FakeClient(fail_times=2)
    n = Sink(client, retries=5, backoff=0).insert_events(rows)
    assert n == len(rows)
    assert client.attempts == 3


def test_retry_exhausted():
    rows = Simulator(seed=1).events_for_window(T0, T0 + 600)
    client = FakeClient(fail_times=99)
    with pytest.raises(OperationalError):
        Sink(client, retries=5, backoff=0).insert_events(rows)
    assert client.attempts == 5


def test_backfill_skips_existing_days():
    today = dt.date(2026, 11, 30)
    filled = {today - dt.timedelta(days=1), today - dt.timedelta(days=2)}
    client = FakeClient(days=filled)
    recording = RecordingSink()
    backfill(client, recording, Simulator(seed=7), days=14, today=today)
    inserted_days = {r[0].date() for rows in recording.calls for r in rows}
    expected = {today - dt.timedelta(days=i) for i in range(1, 15)} - filled
    assert inserted_days == expected
    assert len(recording.calls) == 12 * 24  # почасовые батчи только недостающих дней


def test_connect_does_not_bind_target_database(monkeypatch):
    """На пустом сервере базы spa ещё нет: connect не должен привязываться к ней
    (ensure_schema создаёт базу позже; все запросы используют spa.events)."""
    from spa_events import sink

    captured = {}

    def fake_get_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(sink.clickhouse_connect, "get_client", fake_get_client)
    monkeypatch.setenv("CH_DATABASE", "spa")
    sink.connect()
    assert captured.get("database", "default") == "default"
