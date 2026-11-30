#!/usr/bin/env python3
"""Проверка пункта 4 чек-листа: ClickHouse развёрнут, схема на месте, лимит памяти, порты только loopback."""
import os
import subprocess
import urllib.request

from common import LAB_ROOT, Reporter, ch_query, load_env


def docker(*args):
    return subprocess.run(["docker", *args], cwd=LAB_ROOT, capture_output=True,
                          text=True, check=True).stdout.strip()


def main():
    load_env()
    r = Reporter()
    port = os.environ.get("CH_HTTP_PORT", "18123")

    cid = docker("compose", "ps", "-q", "clickhouse")
    if not cid:
        print("FAIL: контейнер clickhouse не запущен")
        raise SystemExit(1)

    r.equal("clickhouse healthy", "healthy",
            docker("inspect", "--format", "{{.State.Health.Status}}", cid))
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/ping", timeout=10) as resp:
        r.equal("ping", "Ok.", resp.read().decode().strip())
    r.equal("version", "26.8.51.4", ch_query("SELECT version()"))

    ddl = ch_query("SHOW CREATE TABLE spa.events")
    r.contains("движок MergeTree", "MergeTree", ddl)
    r.contains("партиционирование по дням", "PARTITION BY toDate(event_time)", ddl)
    r.contains("ключ сортировки", "ORDER BY (event_type, event_time)", ddl)
    r.contains("TTL 30 дней", "TTL toDateTime(event_time) + toIntervalDay(30)", ddl)

    # Эффективный лимит может быть ниже настроенного: ClickHouse динамически корректирует
    # жёсткий лимит под давление памяти (memory_worker_dynamic_hard_limit). Проверяем потолок.
    mem = int(ch_query("SELECT value FROM system.server_settings WHERE name = 'max_server_memory_usage'"))
    print(f"max_server_memory_usage (эффективный): {mem}")
    r.check("max_server_memory_usage <= 2 GiB", 0 < mem <= 2147483648, f"(получено {mem})")

    ports = docker("port", cid)
    print(ports)
    r.check("все порты на 127.0.0.1",
            all(line.split("-> ")[1].startswith("127.0.0.1:")
                for line in ports.splitlines() if "->" in line))
    r.finish()


if __name__ == "__main__":
    main()