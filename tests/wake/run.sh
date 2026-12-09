#!/bin/bash
# Tests for examples/notify/claude-tmux.sh on a fake Claude Code window (fake-tui.sh)
# in a separate tmux session; no real session or container is touched.
#   bash tests/wake/run.sh
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=$HERE/../../examples/notify/claude-tmux.sh
S=waketest-$$
W=$(mktemp -d)
FAIL=0; PASS=0
export OURA_TMUX_SESSION=$S OURA_TMUX_WAIT=4 OURA_INJECT_LOCK=$W/inject.lock

start() {  # start <state>
  tmux kill-session -t "$S" 2>/dev/null
  rm -f "$W"/rec "$W"/last; : >"$W/rec"
  echo "$1" >"$W/state"
  tmux new-session -d -s "$S" -x 80 -y 24 "bash $HERE/fake-tui.sh $W"
  sleep 1
}
ok()   { PASS=$((PASS+1)); echo "  ok   $1"; }
bad()  { FAIL=$((FAIL+1)); echo "  FAIL $1"; echo "       rc=$rc rec: $(tr '\n' '|' <"$W/rec" 2>/dev/null)"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
TEXT='[oura] night 08.12 ready'

echo "1. test_types_when_idle"
start idle
printf '%s' "$TEXT" | "$CMD"; rc=$?; sleep 1
check "exit 0" '[ $rc = 0 ]'
check "text typed exactly" '[ "$(cat "$W/rec")" = "$TEXT" ]'

echo "2. test_busy_window_exit_1"
start busy
printf '%s' "$TEXT" | "$CMD"; rc=$?; sleep 1
check "exit 1, nothing typed" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'
start typed
printf '%s' "$TEXT" | "$CMD"; rc=$?; sleep 1
check "someone else's text in the field — exit 1, nothing typed" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'

echo "3. test_no_session"
tmux kill-session -t "$S" 2>/dev/null
printf '%s' "$TEXT" | "$CMD"; rc=$?
check "exit 1" '[ $rc = 1 ]'

echo "4. test_rejects_empty_and_foreign_text"
start idle
printf '' | "$CMD"; rc=$?; sleep 1
check "empty — exit 1, nothing typed" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'
printf '%s' 'rm -rf ~' | "$CMD"; rc=$?; sleep 1
check "not [oura] — exit 1, nothing typed" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'

echo "5. test_shares_inject_lock"
start idle
flock "$W/inject.lock" sleep 6 &
sleep 0.2
printf '%s' "$TEXT" | "$CMD"; rc=$?; sleep 1
check "inject lock busy — exit 1, nothing typed" '[ $rc = 1 ] && [ ! -s "$W/rec" ]'
wait
printf '%s' "$TEXT" | "$CMD"; rc=$?; sleep 1
check "lock free — typed" '[ $rc = 0 ] && [ "$(cat "$W/rec")" = "$TEXT" ]'

tmux kill-session -t "$S" 2>/dev/null
rm -rf "$W"
echo "result: $PASS ok, $FAIL FAIL"
[ $FAIL = 0 ]
