#!/usr/bin/env python3
"""Проверка пункта 8 чек-листа: дашборд provisioned, 11 панелей, запросы панелей возвращают данные,
выручка панели совпадает с прямым SQL (защита от таймзон и пустых панелей)."""
import time

from common import Reporter, ch_query, gf_api, load_env


def ds_frame(sql, frm, to):
    body = {"queries": [{"refId": "A",
                         "datasource": {"type": "grafana-clickhouse-datasource", "uid": "clickhouse-spa"},
                         "queryType": "sql", "rawSql": sql, "format": 1}],
            "from": str(frm), "to": str(to)}
    d = gf_api("/api/ds/query", body=body)
    res = d["results"]["A"]
    if "error" in res:
        raise RuntimeError(res["error"])
    frames = res.get("frames", [])
    return frames[0] if frames else None


def ds_query(sql, frm, to):
    frame = ds_frame(sql, frm, to)
    return frame["data"]["values"] if frame else []


def main():
    load_env()
    r = Reporter()

    # 1. Дашборд на месте, 11 панелей
    try:
        dash = gf_api("/api/dashboards/uid/spa-site-analytics")["dashboard"]
        r.check("дашборд spa-site-analytics существует", True)
    except Exception as e:
        r.check("дашборд spa-site-analytics существует", False, str(e))
        r.finish()
    panels = [p for p in dash.get("panels", []) if p.get("type") != "row"]
    r.equal("11 панелей", 11, len(panels))

    # 2. Каждый запрос панели за 7 дней возвращает непустые данные
    for p in panels:
        for t in p.get("targets", []):
            sql = t.get("rawSql", "")
            if not sql:
                continue
            name = f"панель «{p['title']}» непустая"
            try:
                vals = ds_query(sql, "now-7d", "now")
                r.check(name, bool(vals) and any(len(col) > 0 for col in vals))
            except Exception as e:
                r.check(name, False, str(e))

    # 3. barchart рисует только при строковом/временном поле оси X (Grafana 12: иначе панель пустая)
    for p in panels:
        if p.get("type") != "barchart":
            continue
        sql = p["targets"][0].get("rawSql", "")
        name = f"barchart «{p['title']}»: есть поле оси X (string/time)"
        try:
            frame = ds_frame(sql, "now-7d", "now")
            types = [f["type"] for f in frame["schema"]["fields"]] if frame else []
            r.check(name, any(t in ("string", "time") for t in types), f"(типы полей: {types})")
        except Exception as e:
            r.check(name, False, str(e))

    # 3b. piechart рисует все строки только при reduceOptions.values = true
    # (Grafana 12: иначе каждый числовой столбец сворачивается в один сектор)
    for p in panels:
        if p.get("type") != "piechart":
            continue
        name = f"piechart «{p['title']}»: построчные сектора (values=true, строки ≥ 2)"
        try:
            values_flag = p.get("options", {}).get("reduceOptions", {}).get("values") is True
            frame = ds_frame(p["targets"][0].get("rawSql", ""), "now-7d", "now")
            fields = frame["schema"]["fields"] if frame else []
            rows = len(frame["data"]["values"][0]) if frame and frame["data"]["values"] else 0
            has_label = any(f["type"] == "string" for f in fields)
            r.check(name, values_flag and has_label and rows >= 2,
                    f"(values={values_flag}, строковое поле={has_label}, строк={rows})")
        except Exception as e:
            r.check(name, False, str(e))

    # 4. Выручка панели == прямой SQL на одном фиксированном окне
    to_ms = int(time.time() * 1000)
    frm_ms = to_ms - 7 * 86400 * 1000
    rev_panel = next(p for p in panels if p["title"] == "Выручка по дням")
    vals = ds_query(rev_panel["targets"][0]["rawSql"], frm_ms, to_ms)
    sql = (f"SELECT sum(revenue) FROM spa.events WHERE event_type = 'purchase' "
           f"AND event_time >= toDateTime64({frm_ms}/1000, 3) AND event_time <= toDateTime64({to_ms}/1000, 3)")
    direct_raw = ch_query(sql)
    # Пустое состояние — явный FAIL, а не 0 == 0: сверка должна доказывать, а не проходить вакуумно
    if not vals or len(vals) < 2 or not any(vals[1]) or not direct_raw:
        r.check("выручка панели == прямой SQL", False, "(пустой результат: нет данных для сверки)")
    else:
        via_grafana = sum(vals[1])
        direct = int(direct_raw)
        r.check("выручка панели == прямой SQL", via_grafana == direct and direct > 0,
                f"(grafana={via_grafana}, direct={direct})")
        print(f"выручка за окно: grafana={via_grafana}, direct={direct}")
    r.finish()


if __name__ == "__main__":
    main()