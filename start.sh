set -eu
test -x .venv/bin/uvicorn || bash install.sh
nohup .venv/bin/uvicorn app:app --no-access-log --host 0.0.0.0 --port 8501 > /tmp/cutvion.log 2>&1 < /dev/null &
