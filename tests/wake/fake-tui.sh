#!/bin/bash
# Поддельное окно Claude Code для тестов oura-wake.sh и oura-talk-inject (tests/wake, tests/talk-inject).
#   fake-tui.sh <каталог>   — состояние в <каталог>/state (busy|idle|dialog|typed|suggest|usage),
#                             всё введённое пишется в <каталог>/rec (Shift+Tab — «<BTab>»).
#   <каталог>/mode — режим (manual|accept|plan|auto, по умолчанию auto); файл stuck — режим не меняется.
D=$1
modeline() {
  case $(cat "$D/mode" 2>/dev/null) in
    manual) echo "  ? for shortcuts" ;;
    accept) echo "  ⏵⏵ accept edits on (shift+tab to cycle)" ;;
    plan)   echo "  ⏸ plan mode on (shift+tab to cycle)" ;;
    *)      echo "  ⏵⏵ auto mode on (shift+tab to cycle)" ;;
  esac
}
cycle() {  # Shift+Tab: manual→accept→plan→auto→manual (если нет файла stuck)
  echo "<BTab>" >>"$D/rec"
  [ -e "$D/stuck" ] && return
  local cur; cur=$(cat "$D/mode" 2>/dev/null)
  case $cur in
    manual) echo accept ;; accept) echo plan ;; plan) echo auto ;; *) echo manual ;;
  esac >"$D/mode"
}
draw() {
  clear
  echo "● предыдущий ответ"
  case $(cat "$D/state") in
    busy)   echo "● Thinking… (3s)"; echo "────"; echo "❯ "; echo "────"; echo "  ⏵⏵ auto mode on · esc to interrupt" ;;
    dialog) echo " Do you want to proceed?"; echo " ❯ 1. Yes"; echo "   2. No"; echo " Esc to cancel" ;;
    typed)  echo "────"; echo "❯ недописанное сообщение"; echo "────"; modeline ;;
    suggest) echo "────"; printf '\033[39m❯\302\240\033[2mДелай 311 паузу\033[0m\n'; echo "────"; modeline ;;
    usage)  echo " Settings:  Status   Config   Usage"; echo ""
            echo " Current session"; echo " ███▌      7% used"; echo " Resets 6pm (UTC)"; echo ""
            echo " Current week (all models)"; echo " ██        4% used"; echo " Resets Oct 15"; echo ""
            echo " Esc to cancel" ;;
    *)      cat "$D/last" 2>/dev/null; echo "────"; printf '❯\302\240\n'; echo "────"; modeline ;;  # как в Claude Code: ❯ + NBSP
  esac
}
stty -echo
while true; do
  draw
  if [ "$(cat "$D/state")" = usage ]; then
    IFS= read -rsn1 -t 0.3 c && [ "$c" = $'\e' ] && { echo ESC >>"$D/rec"; echo idle >"$D/state"; }
    continue
  fi
  IFS= read -rsn1 -t 0.3 c; rc=$?
  [ $rc -gt 128 ] && continue
  if [ "$c" = $'\e' ]; then
    IFS= read -rsn2 -t 0.3 rest
    [ "$rest" = '[Z' ] && cycle
    continue
  fi
  if [ -z "$c" ]; then line=; else IFS= read -r -t 2 rest; line=$c$rest; fi
  echo "$line" >>"$D/rec"
  [ "$(cat "$D/state")" = suggest ] && echo idle >"$D/state"
  case $line in
    /usage) echo usage >"$D/state" ;;
    "/model opus")   echo "  ⎿  Set model to Opus 5.5 and saved as your default" >"$D/last" ;;
    "/model sonnet") echo "  ⎿  Set model to Sonnet 5.5 and saved as your default" >"$D/last" ;;
    /context) { echo "  ⎿  старый ответ: Context Usage ⛁ 1k/1m tokens (99%)"; echo "────"
                echo "❯ /context"; echo "  ⎿   Context Usage"
                for i in $(seq 12); do echo "     ⛶ ⛶ ⛶ ⛶ ⛶"; done
                echo "     ⛀ ⛁ ⛁ ⛶ ⛶   Opus 5.5"; echo "     ⛁ ⛶ ⛶ ⛶ ⛶   329.7k/1m tokens (33%)"
                echo "     ⛶ ⛶ ⛶ ⛶ ⛶   Estimated usage by category"; echo "     ⛶ ⛶ ⛶ ⛝ ⛝   ⛁ Messages: 290k tokens (29%)"
                echo "                 ⛶ Free space: 600k (60%)"; echo ""; echo "  Auto-compact window: 1m tokens"
                echo "  /context all to expand"; } >"$D/last" ;;
    /clear) rm -f "$D/last" ;;
    /compact) echo busy >"$D/state"; (sleep 3; echo idle >"$D/state"; echo "  ⎿  Compacted" >"$D/last") & ;;
  esac
done
