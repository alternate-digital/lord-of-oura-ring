#!/usr/bin/env bash
# Пересчёт ночей paindespik в контейнере oura-web (cron: */10 2-8 * * * и */30 9-20 * * * UTC).
# Пока в /data/oura.db нет таблицы events (телефон ещё ничего не прислал) — выход 0.
# Уведомления сессии сюда не входят: их доставляет bin/oura-notify каждые 5 мин.
set -u
CONTAINER="${OURA_CONTAINER:-oura-web}"
LOG="${OURA_DERIVE_LOG:-$HOME/.local/state/oura-derive.log}"
# Тот же файл, что /data/derive.lock в контейнере: POST /ingest/refresh (ru.app_today) не пересчитывает одновременно с cron.
LOCK="${OURA_DERIVE_LOCK:-$(cd "$(dirname "$0")/.." && pwd)/data/derive.lock}"
mkdir -p "$(dirname "$LOG")"
# Пустой приём (0 событий) создаёт oura.db только с push_telemetry — derive тогда падает.
HAS_EVENTS='import os,sqlite3,sys
p="/data/oura.db"
ok=os.path.exists(p) and sqlite3.connect(f"file:{p}?mode=ro",uri=True).execute("select 1 from sqlite_master where name=\"events\"").fetchone()
sys.exit(0 if ok else 1)'

exec 9>"$LOCK"
flock -n 9 || exit 0

rc=0
{
  echo "=== $(date -u '+%F %T') UTC derive ==="
  if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" != "true" ]; then
    rc=1
    echo "контейнер $CONTAINER не запущен"
  elif ! docker exec "$CONTAINER" python -c "$HAS_EVENTS"; then
    echo "в /data/oura.db ещё нет событий — пропуск"
  elif docker exec "$CONTAINER" python derive_night.py --db /data/oura.db --derived /data/derived.db 2>&1 | tail -n 40; [ "${PIPESTATUS[0]}" -eq 0 ]; then
    echo "derive OK"
  else
    rc=1
    echo "derive FAILED"
  fi
} >>"$LOG" 2>&1

# Лог не больше 500 строк.
if [ "$(wc -l <"$LOG")" -gt 500 ]; then
  tail -n 500 "$LOG" >"$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi
exit "$rc"
