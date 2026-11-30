#!/usr/bin/env python3
"""Негативные сценарии пайплайна: идемпотентность, рост, коллизии, отказ CH, TTL."""
import subprocess
import time

from common import LAB_ROOT, Reporter, ch_query, load_env


def compose(*args, quiet=False):
    p = subprocess.run(["docker", "compose", *args], cwd=LAB_ROOT,
                       capture_output=True, text=True)
    if not quiet:
        out = (p.stdout + p.stderr).strip()
        if out:
            print(out)
    return p.stdout + p.stderr


def q(sql):
    return ch_query(sql, database="spa")


def wait_greater(fn, start, timeout=180):
    """Поток одной студии невелик (~1 событие в 30 с): ждём роста поллингом, а не фиксированной паузой."""
    deadline = time.time() + timeout
    val = start
    while time.time() < deadline:
        time.sleep(5)
        val = fn()
        if val > start:
            break
    return val


def main():
    load_env()
    r = Reporter()

    print("== 1. Идемпотентность повторного backfill ==")
    # stream пишет сегодняшние строки, поэтому сравниваем только прошедшие дни
    c0 = q("SELECT count() FROM spa.events WHERE toDate(event_time) < today()")
    out = compose("run", "--rm", "--entrypoint", "python", "generator",
                  "-m", "spa_events", "backfill", "--days", "14", quiet=True)
    print("\n".join(out.strip().splitlines()[-3:]))
    c1 = q("SELECT count() FROM spa.events WHERE toDate(event_time) < today()")
    print(f"count прошедших дней: до={c0} после={c1}")
    r.equal("повторный backfill не дублирует строки", c0, c1)

    print("== 2. Рост данных в stream ==")
    c0 = int(q("SELECT count() FROM spa.events"))
    c1 = wait_greater(lambda: int(q("SELECT count() FROM spa.events")), c0)
    print(f"count: до={c0} после ожидания роста (≤180 с)={c1}")
    r.check("stream добавляет строки", c1 > c0)

    print("== 3. Коллизии session_id после перезапуска генератора ==")
    compose("restart", "generator", quiet=True)
    time.sleep(20)
    coll = q("SELECT count() FROM (SELECT session_id FROM spa.events GROUP BY session_id HAVING uniq(user_id) > 1)")
    print(f"session_id с двумя пользователями: {coll}")
    r.equal("коллизий session_id нет", "0", coll)
    m0 = int(q("SELECT max(session_id) FROM spa.events"))
    m1 = wait_greater(lambda: int(q("SELECT max(session_id) FROM spa.events")), m0)
    print(f"max(session_id): до={m0} после ожидания роста (≤180 с)={m1}")
    r.check("нумерация продолжается после перезапуска", m1 > m0)

    print("== 4. ClickHouse недоступен: retry и догон ==")
    c0 = int(q("SELECT count() FROM spa.events"))
    compose("stop", "clickhouse", quiet=True)
    time.sleep(15)
    logs = compose("logs", "--since", "30s", "generator", quiet=True)
    retry_logs = sum(1 for line in logs.splitlines() if "недоступен" in line or "повтор" in line)
    print(f"строк retry в логах генератора: {retry_logs}")
    compose("start", "clickhouse", quiet=True)
    for _ in range(30):
        cid = compose("ps", "-q", "clickhouse", quiet=True).strip()
        health = subprocess.run(["docker", "inspect", "-f", "{{.State.Health.Status}}", cid],
                                capture_output=True, text=True).stdout.strip()
        if health == "healthy":
            break
        time.sleep(2)
    c1 = wait_greater(lambda: int(q("SELECT count() FROM spa.events")), c0)
    print(f"count: до остановки={c0} после восстановления (≤180 с)={c1}")
    r.check("генератор ретраил при недоступном CH", retry_logs > 0)
    r.check("после восстановления данные снова растут", c1 > c0)

    print("== 5. TTL: партиция 31-дневной давности удаляется ==")
    part = q("SELECT toString(toDate(now() - INTERVAL 31 DAY))")
    q("INSERT INTO spa.events SELECT now() - INTERVAL 31 DAY, 'page_view', 9000000000 + number, "
      "1, '/', '', 'direct', 'desktop', 'chrome', 1, 0 FROM numbers(100)")
    # OPTIMIZE FINAL удаляет строки, но оставляет пустую активную часть без TTL-инфо;
    # MATERIALIZE TTL с ttl_only_drop_parts=1 удаляет истёкшую партицию целиком
    q("ALTER TABLE spa.events MATERIALIZE TTL")
    for _ in range(30):
        if q("SELECT count() FROM system.mutations WHERE table = 'events' AND NOT is_done") == "0":
            break
        time.sleep(2)
    time.sleep(3)
    # пустые части после TTL убирает фоновая очистка (~60 с) — ждём её
    parts = "1"
    for _ in range(60):
        parts = q(f"SELECT count() FROM system.parts WHERE table = 'events' AND active AND partition = '{part}'")
        if parts == "0":
            break
        time.sleep(2)
    old = q("SELECT count() FROM spa.events WHERE event_time < today() - 30")
    print(f"активных частей в партиции {part}: {parts}; строк старше 30 дней: {old}")
    r.equal("TTL удалил партицию 31-дневной давности", "0", parts)
    r.equal("тестовые строки удалены", "0", old)
    r.finish()


if __name__ == "__main__":
    main()