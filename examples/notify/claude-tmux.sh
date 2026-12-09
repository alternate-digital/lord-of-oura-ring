#!/usr/bin/env bash
# OURA_NOTIFY_CMD example: type the event into an interactive Claude Code session
# running in tmux, but only when its window is idle.
#   OURA_NOTIFY_CMD=/path/to/examples/notify/claude-tmux.sh OURA_TMUX_SESSION=claude bin/oura-notify
# stdin: one line, must start with "[oura] " (anything else is refused — this is a
# terminal, not a chat). Exit 0 — typed + Enter; 1 — not now (no session, window busy,
# someone is typing, another injector holds the lock) or refused text.
# Settings: OURA_TMUX_SESSION (default claude), OURA_TMUX_WAIT seconds to wait for an
# idle window (default 60), OURA_INJECT_LOCK — shared lock for every script that types
# into the same window (default ~/.local/state/oura/inject.lock).
set -u
S=${OURA_TMUX_SESSION:-claude}
WAIT=${OURA_TMUX_WAIT:-60}
INJECT_LOCK=${OURA_INJECT_LOCK:-$HOME/.local/state/oura/inject.lock}
NBSP=$'\xc2\xa0'  # Claude Code prints a no-break space after ❯ — keep these bytes
ESC=$'\e'

text=$(head -c 4000 | tr -d '\000-\037\177')
case $text in "[oura] "*) ;; *) exit 1 ;; esac
tmux has-session -t "$S" 2>/dev/null || exit 1
mkdir -p "$(dirname "$INJECT_LOCK")"

# Idle window: no "esc to interrupt", the ❯ input line is empty (grey placeholder
# does not count) and framed by ─ lines above and below (not a dialog).
idle_now() {
  local raw p last n field
  raw=$(tmux capture-pane -p -e -t "$S" 2>/dev/null) || return 1
  p=$(sed "s/$ESC\[[0-9;:]*[A-Za-z]//g" <<<"$raw")
  grep -qi 'esc to interrupt' <<<"$p" && return 1
  last=$(grep -n '^❯' <<<"$p" | tail -1)
  [ -n "$last" ] || return 1
  n=${last%%:*}
  field=$(sed -n "${n}p" <<<"$raw" \
    | sed -e "s/$ESC\[\(2\|90\|7\|38;5;2[45][0-9]\)m[^$ESC]*//g" \
          -e "s/$ESC\[[0-9;:]*[A-Za-z]//g; s/^❯//; s/[ $NBSP]//g")
  [ -z "$field" ] || return 1
  [ "$n" -gt 1 ] || return 1
  [ "$(sed -n "$((n-1))p;$((n+1))p" <<<"$p" | grep -c '^─')" = 2 ]
}
wait_idle() {  # wait_idle <sec>: two "idle" checks in a row, 1 s apart
  local end=$(( $(date +%s) + $1 )) hits=0
  while [ "$(date +%s)" -lt "$end" ]; do
    if idle_now; then hits=$((hits+1)); [ $hits -ge 2 ] && return 0; else hits=0; fi
    sleep 1
  done
  return 1
}

exec 8>"$INJECT_LOCK"
flock -w "$WAIT" 8 || exit 1
wait_idle "$WAIT" || exit 1
tmux send-keys -t "$S" -l "$text"
sleep 0.5
tmux send-keys -t "$S" Enter
exit 0
