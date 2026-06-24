#!/bin/bash
cd "$(dirname "$0")"
if [ -d .venv ]; then
  source .venv/bin/activate
fi
cd scripts
echo ""
echo "  Strategy Canvas Arena"
echo "  ─────────────────────"
echo "  Students  → http://localhost:8080"
echo "  Presenter → http://localhost:8080/presenter (share this screen for recording)"
echo "  Admin     → http://localhost:8080/admin (password: set ADMIN_PASSWORD in env, default 'arena')"
echo ""
uvicorn server:app --reload --port 8080
