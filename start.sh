#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"

# Serialize overlapping starts, without holding the lock in the server.
exec 9>"${TMPDIR:-/tmp}/cutvion-$UID.lock"
flock -w 120 9
ready() {
  curl --noproxy '*' -fs --max-time 2 http://127.0.0.1:8501/health | grep -q '"transfers"'
}
if ready; then
  echo 'Cutvion already running on port 8501'
  exit 0
fi

test -x .venv/bin/uvicorn || bash install.sh
nohup setsid .venv/bin/uvicorn app:app --no-access-log --host 0.0.0.0 --port 8501 \
  9>&- </dev/null >>/tmp/cutvion.log 2>&1 &
pid=$!
for ((i=0; i<60; i++)); do
  if ready; then
    echo 'Cutvion ready on port 8501'
    exit 0
  fi
  kill -0 "$pid" 2>/dev/null || break
  sleep 1
done
echo 'Cutvion failed to start. Check /tmp/cutvion.log' >&2
exit 1
