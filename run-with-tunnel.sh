#!/bin/bash
cd "$(dirname "$0")"
if [ -d .venv ]; then
  source .venv/bin/activate
fi
cd scripts

echo ""
echo "  Strategy Canvas Arena (with Cloudflare tunnel)"
echo "  ──────────────────────────────────────────────"
echo "  Starting server..."
echo ""

# Start uvicorn in background
uvicorn server:app --reload --port 8080 &
UVICORN_PID=$!
sleep 3

# Start tunnel and capture URL (run in foreground so URL is visible)
echo "  Starting tunnel (your shareable URL will appear below)..."
echo ""
cloudflared tunnel --url http://localhost:8080

# If cloudflared exits, clean up
kill $UVICORN_PID 2>/dev/null
