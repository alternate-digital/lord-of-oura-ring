"""Таблицы ru в derived.db (рядом с таблицами paindespik)."""
import sqlite3


def ensure_ru_schema(con: sqlite3.Connection) -> None:
    con.executescript("""
        CREATE TABLE IF NOT EXISTS factors (
            day TEXT, key TEXT, value TEXT, source TEXT, ts INTEGER,
            PRIMARY KEY (day, key));
        CREATE TABLE IF NOT EXISTS screen_intervals (
            start_unix INTEGER PRIMARY KEY, end_unix INTEGER);
        CREATE TABLE IF NOT EXISTS phone_steps (
            start_unix INTEGER PRIMARY KEY, end_unix INTEGER, steps INTEGER);
        -- эталонная прогулка: множитель шагомера телефона (ru.steps_calib)
        CREATE TABLE IF NOT EXISTS steps_calib (
            id INTEGER PRIMARY KEY CHECK (id=1), phone_k REAL, start_unix INTEGER,
            end_unix INTEGER, ref_steps INTEGER, phone_steps INTEGER, meters INTEGER,
            height_cm INTEGER, updated_unix INTEGER);
        CREATE TABLE IF NOT EXISTS ring_battery (
            t INTEGER PRIMARY KEY, pct INTEGER);
        -- активность (дизайн 09.12): метки отрезков и настройки недели
        CREATE TABLE IF NOT EXISTS activity_labels (
            day TEXT, start_unix INTEGER, end_unix INTEGER, kind TEXT, source TEXT,
            updated_unix INTEGER, PRIMARY KEY (day, start_unix));
        CREATE TABLE IF NOT EXISTS activity_settings (
            id INTEGER PRIMARY KEY CHECK (id=1), week_goal INTEGER, tg_notify INTEGER DEFAULT 1,
            updated_unix INTEGER);
        CREATE TABLE IF NOT EXISTS user_profile (
            id INTEGER PRIMARY KEY CHECK (id=1), age_years INTEGER, height_cm INTEGER,
            weight_kg REAL, sex TEXT, updated_unix INTEGER);
        CREATE TABLE IF NOT EXISTS notify_log (
            kind TEXT, key TEXT, sent_unix INTEGER,
            PRIMARY KEY (kind, key));
        -- утренний разбор: конец сна, когда разбор впервые ушёл, — база для поправки
        CREATE TABLE IF NOT EXISTS notify_night (
            night TEXT PRIMARY KEY, end_unix INTEGER, created_unix INTEGER);
        -- лента событий приложения (GET /ingest/alerts?since=): ru.alerts
        CREATE TABLE IF NOT EXISTS app_alerts (
            id INTEGER PRIMARY KEY, kind TEXT, key TEXT, title TEXT, text TEXT,
            created_unix INTEGER, msg TEXT, UNIQUE (kind, key));
        -- история из выгрузки Oura (ru.import_oura), только чтение для отчётов
        CREATE TABLE IF NOT EXISTS hist_night (
            night TEXT PRIMARY KEY, start_unix INTEGER, end_unix INTEGER,
            total_min REAL, deep_min REAL, rem_min REAL, light_min REAL, awake_min REAL,
            efficiency REAL, latency_min REAL, hr_min REAL, hr_avg REAL, hrv_avg REAL,
            breath_avg REAL, sleep_score INTEGER, readiness INTEGER, temp_dev REAL,
            phases_5min TEXT, hr_5min TEXT, wakes TEXT);
        CREATE TABLE IF NOT EXISTS hist_day (
            day TEXT PRIMARY KEY, steps INTEGER, activity_score INTEGER,
            stress_high_min REAL, recovery_high_min REAL, day_summary TEXT);
        CREATE TABLE IF NOT EXISTS hist_tag (
            id TEXT PRIMARY KEY, day TEXT, ts INTEGER, tags TEXT, text TEXT);
        CREATE TABLE IF NOT EXISTS hist_workout (
            id TEXT PRIMARY KEY, day TEXT, activity TEXT, intensity TEXT,
            start_unix INTEGER, end_unix INTEGER, calories REAL, source TEXT);
        CREATE TABLE IF NOT EXISTS hist_hr (
            t INTEGER PRIMARY KEY, bpm INTEGER, source TEXT);
        CREATE TABLE IF NOT EXISTS hist_stress (
            t INTEGER PRIMARY KEY, stress REAL, recovery REAL);
        CREATE TABLE IF NOT EXISTS stress_calib (
            i INTEGER PRIMARY KEY, x REAL, y REAL);
        CREATE TABLE IF NOT EXISTS stress_calib_meta (json TEXT);
        CREATE TABLE IF NOT EXISTS body (
            day TEXT, kind TEXT, value REAL, source TEXT, updated_unix INTEGER,
            PRIMARY KEY (day, kind));
        CREATE TABLE IF NOT EXISTS food_plan (
            id INTEGER PRIMARY KEY CHECK (id = 1), start_day TEXT, start_kg REAL, goal_kg REAL,
            goal_day TEXT, treats_week INTEGER, updated_unix INTEGER);
        CREATE TABLE IF NOT EXISTS food_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT, if_text TEXT, then_text TEXT, sort INTEGER,
            active INTEGER DEFAULT 1, updated_unix INTEGER);
        CREATE TABLE IF NOT EXISTS food_marks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, at_unix INTEGER, kind TEXT,
            what TEXT, source TEXT);
        CREATE INDEX IF NOT EXISTS food_marks_day ON food_marks (day);
        CREATE TABLE IF NOT EXISTS streak (day TEXT PRIMARY KEY, kind TEXT, at_unix INTEGER);
        CREATE TABLE IF NOT EXISTS food_settings (key TEXT PRIMARY KEY, value TEXT);
    """)
