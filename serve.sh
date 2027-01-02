#!/bin/sh
# Starts the server in a container. A mounted disk may belong to root, so its owner is set first, then root is dropped.
# One process on purpose: reports in progress and the visitor limits live in its memory.
set -e
run="python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"
if [ "$(id -u)" = 0 ]; then
  chown -R player data logs reports
  exec setpriv --reuid=player --regid=player --init-groups $run
fi
exec $run
