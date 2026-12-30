#!/bin/bash
# Тесты bin/oura-voice без контейнера: OURA_VOICE_CMD — заглушка вместо docker exec.
#   bash tests/test_oura_voice.sh
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=$HERE/../bin/oura-voice
PATH=$HOME/.local/bin:$PATH
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
fail=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: ждали «$3», получили «$2»"; fail=1; fi; }

ffmpeg -loglevel error -f lavfi -i anullsrc=r=24000:cl=mono -t 2 -c:a libmp3lame -b:a 32k "$T/a.mp3" || { echo "FAIL ffmpeg"; exit 1; }

"$CMD" >/dev/null 2>&1; check "без аргументов → 2" $? 2
"$CMD" morning 2026-12-08 "$T/a.mp3" >/dev/null 2>&1; check "неверный вид → 2" $? 2
"$CMD" night 08.12.2026 "$T/a.mp3" >/dev/null 2>&1; check "неверная дата → 2" $? 2
"$CMD" night 2026-12-08 "$T/nope.mp3" >/dev/null 2>&1; check "нет файла → 2" $? 2

export OURA_VOICE_CMD="cat >'$T/got.mp3'; printf '%s\n' \"\$@\" >'$T/args'; echo 7"
out=$("$CMD" steps 2026-12-08 "$T/a.mp3"); rc=$?
check "заглушка: код" $rc 0
check "заглушка: печатает id" "$out" 7
check "MP3 дошёл в stdin" "$(cmp -s "$T/a.mp3" "$T/got.mp3" && echo same)" same
check "вид" "$(sed -n 1p "$T/args")" steps
check "день" "$(sed -n 2p "$T/args")" 2026-12-08
dur=$(sed -n 3p "$T/args")
check "длительность числом ≈ 2 с" "$(python3 -I -c 'import sys; d=float(sys.argv[1]); print("ok" if 1.5 <= d <= 2.5 else d)' "$dur" 2>&1)" ok

export OURA_VOICE_CMD="cat >/dev/null; printf '%s\n' \"\$@\" >'$T/args2'; echo 8"
out=$("$CMD" food 2026-12-10 "$T/a.mp3")
check "вид food: код" $? 0
check "вид food: печатает id" "$out" 8
check "вид food дошёл до публикации" "$(sed -n 1p "$T/args2")" food
check "день food" "$(sed -n 2p "$T/args2")" 2026-12-10

export OURA_VOICE_CMD="cat >/dev/null; echo плохо >&2; exit 2"
"$CMD" night 2026-12-08 "$T/a.mp3" >/dev/null 2>&1; check "ошибка публикации → код команды" $? 2

printf 'not mp3' >"$T/bad.mp3"
"$CMD" night 2026-12-08 "$T/bad.mp3" >/dev/null 2>&1; check "не MP3 (ffprobe) → 2" $? 2

[ $fail = 0 ] && echo "PASS" || { echo "FAILED"; exit 1; }
