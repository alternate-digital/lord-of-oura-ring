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
        CREATE TABLE IF NOT EXISTS notify_log (
            kind TEXT, key TEXT, sent_unix INTEGER,
            PRIMARY KEY (kind, key));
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
    """)
