#!/bin/sh
set -eu

METRICS_ADDR="${TUNNEL_METRICS_CHECK_ADDR:-127.0.0.1:20241}"
START_PERIOD="${WATCHDOG_START_PERIOD:-20}"
INTERVAL="${WATCHDOG_INTERVAL:-15}"
RETRIES="${WATCHDOG_RETRIES:-3}"

CF_PID=""
SLEEP_PID=""

cleanup() {
  if [ -n "$SLEEP_PID" ]; then
    kill "$SLEEP_PID" 2>/dev/null || true
  fi
  if [ -n "$CF_PID" ]; then
    kill -TERM "$CF_PID" 2>/dev/null || true
    wait "$CF_PID" 2>/dev/null || true
  fi
  exit 0
}

trap cleanup TERM INT

cloudflared "$@" &
CF_PID=$!

# Interruptible sleep so SIGTERM/SIGINT exits immediately.
wait_seconds() {
  sleep "$1" &
  SLEEP_PID=$!
  wait "$SLEEP_PID" 2>/dev/null || true
  SLEEP_PID=""
}

# Startup grace period (exit early if cloudflared crashes immediately).
elapsed=0
while [ "$elapsed" -lt "$START_PERIOD" ]; do
  if ! kill -0 "$CF_PID" 2>/dev/null; then
    wait "$CF_PID"
    exit $?
  fi
  wait_seconds 2
  elapsed=$((elapsed + 2))
done

failures=0
while kill -0 "$CF_PID" 2>/dev/null; do
  if cloudflared tunnel --metrics "$METRICS_ADDR" ready >/dev/null 2>&1; then
    if [ "$failures" -gt 0 ]; then
      echo "[watchdog] tunnel recovered (ready)" >&2
    fi
    failures=0
  else
    failures=$((failures + 1))
    echo "[watchdog] tunnel /ready check failed (${failures}/${RETRIES})" >&2
    if [ "$failures" -ge "$RETRIES" ]; then
      echo "[watchdog] tunnel failed ${RETRIES} consecutive checks; exiting for Docker restart" >&2
      kill -TERM "$CF_PID" 2>/dev/null || true
      wait_seconds 5
      kill -KILL "$CF_PID" 2>/dev/null || true
      wait "$CF_PID" 2>/dev/null || true
      exit 1
    fi
  fi
  wait_seconds "$INTERVAL"
done

wait "$CF_PID"
exit $?
