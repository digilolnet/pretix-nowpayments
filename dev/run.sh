#!/bin/sh
# Runs pretix with the plugin straight from the current Python environment
# (no containers): SQLite database, Django dev server, no e-mail delivery
# (pretix logs a connection error per mail). Data lives in dev/.data/ (delete it to start from scratch).
#
#   pip install -e ".[dev]"
#   dev/run.sh            # http://localhost:8346
#   dev/run.sh --tunnel   # public https://<random>.trycloudflare.com URL
#
# NOWPayments can only deliver IPN callbacks to a public URL, so use
# --tunnel (needs cloudflared) for end-to-end tests with a real account.
# Login: admin@localhost / admin. Seed a test event with:
#
#   dev/run.sh shell < dev/seed.py
set -eu
cd "$(dirname "$0")/.."
PORT="${PORT:-8346}"
PYTHON="${PYTHON:-$( [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3 )}"

export PRETIX_PRETIX_DATADIR="$PWD/dev/.data"
export PRETIX_PRETIX_INSTANCE_NAME="NOWPayments Dev"
export PRETIX_PRETIX_CURRENCY=EUR
export PRETIX_PRETIX_TRUST_X_FORWARDED_FOR=on
export PRETIX_PRETIX_TRUST_X_FORWARDED_PROTO=on
# pretix defaults DEBUG to true under runserver, which expects a vite dev
# server for the frontend; serve the prebuilt static files instead
export PRETIX_DJANGO_DEBUG=false
export PRETIX_MAIL_FROM=pretix@localhost
mkdir -p "$PRETIX_PRETIX_DATADIR"
URL_FILE="$PRETIX_PRETIX_DATADIR/public_url"

if [ "${1:-}" != "--tunnel" ] && [ $# -gt 0 ]; then
    # any other pretix management command, against the same instance
    [ -f "$URL_FILE" ] && PRETIX_PRETIX_URL="$(cat "$URL_FILE")" && export PRETIX_PRETIX_URL
    exec "$PYTHON" -m pretix "$@"
fi

TUNNEL_PID=""
cleanup() {
    [ -n "$TUNNEL_PID" ] && kill "$TUNNEL_PID" 2>/dev/null
    rm -f "$URL_FILE"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

URL="http://localhost:$PORT"
if [ "${1:-}" = "--tunnel" ]; then
    LOG="$PRETIX_PRETIX_DATADIR/cloudflared.log"
    cloudflared tunnel --url "http://localhost:$PORT" --no-autoupdate >"$LOG" 2>&1 &
    TUNNEL_PID=$!
    URL=""
    for _ in $(seq 1 30); do
        URL="$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$LOG" | head -1 || true)"
        [ -n "$URL" ] && break
        sleep 1
    done
    [ -n "$URL" ] || { echo "cloudflared did not report a URL, see $LOG" >&2; exit 1; }
fi
export PRETIX_PRETIX_URL="$URL"
echo "$URL" > "$URL_FILE"

"$PYTHON" -m pretix migrate --noinput | tail -1
# the staticfiles manifest must include the plugin's assets
"$PYTHON" -m pretix collectstatic --noinput | tail -1

echo
echo "pretix is at $URL/control/ (admin@localhost / admin)"
echo
"$PYTHON" -m pretix runserver "127.0.0.1:$PORT" --insecure --noreload
