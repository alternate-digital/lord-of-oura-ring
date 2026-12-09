#!/bin/bash
# Тесты bin/oura-talk-inject на поддельном окне Claude (tests/wake/fake-tui.sh)
# в отдельном tmux-сеансе; сеанс claude-tg не трогается.
#   bash tests/talk-inject/run.sh
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=$HERE/../../bin/oura-talk-inject
TUI=$HERE/../wake/fake-tui.sh
S=talktest-$$
W=$(mktemp -d)
FAIL=0; PASS=0
export OURA_TALK_SESSION=$S OURA_TALK_WAIT=3 OURA_INJECT_LOCK=$W/inject.lock

start() {  # start <state>
  tmux kill-session -t "$S" 2>/dev/null
  rm -f "$W"/rec "$W"/last; : >"$W/rec"
  echo "$1" >"$W/state"
  tmux new-session -d -s "$S" -x 80 -y 24 "bash $TUI $W"
  sleep 1
}
ok()   { PASS=$((PASS+1)); echo "  ok   $1"; }
bad()  { FAIL=$((FAIL+1)); echo "  FAIL $1"; echo "       rec: $(tr '\n' '|' <"$W/rec" 2>/dev/null)"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

echo "1. test_inserts_when_idle"
start idle
"$CMD" "привет, как дела"; rc=$?; sleep 1
check "код 0" '[ $rc = 0 ]'
check "введено с префиксом" '[ "$(cat "$W/rec")" = "[голос] привет, как дела" ]'

echo "2. test_busy_window_times_out"
start busy
t0=$(date +%s); "$CMD" "занято"; rc=$?; t1=$(date +%s); sleep 1
check "код 1" '[ $rc = 1 ]'
check "ждал ~3 с" '[ $((t1-t0)) -ge 3 ] && [ $((t1-t0)) -le 5 ]'
check "ничего не введено" '[ ! -s "$W/rec" ]'
start typed
"$CMD" "поверх"; rc=$?; sleep 1
check "чужой текст в поле — код 1, не введено" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'

echo "3. test_window_frees_later"
start busy
( sleep 2; echo idle >"$W/state" ) &
OURA_TALK_WAIT=8 "$CMD" "дождалась"; rc=$?; sleep 1
check "код 0" '[ $rc = 0 ]'
check "введено" '[ "$(cat "$W/rec")" = "[голос] дождалась" ]'

echo "4. test_control_chars_cleaned"
start idle
"$CMD" $'первая\nвторая\e[31m\tтретья'; rc=$?; sleep 1
check "код 0" '[ $rc = 0 ]'
check "одна строка без управляющих" '[ "$(cat "$W/rec")" = "[голос] первая вторая[31m третья" ]'

echo "5. test_empty_and_no_session"
start idle
"$CMD" $'  \n\e '; rc=$?; sleep 1
check "пусто — код 2, не введено" '[ $rc = 2 ] && [ ! -s "$W/rec" ]'
tmux kill-session -t "$S" 2>/dev/null
"$CMD" "никого"; rc=$?
check "нет сеанса — код 2" '[ $rc = 2 ]'

echo "6. test_waits_for_lock"
start idle
flock "$W/inject.lock" sleep 2 &
sleep 0.2
t0=$(date +%s); OURA_TALK_WAIT=8 "$CMD" "после замка"; rc=$?; t1=$(date +%s); sleep 1
check "код 0" '[ $rc = 0 ]'
check "ждал замок ≥ 1 с" '[ $((t1-t0)) -ge 1 ]'
check "введено" '[ "$(cat "$W/rec")" = "[голос] после замка" ]'

echo "7. test_wait_mode_only_waits"
start busy
( sleep 2; echo idle >"$W/state" ) &
t0=$(date +%s); OURA_TALK_WAIT=8 "$CMD" --wait; rc=$?; t1=$(date +%s); sleep 1
check "код 0 после освобождения" '[ $rc = 0 ] && [ $((t1-t0)) -ge 2 ]'
check "ничего не введено" '[ ! -s "$W/rec" ]'
start busy
"$CMD" --wait; rc=$?
check "занято до срока — код 1" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'
tmux kill-session -t "$S" 2>/dev/null
"$CMD" --wait; rc=$?
check "нет сеанса — код 2" '[ $rc = 2 ]'

tmux kill-session -t "$S" 2>/dev/null
wait
rm -rf "$W"
echo "итог: $PASS ok, $FAIL FAIL"
[ $FAIL = 0 ]
