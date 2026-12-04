#!/bin/bash
# Starts AGNG Posting on this Mac if it isn't already running, then opens it in the browser.
APP="$(cd "$(dirname "$0")/.." && pwd)"
PORT=$(/usr/bin/python3 -c "import json;c=json.load(open('$APP/config/hosts.json'));print(c['hosts'][open('$APP/config/HOST').read().strip()]['port'])")
if ! /usr/bin/curl -sf "http://127.0.0.1:$PORT/api/docs" >/dev/null 2>&1; then
  cd "$APP" && nohup /usr/bin/python3 app.py >> "$APP/state/server.log" 2>&1 &
  for i in 1 2 3 4 5 6 7 8 9 10; do sleep 1; /usr/bin/curl -sf "http://127.0.0.1:$PORT/api/docs" >/dev/null 2>&1 && break; done
fi
[ "${1:-}" = "--no-open" ] || /usr/bin/open "http://127.0.0.1:$PORT/"
