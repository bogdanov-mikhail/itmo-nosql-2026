-- Схема аналитики сайта SPA-студии. Идемпотентно: IF NOT EXISTS.
CREATE DATABASE IF NOT EXISTS spa;

CREATE TABLE IF NOT EXISTS spa.events
(
    event_time  DateTime64(3, 'UTC') CODEC(Delta(8), ZSTD(1)),
    event_type  LowCardinality(String),
    session_id  UInt64 CODEC(Delta(8), ZSTD(1)),
    user_id     UInt32 CODEC(T64, ZSTD(1)),
    page        LowCardinality(String),
    service     LowCardinality(String),
    utm_source  LowCardinality(String),
    device      LowCardinality(String),
    browser     LowCardinality(String),
    is_new_user UInt8 CODEC(T64, ZSTD(1)),
    revenue     UInt32 CODEC(T64, ZSTD(1))
)
ENGINE = MergeTree
PARTITION BY toDate(event_time)
ORDER BY (event_type, event_time)
TTL toDateTime(event_time) + INTERVAL 30 DAY DELETE
SETTINGS ttl_only_drop_parts = 1;
