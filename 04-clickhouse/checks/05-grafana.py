#!/usr/bin/env python3
"""Проверка пункта 7 чек-листа: Grafana поднята, плагин установлен, datasource работает реальным запросом."""
from common import Reporter, gf_api, load_env


def ds_query_count():
    body = {"queries": [{"refId": "A",
                         "datasource": {"type": "grafana-clickhouse-datasource", "uid": "clickhouse-spa"},
                         "queryType": "sql",
                         "rawSql": "SELECT count() AS c FROM spa.events",
                         "format": 1}],
            "from": "now-1h", "to": "now"}
    try:
        d = gf_api("/api/ds/query", body=body)
        return d["results"]["A"]["frames"][0]["data"]["values"][0][0]
    except Exception:
        return -1


def main():
    load_env()
    r = Reporter()

    try:
        health = gf_api("/api/health")
        r.equal("api/health database ok", "ok", health.get("database"))
    except Exception as e:
        r.check("api/health database ok", False, str(e))

    try:
        ds = gf_api("/api/datasources/uid/clickhouse-spa")
        r.equal("datasource clickhouse-spa существует", "clickhouse-spa", ds.get("uid"))
        r.equal("тип grafana-clickhouse-datasource", "grafana-clickhouse-datasource", ds.get("type"))
        r.equal("база spa", "spa", ds.get("jsonData", {}).get("defaultDatabase"))
        r.equal("пароль задан (secureJsonFields)", True, ds.get("secureJsonFields", {}).get("password"))
    except Exception as e:
        r.check("datasource clickhouse-spa существует", False, str(e))

    try:
        plugin = gf_api("/api/plugins/grafana-clickhouse-datasource/settings")
        r.equal("плагин версии 4.24.0", "4.24.0", plugin.get("info", {}).get("version"))
    except Exception as e:
        r.check("плагин версии 4.24.0", False, str(e))

    # Реальный запрос через datasource: пароль $__env подставился, native-протокол работает.
    count = ds_query_count()
    print(f"count() через datasource: {count}")
    r.check("ds/query вернул count() > 0", isinstance(count, int) and count > 0)
    r.finish()


if __name__ == "__main__":
    main()