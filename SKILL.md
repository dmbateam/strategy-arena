---
name: strategy-game
description: "Strategy Canvas Arena" — a multiplayer browser game for d.mba Business Strategy module. Teams allocate investment points across strategic activities, choose customer segments, and compete in a simulated AI Design Tools market. Teaches trade-offs, Strategy Canvas, ERRC, generic strategies.
---

# Strategy Canvas Arena

## Quick Start

```bash
cd .claude/skills/strategy-game/scripts
pip install -r requirements.txt
python server.py
```

Server starts on `http://localhost:8080`.
- Students open: `http://localhost:8080`
- Admin opens: `http://localhost:8080/admin`

For remote access (Zoom): `ngrok http 8080`

## Game Flow (60 min)

1. **Intro** (5 min) — explain industry, activities, segments
2. **Rounds 1-3** (15 min) — initial positioning
3. **Mid-game reveal** (5 min) — show all Strategy Canvases overlaid
4. **Rounds 4-6** (15 min) — adjust strategies
5. **Market shock** (2 min) — EU AI Regulation changes preferences
6. **Rounds 7-8** (10 min) — adapt
7. **Debrief** (8 min) — connect to frameworks

## Admin Controls

- Start/End rounds from admin panel
- Trigger market shock when ready
- "Reveal" button shows all canvases overlaid (share screen for teaching moment)
- Reset game between sessions
