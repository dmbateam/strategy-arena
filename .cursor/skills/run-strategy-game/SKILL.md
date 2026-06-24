---
name: run-strategy-game
description: Starts the Strategy Canvas Arena server and optional shareable tunnel. Use when the user wants to run the game, start the server, get a shareable/custom URL, run the tunnel, set or reset the admin password, or "start it again".
---

# Run Strategy Game

## When to use

Apply this skill when the user asks to:
- Start or run the strategy game (server)
- Get a shareable / custom URL for students (or "running in that custom URL")
- Run the tunnel / Cloudflare / expose the game
- Set or reset the admin password
- "Start it again" or similar

**If the user wants the shareable/custom URL:** Start the server (if not already running), then start the tunnel and **report the `https://….trycloudflare.com` URL** to the user. Option: run server in background, then `cloudflared tunnel --url http://localhost:8080` and capture the URL from the first few lines of output (e.g. grep for trycloudflare.com).

## Start the server (local only)

From the **project root**:

```bash
./run.sh
```

- Students: http://localhost:8080  
- Admin: http://localhost:8080/admin — password **arena** (or `ADMIN_PASSWORD` env)

Leave this terminal open. Stop with Ctrl+C.

## Start server + shareable URL (tunnel)

**Option A — one command**

```bash
./run-with-tunnel.sh
```

Starts the server and Cloudflare Quick Tunnel. The shareable `https://….trycloudflare.com` URL is printed in the terminal. Share that with students; admin adds `/admin` to the same URL.

**Option B — two terminals**

1. Terminal 1: `./run.sh`
2. Terminal 2: `cloudflared tunnel --url http://localhost:8080`  
   Copy the `https://….trycloudflare.com` URL from the output.

**Requires:** `brew install cloudflared` (one-time).

## Admin password / resetting the password

- **Default password:** `arena` (no env set).
- **Set or reset the password:** Set `ADMIN_PASSWORD` when starting the server. The password is only read at startup, so to change it you must restart the server with the new value.

  ```bash
  ADMIN_PASSWORD=yourpassword ./run.sh
  ```

  Or with the tunnel:

  ```bash
  ADMIN_PASSWORD=yourpassword ./run-with-tunnel.sh
  ```

- **If login keeps failing:** Restart the server with an explicit password so you know what the server expects, e.g. `ADMIN_PASSWORD=arena ./run.sh`, then use **arena** on the login form. When using the **tunnel URL** (HTTPS), the cookie must be set with `Secure` (the server does this); after a code fix, restart the server so the new cookie behaviour is active.

## If something fails

- **Port 8080 in use:** `lsof -ti :8080 | xargs kill -9` then run `./run.sh` again.
- **No venv / deps:** From project root, `python3 -m venv .venv`, then `source .venv/bin/activate` and `pip install -r scripts/requirements.txt`. Then `./run.sh` will use the venv automatically.
## Summary

| Goal              | Command                              |
|-------------------|--------------------------------------|
| Run locally       | `./run.sh`                           |
| Run + share URL   | `./run-with-tunnel.sh`               |
| Set/reset password| `ADMIN_PASSWORD=yourpass ./run.sh`    |
| Default password  | `arena`                              |
