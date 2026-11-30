"""CLI генератора: backfill и stream."""
import argparse
import datetime as dt
import logging
import os
import time

from clickhouse_connect.driver.exceptions import OperationalError

from .simulator import Simulator
from .sink import Sink, backfill, connect, ensure_schema, max_session_id

log = logging.getLogger("spa_events")
SCHEMA_PATH = os.environ.get("SCHEMA_PATH", "/app/sql/01-schema.sql")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="spa_events")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_backfill = sub.add_parser("backfill")
    p_backfill.add_argument("--days", type=int, default=14)
    p_backfill.add_argument("--seed", type=int, default=None)
    p_stream = sub.add_parser("stream")
    p_stream.add_argument("--seed", type=int, default=None)
    p_stream.add_argument("--batch-seconds", type=float, default=5.0)
    args = parser.parse_args()

    client = connect()
    ensure_schema(client, SCHEMA_PATH)
    sink = Sink(client)
    first_id = max_session_id(client) + 1
    sim = Simulator(seed=args.seed, first_session_id=first_id)

    if args.cmd == "backfill":
        today = dt.datetime.now(dt.timezone.utc).date()
        started = time.monotonic()
        total = backfill(client, sink, sim, days=args.days, today=today)
        log.info("backfill: %d rows in %.1f s", total, time.monotonic() - started)
        return

    log.info("stream: старт с session_id=%d, батч %.0f с", first_id, args.batch_seconds)
    while True:
        t0 = time.time()
        rows = sim.events_for_window(t0, t0 + args.batch_seconds)
        while True:
            try:
                sink.insert_events(rows)
                break
            except OperationalError:
                log.warning("ClickHouse недоступен, держу батч (%d строк), повтор через 5 с", len(rows))
                time.sleep(5)
        elapsed = time.time() - t0
        if elapsed < args.batch_seconds:
            time.sleep(args.batch_seconds - elapsed)


if __name__ == "__main__":
    main()
