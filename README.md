# Strategy Canvas Arena — d.MBA

A multiplayer browser game for the Business Strategy module. Teams compete as AI design tool companies, allocating investment points across strategic activities and targeting customer segments.

## Quick start in Cursor

### 1. Open the project
Open the `strategy-game/` folder in Cursor (File → Open Folder).

### 2. Install dependencies
Open Cursor's terminal (Ctrl+` or Cmd+`) and run:
```bash
cd scripts
pip install -r requirements.txt
```

### 3. Run the server
```bash
cd scripts
uvicorn server:app --reload --port 8080
```

The `--reload` flag means the server auto-restarts when you save changes — great for tweaking while testing.

### 4. Open in browser
- **Students:** http://localhost:8080
- **Admin (you):** http://localhost:8080/admin

---

## Files to know

| File | What it does |
|------|-------------|
| `scripts/game_config.py` | **All tunable game mechanics** — activities, budgets, segment weights, scoring bonuses, market shock |
| `scripts/templates/index.html` | Entire frontend — HTML, CSS, and JavaScript in one file |
| `scripts/server.py` | Game server — WebSockets, simulation logic, REST API |

---

## Tweaking game mechanics

Everything you'd want to change is in `game_config.py`:

**Change point budget:**
```python
MAX_POINTS = 20        # total points per round
MAX_PER_ACTIVITY = 5   # max on any single activity
```

**Change scoring bonuses:**
```python
DIVERGENCE_BONUS = 0.15   # reward for unique positioning (vs competitors)
FOCUS_BONUS = 0.10        # reward for targeting same segment each round
```

**Change a segment's preferences:**
```python
"freelancers": {
    "weights": {
        "ease_of_use": 5,   # how much this segment values each activity
        "community": 4,
        ...
    },
    "willingness_to_pay": 30,   # $/month base
    "price_sensitivity": 0.8,   # 0=not sensitive, 1=very sensitive
}
```

**Change the market shock:**
```python
MARKET_SHOCK = {
    "headline": "BREAKING: EU AI Regulation passed...",
    "weight_changes": {
        "freelancers": {"privacy": 4},   # privacy jumps from 1 → 4
        ...
    }
}
```

---

## Deploying for a live session (Railway — free, 2 minutes)

1. Push this folder to a GitHub repo
2. Go to [railway.app](https://railway.app) → New Project → Deploy from GitHub
3. Set these in Railway's settings:
   - **Root directory:** `scripts`
   - **Start command:** `uvicorn server:app --host 0.0.0.0 --port $PORT`
4. Railway gives you a public URL like `https://yourapp.up.railway.app`
5. Students go to that URL, you go to `/admin`

> **Note:** Railway's free tier sleeps after inactivity. Visit the URL yourself 5 mins before the session to wake it up.

---

## Game flow (60 min)

| Time | What to do |
|------|-----------|
| 0–5 min | Intro — explain the scenario, activities, segments |
| 5–20 min | **Rounds 1–3** — students make initial allocations |
| 20–25 min | Click **Reveal Canvases** — share your screen, discuss everyone's strategy |
| 25–40 min | **Rounds 4–6** — students adjust based on what they saw |
| 40–42 min | Click **Market Shock** — EU AI Regulation fires |
| 42–52 min | **Rounds 7–8** — students adapt to the shock |
| 52–60 min | Debrief — connect to Strategy Canvas, ERRC, generic strategies |
