#!/bin/sh
set -eu
# Both services may start together; migrations serialize via the database lock.
if [ "${DATABASE_BACKEND:-postgres}" = postgres ]; then
  python -m pilot.migrate
fi
case "${1:-web}" in
  web) exec uvicorn pilot.api:app --host 0.0.0.0 --port "${PORT:-10000}" --no-access-log --limit-concurrency 16 ;;
  worker) exec python -m pilot.worker ;;
  *) echo 'Expected web or worker' >&2; exit 2 ;;
esac
