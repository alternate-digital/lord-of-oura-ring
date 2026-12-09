#!/bin/bash
# Тесты bin/oura-say на поддельном сокете демона (tests/talk-say/fake.py).
#   bash tests/talk-say/run.sh
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$HERE/../..
CMD=$ROOT/bin/oura-say
W=$(mktemp -d)
FAIL=0; PASS=0
export OURA_TALK_SOCK=$W/talkd.sock
ok()   { PASS=$((PASS+1)); echo "  ok   $1"; }
bad()  { FAIL=$((FAIL+1)); echo "  FAIL $1"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

python3 -I "$HERE/fake.py" "$OURA_TALK_SOCK" "$W" & FAKE=$!
trap 'kill $FAKE 2>/dev/null; rm -rf "$W"' EXIT
for _ in $(seq 50); do [ -e "$W/ready" ] && break; sleep 0.1; done

echo "1. test_said_returns_0"
echo 0 >"$W/code"; rm -f "$W/got"
"$CMD" "Привет, слышу тебя."; rc=$?
check "код 0" '[ $rc = 0 ]'
check "текст дошёл" '[ "$(cat "$W/got")" = "Привет, слышу тебя." ]'

echo "2. test_args_joined_and_stdin"
rm -f "$W/got"; "$CMD" Два слова; check "аргументы через пробел" '[ "$(cat "$W/got")" = "Два слова" ]'
rm -f "$W/got"; printf 'Из стандартного\nввода.\n' | "$CMD"; rc=$?
check "stdin: код 0" '[ $rc = 0 ]'
check "stdin: текст" '[ "$(cat "$W/got")" = "$(printf "Из стандартного\nввода.")" ]'

echo "3. test_daemon_codes_pass_through"
echo 3 >"$W/code"; "$CMD" "есть цифры"; rc=$?; check "код 3 от демона" '[ $rc = 3 ]'
echo 4 >"$W/code"; "$CMD" "закрыт"; rc=$?; check "код 4 от демона" '[ $rc = 4 ]'

echo "4. test_empty_is_2_without_connect"
rm -f "$W/got"
"$CMD" ""; rc=$?; check "пустой аргумент — 2" '[ $rc = 2 ]'
"$CMD" </dev/null; rc=$?; check "пустой stdin — 2" '[ $rc = 2 ]'
printf '  \n' | "$CMD"; rc=$?; check "пробелы — 2" '[ $rc = 2 ]'
check "демону ничего не ушло" '[ ! -e "$W/got" ]'

echo "5. test_no_daemon_is_4"
OURA_TALK_SOCK=$W/nope.sock "$CMD" "кто тут"; rc=$?; check "нет сокета — 4" '[ $rc = 4 ]'
: >"$W/stale.sock"; OURA_TALK_SOCK=$W/stale.sock "$CMD" "кто тут"; rc=$?; check "мёртвый файл — 4" '[ $rc = 4 ]'

echo "6. test_talkd_imports_under_isolated_python"
( cd / && "$HOME/projects/GigaAM/.venv/bin/python" -I -c "
import importlib.util as u
s = u.spec_from_file_location('talkd', '$ROOT/talk/talkd.py'); m = u.module_from_spec(s); s.loader.exec_module(m)
" ) 2>"$W/imp"; rc=$?
check "talkd.py грузится под -I (как в службе)" '[ $rc = 0 ]' || tail -1 "$W/imp"

echo "итог: $PASS ok, $FAIL FAIL"
[ $FAIL = 0 ]
