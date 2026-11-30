// Нагрузочный профиль ЛР-4: конкурентные аналитические запросы к ClickHouse,
// как в панелях дашборда. Только чтение; пишут данные генератор в фоне.
// Запуск: docker run --rm --network lab04_default --env-file .env \
//   -e CH_HOST=clickhouse -e CH_PORT=8123 \
//   -v "$PWD/checks:/scripts:ro" grafana/k6:2.4.0 run /scripts/load.js
import http from 'k6/http';
import { check } from 'k6';

const HOST = __ENV.CH_HOST || 'clickhouse';
const PORT = __ENV.CH_PORT || '8123';
const USER = __ENV.CH_USER || 'default';
const PASSWORD = __ENV.CH_PASSWORD || __ENV.CLICKHOUSE_PASSWORD || '';

// Пять запросов панелей дашборда; окно подставляется случайно (1–14 дней).
const QUERIES = [
  // Сессии и посетители по дням
  (d) => `SELECT toDate(event_time) AS d, uniq(session_id) AS sessions, uniq(user_id) AS users
          FROM spa.events WHERE event_time >= now() - INTERVAL ${d} DAY GROUP BY d ORDER BY d`,
  // Воронка (этапы строками, как в панели)
  (d) => `SELECT t.1 AS stage, t.2 AS sessions FROM (
            SELECT arrayJoin([
              ('1. Визит', uniq(session_id)),
              ('2. Услуга', uniqIf(session_id, event_type = 'service_view')),
              ('3. Корзина', uniqIf(session_id, event_type = 'add_to_cart')),
              ('4. Оформление', uniqIf(session_id, event_type = 'checkout_start')),
              ('5. Покупка', uniqIf(session_id, event_type = 'purchase'))
            ]) AS t FROM spa.events WHERE event_time >= now() - INTERVAL ${d} DAY
          ) ORDER BY stage`,
  // Выручка по дням
  (d) => `SELECT toDate(event_time) AS d, sum(revenue) AS revenue
          FROM spa.events WHERE event_time >= now() - INTERVAL ${d} DAY AND event_type = 'purchase'
          GROUP BY d ORDER BY d`,
  // Конверсия по устройствам
  (d) => `SELECT device, uniq(session_id) AS sessions,
                 uniqIf(session_id, event_type = 'purchase') AS purchases,
                 round(100 * purchases / sessions, 2) AS conversion_pct
          FROM spa.events WHERE event_time >= now() - INTERVAL ${d} DAY
          GROUP BY device ORDER BY sessions DESC`,
  // Топ страниц
  (d) => `SELECT page, count() AS views
          FROM spa.events WHERE event_time >= now() - INTERVAL ${d} DAY AND event_type = 'page_view'
          GROUP BY page ORDER BY views DESC LIMIT 10`,
];

export const options = {
  scenarios: {
    panel_queries: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '10s', target: 2 },
        { duration: '60s', target: 5 },
        { duration: '10s', target: 0 },
      ],
      gracefulRampDown: '10s',
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500'],
  },
};

export default function () {
  const days = 1 + Math.floor(Math.random() * 14);
  const sql = QUERIES[Math.floor(Math.random() * QUERIES.length)](days);
  const res = http.post(`http://${HOST}:${PORT}/?database=spa`, sql, {
    headers: {
      'X-ClickHouse-User': USER,
      'X-ClickHouse-Key': PASSWORD,
    },
  });
  check(res, { 'status 200': (r) => r.status === 200 });
}
