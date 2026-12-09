#!/bin/bash
# Тесты bin/oura-card: фиктивный JSON → PNG без сети; пустая карточка → код 3. Контейнер не нужен.
#   bash tests/card/run.sh
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=$HERE/../../bin/oura-card
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "ok   $1"; }
no() { echo "FAIL $1"; fail=1; }

# 1. все виды блоков → PNG
out=$(OURA_CARD_JSON_CMD="cat '$HERE/fixture.json'" OURA_CARD_OUT="$T/cards" OURA_CARD_NETLOG="$T/net.json" \
      "$CMD" day 2026-12-08)
rc=$?
[ "$rc" = 0 ] && ok "код 0" || no "код $rc"
[ "$out" = "$T/cards/oura-day-2026-12-08.png" ] && ok "путь $out" || no "путь «$out»"
if [ -f "$out" ]; then
  size=$(stat -c %s "$out")
  [ "$size" -gt 20000 ] && ok "размер $size" || no "размер $size ≤ 20000"
  wh=$(python3 -I -c 'import struct,sys;d=open(sys.argv[1],"rb").read(24);print(*struct.unpack(">II",d[16:24]))' "$out")
  want=$(python3 -I -c 'import json,sys;print(900, json.load(open(sys.argv[1]))["height"])' "$HERE/fixture.json")
  [ "$wh" = "$want" ] && ok "размер картинки $wh" || no "размер картинки $wh, нужно $want"
else
  no "PNG нет"
fi
# 2. ни одного соединения наружу и ни одного запроса страницы (tests/card/netcheck.py)
if [ -s "$T/net.json" ]; then
  urls=$(python3 -I "$HERE/netcheck.py" "$T/net.json" 2>&1) || urls="разбор журнала: $urls"
  [ -z "$urls" ] && ok "сеть: запросов нет" || no "сеть: $urls"
else
  no "нет журнала сети"
fi
# 3. пустая карточка → код 3, PNG нет
OURA_CARD_JSON_CMD="echo '{\"kind\": \"day\", \"title\": \"x\", \"height\": 80, \"blocks\": []}'" \
  OURA_CARD_OUT="$T/empty" "$CMD" day 2026-12-09 >/dev/null
rc=$?
[ "$rc" = 3 ] && ok "пустая: код 3" || no "пустая: код $rc"
[ -z "$(ls "$T/empty" 2>/dev/null)" ] && ok "пустая: PNG нет" || no "пустая: есть файлы"
# 4. неверный вид → код 2
"$CMD" month >/dev/null 2>&1; rc=$?
[ "$rc" = 2 ] && ok "неверный вид: код 2" || no "неверный вид: код $rc"
# 5. график стресса (блок zones) → PNG 900×height
out5=$(OURA_CARD_JSON_CMD="cat '$HERE/fixture-stress.json'" OURA_CARD_OUT="$T/cards" "$CMD" stress 2026-12-07)
rc=$?
[ "$rc" = 0 ] && ok "stress: код 0" || no "stress: код $rc"
if [ -f "$out5" ]; then
  wh=$(python3 -I -c 'import struct,sys;d=open(sys.argv[1],"rb").read(24);print(*struct.unpack(">II",d[16:24]))' "$out5")
  want=$(python3 -I -c 'import json,sys;print(900, json.load(open(sys.argv[1]))["height"])' "$HERE/fixture-stress.json")
  [ "$wh" = "$want" ] && ok "stress: размер $wh" || no "stress: размер $wh, нужно $want"
  size=$(stat -c %s "$out5")
  [ "$size" -gt 15000 ] && ok "stress: файл $size" || no "stress: файл $size ≤ 15000"
else
  no "stress: PNG нет"
fi
[ "${KEEP_PNG_STRESS:-}" ] && [ -f "$out5" ] && cp "$out5" "$KEEP_PNG_STRESS"
[ "${KEEP_PNG:-}" ] && [ -f "$out" ] && cp "$out" "$KEEP_PNG"
exit $fail
