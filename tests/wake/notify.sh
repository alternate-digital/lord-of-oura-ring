#!/bin/bash
# Tests for bin/oura-notify with stub commands (no tmux, no container).
#   bash tests/wake/notify.sh
HERE=$(cd "$(dirname "$0")" && pwd)
CMD=$HERE/../../bin/oura-notify
W=$(mktemp -d)
FAIL=0; PASS=0
cat >"$W/pending" <<'J'
#!/bin/sh
cat "$(dirname "$0")/pending.json"
J
cat >"$W/sent" <<'J'
#!/bin/sh
echo "$*" >>"$(dirname "$0")/sent.log"
J
cat >"$W/sink" <<'J'
#!/bin/sh
cat >"$(dirname "$0")/got"
echo "$OURA_EVENT_KIND $OURA_EVENT_KEY" >"$(dirname "$0")/env"
J
cat >"$W/sink_fail" <<'J'
#!/bin/sh
cat >"$(dirname "$0")/got"
exit 1
J
chmod +x "$W"/pending "$W"/sent "$W"/sink "$W"/sink_fail
export OURA_NOTIFY_PENDING_CMD=$W/pending OURA_NOTIFY_SENT_CMD=$W/sent \
       OURA_NOTIFY_LOG=$W/log OURA_NOTIFY_LOCK=$W/lock
ok()  { PASS=$((PASS+1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL $1"; echo "       got: $(cat "$W/got" 2>/dev/null) sent: $(cat "$W/sent.log" 2>/dev/null)"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
reset() { rm -f "$W/got" "$W/env" "$W/sent.log"; }

ITEMS='[{"kind":"night","key":"2026-12-08","text":"[oura] night 08.12 ready"},{"kind":"steps","key":"2026-12-08","text":"[oura] steps"}]'
echo "$ITEMS" >"$W/pending.json"

echo "1. test_sink_ok_marks_sent"
reset
OURA_NOTIFY_CMD=$W/sink "$CMD"; rc=$?
check "exit 0" '[ $rc = 0 ]'
check "sink got the first event text on stdin" '[ "$(cat "$W/got")" = "[oura] night 08.12 ready" ]'
check "sink got kind/key in env" '[ "$(cat "$W/env")" = "night 2026-12-08" ]'
check "marked sent night 2026-12-08" '[ "$(cat "$W/sent.log")" = "night 2026-12-08" ]'

echo "2. test_sink_fail_keeps_pending"
reset
OURA_NOTIFY_CMD=$W/sink_fail "$CMD"; rc=$?
check "exit 0" '[ $rc = 0 ]'
check "sink was called" '[ -e "$W/got" ]'
check "not marked sent" '[ ! -e "$W/sent.log" ]'

echo "3. test_no_cmd_does_nothing"
reset
env -u OURA_NOTIFY_CMD "$CMD"; rc=$?
check "exit 0, nothing called, nothing sent" '[ $rc = 0 ] && [ ! -e "$W/got" ] && [ ! -e "$W/sent.log" ]'

echo "4. test_empty_and_bad_json"
reset; echo '[]' >"$W/pending.json"
OURA_NOTIFY_CMD=$W/sink "$CMD"; rc=$?
check "empty list — sink not called" '[ $rc = 0 ] && [ ! -e "$W/got" ]'
echo 'not json' >"$W/pending.json"
OURA_NOTIFY_CMD=$W/sink "$CMD"; rc=$?
check "bad JSON — exit 0, sink not called" '[ $rc = 0 ] && [ ! -e "$W/got" ]'

echo "5. test_control_chars_stripped"
reset
printf '%s' '[{"kind":"diary_note","key":"k","text":"[oura] diary: a\u001b[2Jb\nc"}]' >"$W/pending.json"
OURA_NOTIFY_CMD=$W/sink "$CMD"
check "no ESC/newline reaches the sink" '[ "$(cat "$W/got")" = "[oura] diary: a[2Jbc" ]'

echo "6. test_telegram_example"
TG=$HERE/../../examples/notify/telegram.sh
mkdir -p "$W/fakebin"
cat >"$W/fakebin/curl" <<'J'
#!/bin/sh
d=$(dirname "$0")/..
printf '%s\n' "$@" >"$d/curl.args"
cat >"$d/curl.stdin"
exit "${FAKE_CURL_RC:-0}"
J
chmod +x "$W/fakebin/curl"
rm -f "$W/curl.args"
printf '%s' '[oura] x' | env -u TELEGRAM_BOT_TOKEN -u TELEGRAM_CHAT_ID PATH="$W/fakebin:$PATH" "$TG"; rc=$?
check "no token/chat — exit 1, curl not called" '[ $rc = 1 ] && [ ! -e "$W/curl.args" ]'
printf '%s' '[oura] night ready' | TELEGRAM_BOT_TOKEN=123:SECRETTOKEN TELEGRAM_CHAT_ID=42 PATH="$W/fakebin:$PATH" "$TG"; rc=$?
check "exit 0" '[ $rc = 0 ]'
check "token is not in curl argv" '! grep -q SECRETTOKEN "$W/curl.args"'
check "token goes via curl config on stdin" 'grep -q "bot123:SECRETTOKEN/sendMessage" "$W/curl.stdin"'
check "chat_id and text sent as form strings" 'grep -qx "chat_id=42" "$W/curl.args" && grep -qx "text=\[oura\] night ready" "$W/curl.args"'
printf '%s' '[oura] x' | FAKE_CURL_RC=22 TELEGRAM_BOT_TOKEN=1:T TELEGRAM_CHAT_ID=42 PATH="$W/fakebin:$PATH" "$TG"; rc=$?
check "curl failure — non-zero exit" '[ $rc != 0 ]'

rm -rf "$W"
echo "result: $PASS ok, $FAIL FAIL"
[ $FAIL = 0 ]
