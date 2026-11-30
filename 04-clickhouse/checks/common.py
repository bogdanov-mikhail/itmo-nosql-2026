"""Общие помощники проверок: .env, запросы к ClickHouse и Grafana, отчёт PASS/FAIL."""
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]


def load_env():
    """Читает .env из корня лабы в os.environ (как source .env в bash)."""
    for line in (LAB_ROOT / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ[key.strip()] = value.strip()


def ch_query(sql, port=None, database=None):
    """POST запрос к ClickHouse HTTP, возвращает тело без пробелов по краям."""
    port = port or os.environ.get("CH_HTTP_PORT", "18123")
    url = f"http://127.0.0.1:{port}/"
    if database:
        url += f"?database={database}"
    req = urllib.request.Request(url, data=sql.encode(), headers={
        "X-ClickHouse-User": "default",
        "X-ClickHouse-Key": os.environ["CLICKHOUSE_PASSWORD"],
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode().strip()


def gf_api(path, port=None, body=None, method=None):
    """Запрос к API Grafana с basic-auth admin, возвращает разобранный JSON."""
    port = port or os.environ.get("GF_PORT", "23100")
    auth = "admin:" + os.environ["GRAFANA_ADMIN_PASSWORD"]
    headers = {
        "Authorization": "Basic " + base64.b64encode(auth.encode()).decode(),
        "Content-Type": "application/json",
    }
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers=headers,
        data=json.dumps(body).encode() if body is not None else None, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


class Reporter:
    def __init__(self):
        self.passed = 0
        self.failed = 0

    def check(self, name, ok, detail=""):
        if ok:
            self.passed += 1
            print(f"PASS: {name}")
        else:
            self.failed += 1
            print(f"FAIL: {name} {detail}".rstrip())

    def equal(self, name, expected, actual):
        self.check(name, expected == actual, f"(ожидалось '{expected}', получено '{actual}')")

    def contains(self, name, needle, text):
        self.check(name, needle in text, f"(нет '{needle}')")

    def finish(self):
        print(f"Итого: PASS={self.passed} FAIL={self.failed}")
        sys.exit(1 if self.failed else 0)