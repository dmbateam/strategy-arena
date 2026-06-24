"""
Strategy Canvas Arena — Game Server
FastAPI + WebSocket multiplayer strategy game for d.mba Business Strategy module.
"""

import hmac
import json
import math
import random
import time
import uuid
from pathlib import Path
from typing import Optional

from fastapi import Body, Cookie, Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import game_config as cfg


class AdminLoginBody(BaseModel):
    password: str = ""

# Admin auth: cookie-signed token so we don't send password over the wire
def _admin_token() -> str:
    return hmac.new(cfg.ADMIN_SECRET.encode(), b"admin", "sha256").hexdigest()

def require_admin(admin_token: Optional[str] = Cookie(None, alias="admin_token")):
    if not admin_token or not hmac.compare_digest(admin_token, _admin_token()):
        raise HTTPException(status_code=401, detail="Admin authentication required")
    return True

app = FastAPI(title="Strategy Canvas Arena")

# ---------------------------------------------------------------------------
# Game State (in-memory)
# ---------------------------------------------------------------------------

game = {
    "mode": "warmup",  # warmup | game
    "phase": "lobby",  # lobby | playing | reveal | shock | finished
    "round": 0,
    "teams": {},  # team_id -> team dict
    "round_results": [],  # list of per-round result snapshots
    "round_analyses": [],  # list of per-round analysis snapshots
    "shock_active": False,
    "round_start_time": None,  # epoch timestamp when current round started
    "round_duration": cfg.ROUND_DURATION_SECONDS,
    "theme": "workshop",  # workshop | slick
    # Warm-up state
    "warmup_index": -1,  # -1 = not started, 0..N = current activity
    "warmup_revealed": False,  # whether current activity results are shown
    "warmup_responses": {},  # activity_id -> {anon_id -> response}
    "warmup_quiz_revealed": [],  # list of question indices revealed for current quiz activity
}


def new_team(name: str) -> dict:
    return {
        "id": str(uuid.uuid4())[:8],
        "name": name,
        "score": 0,
        "cumulative_revenue": 0,
        "current_allocation": None,  # {activity_id: int}
        "current_segment": None,
        "previous_segment": None,
        "submitted": False,
        "hand_raised": False,
        "feedback": None,  # per-round: {strategy_confidence, segment_confidence, agreement, hardest, comment}
        "feedback_history": [],  # list of {round, ...feedback}
        "history": [],  # list of round snapshots
    }


# Active WebSocket connections: team_id -> WebSocket
connections: dict[str, WebSocket] = {}
admin_connections: list[WebSocket] = []
presenter_connections: list[WebSocket] = []
anon_connections: dict[str, WebSocket] = {}  # anon_id -> WebSocket (warmup participants)

# ---------------------------------------------------------------------------
# Market Simulation
# ---------------------------------------------------------------------------


def get_segment_weights() -> dict:
    """Return current segment weights, accounting for market shock."""
    weights = {}
    for seg_id, seg in cfg.SEGMENTS.items():
        w = dict(seg["weights"])
        if game["shock_active"] and seg_id in cfg.MARKET_SHOCK["weight_changes"]:
            w.update(cfg.MARKET_SHOCK["weight_changes"][seg_id])
        weights[seg_id] = w
    return weights


def compute_fit_score(allocation: dict, segment_weights: dict) -> float:
    """Weighted dot product of team allocation vs segment preferences."""
    score = 0
    for act_id in cfg.ACTIVITY_IDS:
        score += allocation.get(act_id, 0) * segment_weights.get(act_id, 0)
    return score


def compute_price(allocation: dict) -> float:
    """Higher total investment = higher price. Returns a cost multiplier."""
    total = sum(allocation.get(a, 0) for a in cfg.ACTIVITY_IDS)
    # Normalize: 20 points = cost multiplier of 1.0, fewer points = cheaper
    return total / cfg.MAX_POINTS


def cosine_similarity(a: dict, b: dict) -> float:
    """Cosine similarity between two allocation vectors."""
    dot = sum(a.get(k, 0) * b.get(k, 0) for k in cfg.ACTIVITY_IDS)
    mag_a = math.sqrt(sum(a.get(k, 0) ** 2 for k in cfg.ACTIVITY_IDS)) or 1
    mag_b = math.sqrt(sum(b.get(k, 0) ** 2 for k in cfg.ACTIVITY_IDS)) or 1
    return dot / (mag_a * mag_b)


def run_simulation() -> dict:
    """Run one round of market simulation. Returns results per team."""
    seg_weights = get_segment_weights()
    teams = game["teams"]
    submitted_teams = {
        tid: t for tid, t in teams.items() if t["submitted"] and t["current_allocation"]
    }

    if not submitted_teams:
        return {}

    # Group teams by target segment
    segment_teams: dict[str, list[str]] = {s: [] for s in cfg.SEGMENTS}
    for tid, t in submitted_teams.items():
        seg = t["current_segment"] or "freelancers"
        segment_teams[seg].append(tid)

    results = {}
    total_market = cfg.TOTAL_MARKET_CUSTOMERS

    for seg_id, seg_data in cfg.SEGMENTS.items():
        seg_customers = int(total_market * seg_data["market_share"])
        team_ids_in_seg = segment_teams.get(seg_id, [])

        if not team_ids_in_seg:
            continue

        # Calculate raw fit scores
        raw_scores = {}
        for tid in team_ids_in_seg:
            alloc = submitted_teams[tid]["current_allocation"]
            fit = compute_fit_score(alloc, seg_weights[seg_id])

            # Price penalty
            price_mult = compute_price(alloc)
            price_penalty = price_mult * seg_data["price_sensitivity"]
            fit = fit * (1 - price_penalty * 0.3)  # dampen so it doesn't dominate

            # Focus bonus: same segment as last round
            if submitted_teams[tid]["previous_segment"] == seg_id:
                fit *= 1 + cfg.FOCUS_BONUS

            raw_scores[tid] = max(fit, 0.1)  # floor to avoid zero

        # Divergence bonus: reward unique positioning within segment
        if len(team_ids_in_seg) > 1:
            for tid in team_ids_in_seg:
                alloc = submitted_teams[tid]["current_allocation"]
                avg_sim = sum(
                    cosine_similarity(alloc, submitted_teams[other]["current_allocation"])
                    for other in team_ids_in_seg
                    if other != tid
                ) / (len(team_ids_in_seg) - 1)
                # Lower similarity = more divergent = bigger bonus
                divergence = 1 - avg_sim
                raw_scores[tid] *= 1 + divergence * cfg.DIVERGENCE_BONUS

        # Distribute customers proportionally
        total_score = sum(raw_scores.values())
        for tid in team_ids_in_seg:
            share = raw_scores[tid] / total_score if total_score > 0 else 0
            customers = int(seg_customers * share)
            # Revenue = customers * (willingness_to_pay adjusted by how well we serve them)
            alloc = submitted_teams[tid]["current_allocation"]
            price_mult = compute_price(alloc)
            revenue = customers * seg_data["willingness_to_pay"] * price_mult
            results[tid] = {
                "segment": seg_id,
                "customers": customers,
                "revenue": round(revenue),
                "market_share_pct": round(share * 100, 1),
                "fit_score": round(raw_scores[tid], 1),
            }

    # Teams that targeted a segment where nobody else is also get their results
    # (already handled above). Teams not in results = 0
    for tid in submitted_teams:
        if tid not in results:
            results[tid] = {
                "segment": submitted_teams[tid]["current_segment"],
                "customers": 0,
                "revenue": 0,
                "market_share_pct": 0,
                "fit_score": 0,
            }

    return results


# ---------------------------------------------------------------------------
# WebSocket Broadcasting
# ---------------------------------------------------------------------------


async def broadcast_to_teams(message: dict):
    """Send a message to all connected team WebSockets (same payload to everyone)."""
    dead = []
    for tid, ws in connections.items():
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(tid)
    for tid in dead:
        connections.pop(tid, None)


async def broadcast_to_admins(message: dict):
    """Send a message to all connected admin WebSockets."""
    dead = []
    for i, ws in enumerate(admin_connections):
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(i)
    for i in sorted(dead, reverse=True):
        admin_connections.pop(i)


async def broadcast_to_presenters(message: dict):
    """Send a message to all connected presenter WebSockets."""
    dead = []
    for i, ws in enumerate(presenter_connections):
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(i)
    for i in sorted(dead, reverse=True):
        presenter_connections.pop(i)


def get_team_private_state(team_id: str) -> dict:
    """Per-team private fields merged into their state_update."""
    t = game["teams"].get(team_id)
    if not t:
        return {}
    your_warmup = {}
    for act_id, responses in game["warmup_responses"].items():
        if team_id in responses:
            your_warmup[act_id] = responses[team_id]
    return {
        "your_submitted": t["submitted"],
        "your_allocation": t["current_allocation"],
        "your_segment": t["current_segment"],
        "your_score": t["cumulative_revenue"],
        "your_history": t["history"],
        "your_feedback": t["feedback"],
        "your_warmup": your_warmup,
    }


async def send_state_update():
    """Broadcast current game state to all connections (per-team for teams)."""
    public = get_public_state()
    dead = []
    for tid, ws in connections.items():
        try:
            team_state = {**public, **get_team_private_state(tid)}
            await ws.send_json({"type": "state_update", "data": team_state})
        except Exception:
            dead.append(tid)
    for tid in dead:
        connections.pop(tid, None)
    # Anonymous warmup participants
    anon_dead = []
    for aid, ws in anon_connections.items():
        try:
            anon_state = {**public, "your_warmup": _get_anon_warmup(aid)}
            await ws.send_json({"type": "state_update", "data": anon_state})
        except Exception:
            anon_dead.append(aid)
    for aid in anon_dead:
        anon_connections.pop(aid, None)
    admin_state = get_admin_state()
    await broadcast_to_admins({"type": "state_update", "data": admin_state})
    await broadcast_to_presenters({"type": "state_update", "data": admin_state})


def _get_anon_warmup(anon_id: str) -> dict:
    """Return warmup responses for an anonymous participant."""
    result = {}
    for act_id, responses in game["warmup_responses"].items():
        if anon_id in responses:
            result[act_id] = responses[anon_id]
    return result


def get_public_state() -> dict:
    """State visible to teams (no competitor details)."""
    leaderboard = sorted(
        [
            {"name": t["name"], "score": t["cumulative_revenue"], "id": tid}
            for tid, t in game["teams"].items()
        ],
        key=lambda x: x["score"],
        reverse=True,
    )

    # Market average allocation (only teams that submitted this round)
    avg_alloc = {}
    submitted = [t for t in game["teams"].values() if t["submitted"] and t["current_allocation"]]
    if submitted:
        for act_id in cfg.ACTIVITY_IDS:
            avg_alloc[act_id] = round(
                sum(t["current_allocation"][act_id] for t in submitted) / len(submitted),
                1,
            )

    warmup_activity = None
    if game["mode"] == "warmup" and 0 <= game["warmup_index"] < len(cfg.WARMUP_ACTIVITIES):
        act = cfg.WARMUP_ACTIVITIES[game["warmup_index"]]
        warmup_activity = {
            "id": act["id"],
            "type": act["type"],
            "title": act["title"],
            "subtitle": act.get("subtitle", ""),
            "index": game["warmup_index"],
            "total": len(cfg.WARMUP_ACTIVITIES),
            "revealed": game["warmup_revealed"],
        }
        if act["type"] in ("dot_vote", "open_choice"):
            warmup_activity["options"] = act["options"]
        elif act["type"] == "quiz_yesno":
            warmup_activity["questions"] = [
                {"statement": q["statement"]} for q in act["questions"]
            ]
            warmup_activity["quiz_revealed"] = list(game["warmup_quiz_revealed"])
        elif act["type"] == "quiz_freetext":
            warmup_activity["questions"] = [
                {"company": q["company"], "prompt": q["prompt"]} for q in act["questions"]
            ]
            warmup_activity["quiz_revealed"] = list(game["warmup_quiz_revealed"])

    state = {
        "mode": game["mode"],
        "phase": game["phase"],
        "round": game["round"],
        "total_rounds": cfg.TOTAL_ROUNDS,
        "leaderboard": leaderboard,
        "market_average": avg_alloc,
        "shock_active": game["shock_active"],
        "teams_submitted": sum(1 for t in game["teams"].values() if t["submitted"]),
        "teams_total": len(game["teams"]),
        "round_start_time": game["round_start_time"],
        "round_duration": game["round_duration"],
        "theme": game["theme"],
        "warmup_activity": warmup_activity,
        "warmup_participants": len(anon_connections),
    }
    if game["shock_active"]:
        state["shock_headline"] = cfg.MARKET_SHOCK["headline"]
        state["shock_description"] = cfg.MARKET_SHOCK["description"]
    return state


def get_admin_state() -> dict:
    """Full state visible to admin and presenter."""
    state = get_public_state()
    state["teams_detail"] = {
        tid: {
            "name": t["name"],
            "allocation": t["current_allocation"],
            "segment": t["current_segment"],
            "submitted": t["submitted"],
            "hand_raised": t["hand_raised"],
            "score": t["cumulative_revenue"],
            "history": t["history"],
            "feedback": t["feedback"],
            "feedback_history": t["feedback_history"],
        }
        for tid, t in game["teams"].items()
    }
    state["round_results"] = game["round_results"]
    state["round_analyses"] = game["round_analyses"]
    state["warmup_responses"] = game["warmup_responses"]
    # Include full quiz answer data for admin/presenter reveal
    if game["mode"] == "warmup" and 0 <= game["warmup_index"] < len(cfg.WARMUP_ACTIVITIES):
        act = cfg.WARMUP_ACTIVITIES[game["warmup_index"]]
        if act["type"] in ("quiz_yesno", "quiz_freetext"):
            state["warmup_answers"] = act["questions"]
    return state


# ---------------------------------------------------------------------------
# HTML Serving
# ---------------------------------------------------------------------------

TEMPLATES_DIR = Path(__file__).parent / "templates"


@app.get("/", response_class=HTMLResponse)
async def team_page():
    return (TEMPLATES_DIR / "index.html").read_text()


@app.get("/admin", response_class=HTMLResponse)
async def admin_page():
    return (TEMPLATES_DIR / "index.html").read_text()


@app.get("/presenter", response_class=HTMLResponse)
async def presenter_page():
    return (TEMPLATES_DIR / "index.html").read_text()


@app.get("/guide", response_class=HTMLResponse)
async def guide_page():
    return (TEMPLATES_DIR / "guide.html").read_text()


# ---------------------------------------------------------------------------
# REST API
# ---------------------------------------------------------------------------


@app.get("/api/config")
async def get_config():
    """Return game configuration for the frontend."""
    return {
        "activities": cfg.ACTIVITIES,
        "segments": {
            sid: {"name": s["name"], "description": s["description"]}
            for sid, s in cfg.SEGMENTS.items()
        },
        "max_points": cfg.MAX_POINTS,
        "max_per_activity": cfg.MAX_PER_ACTIVITY,
        "total_rounds": cfg.TOTAL_ROUNDS,
        "warmup_activities": cfg.WARMUP_ACTIVITIES,
    }


@app.get("/api/team/{team_id}")
async def get_team(team_id: str):
    """Check if a team still exists (for reconnection)."""
    if team_id not in game["teams"]:
        return JSONResponse({"error": "Team not found"}, status_code=404)
    t = game["teams"][team_id]
    return {
        "team_id": team_id,
        "name": t["name"],
        "score": t["cumulative_revenue"],
        "submitted": t["submitted"],
        "allocation": t["current_allocation"],
        "segment": t["current_segment"],
    }


@app.get("/api/team-names")
async def get_team_names():
    """Return list of current team names (for lobby name generation)."""
    return {"names": [t["name"] for t in game["teams"].values()]}


@app.post("/api/join")
async def join_game(body: dict):
    name = body.get("name", "").strip()
    if not name:
        return JSONResponse({"error": "Team name required"}, status_code=400)
    if game["mode"] == "game" and game["phase"] not in ("lobby", "playing"):
        return JSONResponse({"error": "Game not accepting new teams"}, status_code=400)

    # Check for duplicate names
    for t in game["teams"].values():
        if t["name"].lower() == name.lower():
            return JSONResponse({"error": "Team name already taken"}, status_code=400)

    team = new_team(name)
    game["teams"][team["id"]] = team
    await send_state_update()
    return {"team_id": team["id"], "name": team["name"]}


@app.post("/api/hand-raise")
async def hand_raise(body: dict):
    team_id = body.get("team_id")
    if not team_id or team_id not in game["teams"]:
        return JSONResponse({"error": "Invalid team"}, status_code=400)
    team = game["teams"][team_id]
    team["hand_raised"] = not team["hand_raised"]
    hand_msg = {
        "type": "hand_raise",
        "data": {
            "team_id": team_id,
            "name": team["name"],
            "hand_raised": team["hand_raised"],
        },
    }
    await broadcast_to_admins(hand_msg)
    await broadcast_to_presenters(hand_msg)
    return {"ok": True, "hand_raised": team["hand_raised"]}


@app.post("/api/feedback")
async def submit_feedback(body: dict):
    team_id = body.get("team_id")
    if not team_id or team_id not in game["teams"]:
        return JSONResponse({"error": "Invalid team"}, status_code=400)
    team = game["teams"][team_id]
    def _clamp_or_none(val):
        if val is None:
            return None
        try:
            return max(1, min(5, int(val)))
        except (ValueError, TypeError):
            return None

    fb = {
        "round": game["round"],
        "strategy_confidence": _clamp_or_none(body.get("strategy_confidence")),
        "segment_confidence": _clamp_or_none(body.get("segment_confidence")),
        "agreement": _clamp_or_none(body.get("agreement")),
        "hardest": body.get("hardest", ""),
        "comment": (body.get("comment") or "").strip()[:500],
    }
    team["feedback"] = fb
    team["feedback_history"].append(fb)
    await send_state_update()
    return {"ok": True}


@app.post("/api/warmup-respond")
async def warmup_respond(body: dict):
    """Anonymous participant submits a response to the current warm-up activity."""
    anon_id = body.get("anon_id")
    if not anon_id or not isinstance(anon_id, str) or len(anon_id) > 50:
        return JSONResponse({"error": "Invalid participant ID"}, status_code=400)
    if game["mode"] != "warmup" or game["warmup_index"] < 0:
        return JSONResponse({"error": "No warm-up activity active"}, status_code=400)

    act = cfg.WARMUP_ACTIVITIES[game["warmup_index"]]
    act_id = act["id"]

    if act["type"] == "dot_vote":
        selected = body.get("selected", [])
        if not isinstance(selected, list):
            return JSONResponse({"error": "selected must be a list"}, status_code=400)
        valid = [i for i in selected if isinstance(i, int) and 0 <= i < len(act["options"])]
        game["warmup_responses"].setdefault(act_id, {})[anon_id] = {
            "selected": valid,
        }
    elif act["type"] == "open_choice":
        choice = body.get("choice")
        custom = (body.get("custom") or "").strip()[:200]
        text = custom if custom else (act["options"][choice] if isinstance(choice, int) and 0 <= choice < len(act["options"]) else "")
        if not text:
            return JSONResponse({"error": "A choice or custom text is required"}, status_code=400)
        name = (body.get("name") or "").strip()[:40]
        resp = {"text": text, "is_custom": bool(custom)}
        if name:
            resp["name"] = name
        game["warmup_responses"].setdefault(act_id, {})[anon_id] = resp
    elif act["type"] == "quiz_yesno":
        answers = body.get("answers", {})
        if not isinstance(answers, dict):
            return JSONResponse({"error": "answers must be a dict"}, status_code=400)
        clean = {}
        for k, v in answers.items():
            try:
                idx = int(k)
            except (ValueError, TypeError):
                continue
            if 0 <= idx < len(act["questions"]) and v in ("yes", "no", "unsure"):
                clean[str(idx)] = v
        comment = (body.get("comment") or "").strip()[:500]
        resp: dict = {"answers": clean}
        if comment:
            resp["comment"] = comment
        game["warmup_responses"].setdefault(act_id, {})[anon_id] = resp
    elif act["type"] == "quiz_freetext":
        answers = body.get("answers", {})
        if not isinstance(answers, dict):
            return JSONResponse({"error": "answers must be a dict"}, status_code=400)
        clean = {}
        for k, v in answers.items():
            try:
                idx = int(k)
            except (ValueError, TypeError):
                continue
            if 0 <= idx < len(act["questions"]) and isinstance(v, str):
                clean[str(idx)] = v.strip()[:300]
        comment = (body.get("comment") or "").strip()[:500]
        resp = {"answers": clean}
        if comment:
            resp["comment"] = comment
        game["warmup_responses"].setdefault(act_id, {})[anon_id] = resp
    else:
        return JSONResponse({"error": "Unknown activity type"}, status_code=400)

    await send_state_update()
    return {"ok": True}


@app.post("/api/submit")
async def submit_allocation(body: dict):
    team_id = body.get("team_id")
    allocation = body.get("allocation", {})
    segment = body.get("segment")

    if not team_id or team_id not in game["teams"]:
        return JSONResponse({"error": "Invalid team"}, status_code=400)
    if game["phase"] != "playing":
        return JSONResponse({"error": "Not in playing phase"}, status_code=400)

    team = game["teams"][team_id]
    if team["submitted"]:
        return JSONResponse({"error": "Already submitted this round"}, status_code=400)

    # Validate allocation
    total = 0
    clean_alloc = {}
    for act_id in cfg.ACTIVITY_IDS:
        val = int(allocation.get(act_id, 0))
        val = max(0, min(val, cfg.MAX_PER_ACTIVITY))
        clean_alloc[act_id] = val
        total += val

    if total > cfg.MAX_POINTS:
        return JSONResponse(
            {"error": f"Total points ({total}) exceeds budget ({cfg.MAX_POINTS})"},
            status_code=400,
        )

    if segment not in cfg.SEGMENTS:
        return JSONResponse({"error": "Invalid segment"}, status_code=400)

    team["current_allocation"] = clean_alloc
    team["current_segment"] = segment
    team["submitted"] = True

    await send_state_update()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Admin API
# ---------------------------------------------------------------------------


@app.get("/api/admin/check")
async def admin_check(_: bool = Depends(require_admin)):
    """Returns 200 if admin cookie is valid; frontend uses this to show login or admin UI."""
    return {"ok": True}


@app.post("/api/admin/login")
async def admin_login(body: AdminLoginBody, request: Request, response: Response):
    """Verify password and set admin cookie."""
    password = (body.password or "").strip()
    if not password or not hmac.compare_digest(password, cfg.ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="Invalid password")
    token = _admin_token()
    response.set_cookie(
        key="admin_token",
        value=token,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",  # required for cookies over tunnel/HTTPS
        max_age=86400 * 7,  # 7 days
    )
    return {"ok": True}


@app.post("/api/admin/warmup-start")
async def warmup_start(_: bool = Depends(require_admin)):
    """Start or advance to the next warm-up activity."""
    if game["mode"] != "warmup":
        return JSONResponse({"error": "Not in warmup mode"}, status_code=400)
    next_idx = game["warmup_index"] + 1
    if next_idx >= len(cfg.WARMUP_ACTIVITIES):
        return JSONResponse({"error": "No more warm-up activities"}, status_code=400)
    game["warmup_index"] = next_idx
    game["warmup_revealed"] = False
    game["warmup_quiz_revealed"] = []
    await send_state_update()
    return {"ok": True, "activity_index": next_idx}


@app.post("/api/admin/warmup-reveal")
async def warmup_reveal(_: bool = Depends(require_admin)):
    """Reveal results for the current warm-up activity."""
    if game["mode"] != "warmup" or game["warmup_index"] < 0:
        return JSONResponse({"error": "No warm-up activity active"}, status_code=400)
    game["warmup_revealed"] = True
    await send_state_update()
    return {"ok": True}


@app.post("/api/admin/warmup-reveal-question")
async def warmup_reveal_question(_: bool = Depends(require_admin)):
    """Reveal the next quiz question on the presenter view."""
    if game["mode"] != "warmup" or game["warmup_index"] < 0:
        return JSONResponse({"error": "No warm-up activity active"}, status_code=400)
    act = cfg.WARMUP_ACTIVITIES[game["warmup_index"]]
    if act["type"] not in ("quiz_yesno", "quiz_freetext"):
        return JSONResponse({"error": "Current activity is not a quiz"}, status_code=400)
    total_q = len(act["questions"])
    next_idx = len(game["warmup_quiz_revealed"])
    if next_idx >= total_q:
        return JSONResponse({"error": "All questions already revealed"}, status_code=400)
    game["warmup_quiz_revealed"].append(next_idx)
    await send_state_update()
    return {"ok": True, "revealed_index": next_idx}


@app.post("/api/admin/start-game")
async def start_game_mode(_: bool = Depends(require_admin)):
    """Switch from warm-up mode to game mode."""
    game["mode"] = "game"
    game["phase"] = "lobby"
    await send_state_update()
    return {"ok": True}


@app.post("/api/admin/start-round")
async def start_round(_: bool = Depends(require_admin)):
    if game["phase"] == "lobby":
        game["phase"] = "playing"
        game["round"] = 1
    elif game["phase"] == "playing":
        # Already in playing phase, just ensure round is set
        pass
    elif game["phase"] in ("reveal", "shock"):
        game["phase"] = "playing"
        game["round"] += 1
    else:
        return JSONResponse({"error": f"Cannot start round in phase: {game['phase']}"}, status_code=400)

    # Reset submissions, allocations, hand raises, and feedback for new round
    for t in game["teams"].values():
        t["previous_segment"] = t["current_segment"]
        t["current_allocation"] = None
        t["current_segment"] = None
        t["submitted"] = False
        t["hand_raised"] = False
        t["feedback"] = None

    game["round_start_time"] = time.time()

    await broadcast_to_teams({
        "type": "round_start",
        "data": {
            "round": game["round"],
            "total_rounds": cfg.TOTAL_ROUNDS,
            "round_start_time": game["round_start_time"],
            "round_duration": game["round_duration"],
        },
    })
    await send_state_update()
    return {"ok": True, "round": game["round"]}


@app.post("/api/admin/end-round")
async def end_round(_: bool = Depends(require_admin)):
    if game["phase"] != "playing":
        return JSONResponse({"error": "Not in playing phase"}, status_code=400)

    game["round_start_time"] = None

    # Run simulation
    results = run_simulation()

    # Update team scores
    for tid, result in results.items():
        team = game["teams"][tid]
        team["cumulative_revenue"] += result["revenue"]
        team["score"] = team["cumulative_revenue"]
        team["history"].append({
            "round": game["round"],
            "allocation": dict(team["current_allocation"]) if team["current_allocation"] else {},
            "segment": team["current_segment"],
            "result": result,
        })

    game["round_results"].append({
        "round": game["round"],
        "results": results,
    })

    # Check if game is finished
    if game["round"] >= cfg.TOTAL_ROUNDS:
        game["phase"] = "finished"
    else:
        game["phase"] = "reveal"  # brief pause between rounds

    # Broadcast results to each team (only their own result)
    for tid, ws in connections.items():
        team_result = results.get(tid, {})
        try:
            await ws.send_json({
                "type": "round_result",
                "data": {
                    "round": game["round"],
                    "your_result": team_result,
                    "your_total": game["teams"][tid]["cumulative_revenue"] if tid in game["teams"] else 0,
                },
            })
        except Exception:
            pass

    # Generate round analysis for admin (persist in game state)
    analysis = generate_round_analysis(results)
    game["round_analyses"].append({"round": game["round"], "analysis": analysis})
    analysis_msg = {
        "type": "round_analysis",
        "data": {"round": game["round"], "analysis": analysis},
    }
    await broadcast_to_admins(analysis_msg)
    await broadcast_to_presenters(analysis_msg)

    await send_state_update()
    return {"ok": True, "results": results}


def generate_round_analysis(results: dict) -> dict:
    """Generate text rationale and discussion questions based on round results."""
    teams = game["teams"]
    submitted = {tid: t for tid, t in teams.items() if t["current_allocation"]}

    # --- Segment distribution ---
    seg_counts: dict[str, list[str]] = {s: [] for s in cfg.SEGMENTS}
    for tid, t in submitted.items():
        seg = t["current_segment"] or "freelancers"
        seg_counts[seg].append(t["name"])

    crowded = [(s, names) for s, names in seg_counts.items() if len(names) >= 2]
    empty = [s for s, names in seg_counts.items() if len(names) == 0]

    # --- Who's similar? ---
    similarity_pairs = []
    tids = list(submitted.keys())
    for i in range(len(tids)):
        for j in range(i + 1, len(tids)):
            sim = cosine_similarity(
                submitted[tids[i]]["current_allocation"],
                submitted[tids[j]]["current_allocation"],
            )
            if sim > 0.9:
                similarity_pairs.append((
                    submitted[tids[i]]["name"],
                    submitted[tids[j]]["name"],
                    round(sim, 2),
                ))

    # --- Who's most differentiated? ---
    most_unique = None
    lowest_avg_sim = 1.0
    for tid in tids:
        if len(tids) < 2:
            break
        avg_sim = sum(
            cosine_similarity(submitted[tid]["current_allocation"], submitted[other]["current_allocation"])
            for other in tids if other != tid
        ) / (len(tids) - 1)
        if avg_sim < lowest_avg_sim:
            lowest_avg_sim = avg_sim
            most_unique = submitted[tid]["name"]

    # --- Top and bottom performers ---
    sorted_results = sorted(results.items(), key=lambda x: x[1].get("revenue", 0), reverse=True)
    top_team = teams[sorted_results[0][0]]["name"] if sorted_results else None
    top_rev = sorted_results[0][1].get("revenue", 0) if sorted_results else 0
    bottom_team = teams[sorted_results[-1][0]]["name"] if sorted_results else None
    bottom_rev = sorted_results[-1][1].get("revenue", 0) if sorted_results else 0

    # --- Build ranked insights (priority, text) — higher priority = more interesting ---
    ranked_insights: list[tuple[int, str]] = []

    # Segment crowding — high priority when 3+ teams clash
    for seg, names in crowded:
        seg_name = cfg.SEGMENTS[seg]["name"]
        priority = 60 + len(names) * 10  # more teams = more interesting
        ranked_insights.append((priority, (
            f"{len(names)} teams targeted {seg_name} — that's a crowded market. "
            f"When everyone fights for the same customers, margins shrink and differentiation becomes do-or-die."
        )))

    # Copycats — high priority, directly actionable
    for a_name, b_name, sim in similarity_pairs:
        ranked_insights.append((80, (
            f"{a_name} and {b_name} are running near-identical strategies. "
            f"Neither has a real edge — they're splitting the same value. One of them needs to differentiate or they'll both lose."
        )))

    # Revenue gap — only if dramatic (5x+), genuinely surprising
    if top_team and bottom_team and top_team != bottom_team and top_rev > 0:
        ratio = top_rev / max(bottom_rev, 1)
        if ratio >= 5:
            ranked_insights.append((75, (
                f"{top_team} earned ${top_rev:,} while {bottom_team} made just ${bottom_rev:,} — "
                f"a {ratio:.0f}x gap. Focused strategy beats spreading thin."
            )))

    # Unique positioning — only interesting with enough teams to compare
    if most_unique and len(tids) >= 4 and lowest_avg_sim < 0.6:
        ranked_insights.append((50, (
            f"{most_unique} has the most differentiated strategy in the room. "
            f"When everyone zigs, the team that zags owns the uncontested space."
        )))

    # Empty segments — only if there's a genuinely attractive gap
    if empty and len(tids) >= 3:
        empty_names = [cfg.SEGMENTS[s]["name"] for s in empty]
        ranked_insights.append((40, (
            f"Nobody is targeting {', '.join(empty_names)}. "
            f"That's uncontested territory — but is it a Blue Ocean opportunity or a dead end?"
        )))

    # Spread-thin: any team with 17+ points but max invest ≤ 2
    for tid, t in submitted.items():
        alloc = t["current_allocation"]
        total_pts = sum(alloc.get(a, 0) for a in cfg.ACTIVITY_IDS)
        max_invest = max(alloc.get(a, 0) for a in cfg.ACTIVITY_IDS)
        if total_pts >= 17 and max_invest <= 2:
            ranked_insights.append((70, (
                f"{t['name']} spent {total_pts} points but never went above 2 in anything. "
                f"Trying to be good at everything usually means being great at nothing."
            )))
            break  # one is enough

    # Segment switch — only after round 1
    if game["round"] >= 2:
        switchers = [
            t["name"] for t in submitted.values()
            if t.get("previous_segment") and t["previous_segment"] != t["current_segment"]
        ]
        if switchers:
            ranked_insights.append((55, (
                f"{', '.join(switchers)} switched target segment{'s' if len(switchers) > 1 else ''} this round. "
                f"Pivoting means abandoning the customers you built for — was it worth it?"
            )))

    # Sort by priority (highest first); always show top 3, only extend to 4-5
    # if those additional insights are strong enough (priority >= 60)
    ranked_insights.sort(key=lambda x: x[0], reverse=True)
    qualified = [(p, t) for p, t in ranked_insights if p >= 40]
    insights = []
    for idx, (prio, text) in enumerate(qualified):
        if idx >= 5:
            break
        if idx >= 3 and prio < 60:
            break
        insights.append(text)

    # --- Discussion questions: 3 general + 2 team-specific ---
    general_qs = []
    pointed_qs = []

    # General questions (pick best 3)
    general_pool = []

    if crowded:
        seg_name = cfg.SEGMENTS[crowded[0][0]]["name"]
        general_pool.append(f"Why did so many teams target {seg_name}? Is that a strategic choice or a default?")

    if similarity_pairs:
        general_pool.append(
            "Some teams have nearly identical strategies. What would you Eliminate, Reduce, Raise, or Create "
            "to differentiate?"
        )

    if empty:
        empty_names = [cfg.SEGMENTS[s]["name"] for s in empty]
        general_pool.append(
            f"Nobody is serving {', '.join(empty_names)}. Is that a Blue Ocean opportunity, "
            f"or is there a good reason everyone avoided it?"
        )

    general_pool.append("What would you say NO to in the next round? Remember: strategy is what you don't do.")

    if game["round"] >= 2:
        general_pool.append(
            "Did you change your strategy after seeing other teams' canvases? "
            "Was that a reaction or a deliberate strategic move?"
        )

    general_pool.append(
        "If a new competitor entered this market tomorrow, where would they attack? What does that tell you about your position?"
    )

    general_qs = general_pool[:3]

    # --- Pointed team-specific questions ---
    # Find surprising / unexpected choices to call out
    seg_weights = get_segment_weights()

    for tid, t in submitted.items():
        alloc = t["current_allocation"]
        seg = t["current_segment"] or "freelancers"
        seg_w = seg_weights[seg]
        name = t["name"]

        # 1. High investment in something their segment doesn't care about
        for act_id in cfg.ACTIVITY_IDS:
            act_name = next(a["name"] for a in cfg.ACTIVITIES if a["id"] == act_id)
            if alloc.get(act_id, 0) >= 4 and seg_w.get(act_id, 0) <= 1:
                seg_name = cfg.SEGMENTS[seg]["name"]
                pointed_qs.append(
                    f"{name}, you invested heavily in {act_name} ({alloc[act_id]}/5) but {seg_name} "
                    f"barely care about it. Is that a mistake, or are you setting up for a pivot next round?"
                )

        # 2. Zero investment in something their segment values highly
        for act_id in cfg.ACTIVITY_IDS:
            act_name = next(a["name"] for a in cfg.ACTIVITIES if a["id"] == act_id)
            if alloc.get(act_id, 0) == 0 and seg_w.get(act_id, 0) >= 4:
                seg_name = cfg.SEGMENTS[seg]["name"]
                pointed_qs.append(
                    f"{name}, you put zero into {act_name} — but that's what {seg_name} want most. "
                    f"What's the thinking? Are you betting they'll compromise?"
                )

        # 3. Targeting a segment alone but spending lots (high price for price-sensitive)
        seg_data = cfg.SEGMENTS[seg]
        total_pts = sum(alloc.get(a, 0) for a in cfg.ACTIVITY_IDS)
        if seg_data["price_sensitivity"] >= 0.7 and total_pts >= 18:
            seg_name = seg_data["name"]
            pointed_qs.append(
                f"{name}, you're spending {total_pts}/20 points targeting {seg_name} — "
                f"but they're very price-sensitive. You're building a premium product for bargain hunters. "
                f"Is that sustainable?"
            )

        # 4. Spread-thin detector: no activity above 3 with 17+ points spent
        max_invest = max(alloc.get(a, 0) for a in cfg.ACTIVITY_IDS)
        if total_pts >= 17 and max_invest <= 3:
            pointed_qs.append(
                f"{name}, you spread {total_pts} points across everything but never went above 3 in anything. "
                f"What are you actually best at? A customer looking at your product — what stands out?"
            )

        # 5. Switched segment from previous round
        if t.get("previous_segment") and t["previous_segment"] != seg:
            old_name = cfg.SEGMENTS[t["previous_segment"]]["name"]
            new_name = cfg.SEGMENTS[seg]["name"]
            pointed_qs.append(
                f"{name}, you switched from {old_name} to {new_name}. "
                f"You just abandoned your existing customers. Was the grass actually greener, "
                f"or did you panic?"
            )

    # Pick the 2 most interesting pointed questions (dedupe teams if possible)
    seen_teams = set()
    final_pointed = []
    for q in pointed_qs:
        # Extract team name (first word before comma)
        team_in_q = q.split(",")[0]
        if team_in_q not in seen_teams:
            final_pointed.append(q)
            seen_teams.add(team_in_q)
        if len(final_pointed) >= 2:
            break
    # If we couldn't get 2 unique teams, fill from remaining
    if len(final_pointed) < 2:
        for q in pointed_qs:
            if q not in final_pointed:
                final_pointed.append(q)
            if len(final_pointed) >= 2:
                break

    return {
        "insights": insights,
        "questions": general_qs + final_pointed,
        "segment_distribution": {s: names for s, names in seg_counts.items()},
    }


@app.post("/api/admin/reveal")
async def reveal_canvases(_: bool = Depends(require_admin)):
    """Push all team canvases to every student's screen."""
    canvases = []
    for tid, t in game["teams"].items():
        if t["current_allocation"]:
            canvases.append({
                "name": t["name"],
                "allocation": t["current_allocation"],
                "segment": t["current_segment"],
                "score": t["cumulative_revenue"],
            })
    reveal_msg = {
        "type": "reveal",
        "data": {"canvases": canvases},
    }
    await broadcast_to_teams(reveal_msg)
    await broadcast_to_admins(reveal_msg)
    await broadcast_to_presenters(reveal_msg)
    return {"ok": True, "teams_revealed": len(canvases)}


@app.post("/api/admin/theme")
async def set_theme(body: dict = Body(...), _: bool = Depends(require_admin)):
    theme = body.get("theme", "workshop")
    if theme not in ("workshop", "slick"):
        theme = "workshop"
    game["theme"] = theme
    theme_msg = {"type": "theme", "data": {"theme": game["theme"]}}
    await broadcast_to_teams(theme_msg)
    await broadcast_to_admins(theme_msg)
    await broadcast_to_presenters(theme_msg)
    return {"ok": True, "theme": game["theme"]}


@app.post("/api/admin/trigger-shock")
async def trigger_shock(_: bool = Depends(require_admin)):
    game["shock_active"] = True
    game["phase"] = "shock"

    shock_msg = {
        "type": "market_shock",
        "data": {
            "headline": cfg.MARKET_SHOCK["headline"],
            "description": cfg.MARKET_SHOCK["description"],
        },
    }
    await broadcast_to_teams(shock_msg)
    await broadcast_to_admins(shock_msg)
    await broadcast_to_presenters(shock_msg)
    await send_state_update()
    return {"ok": True}


@app.post("/api/admin/reset")
async def reset_all(_: bool = Depends(require_admin)):
    """Full reset — warmup + game + all connections."""
    game["mode"] = "warmup"
    game["phase"] = "lobby"
    game["round"] = 0
    game["teams"] = {}
    game["round_results"] = []
    game["round_analyses"] = []
    game["shock_active"] = False
    game["round_start_time"] = None
    game["theme"] = "workshop"
    game["warmup_index"] = -1
    game["warmup_revealed"] = False
    game["warmup_responses"] = {}
    game["warmup_quiz_revealed"] = []
    connections.clear()
    admin_connections.clear()
    presenter_connections.clear()
    anon_connections.clear()
    return {"ok": True}


@app.post("/api/admin/reset-game")
async def reset_game_only(_: bool = Depends(require_admin)):
    """Reset game state only — keeps warmup responses, goes to game lobby."""
    game["mode"] = "game"
    game["phase"] = "lobby"
    game["round"] = 0
    game["teams"] = {}
    game["round_results"] = []
    game["round_analyses"] = []
    game["shock_active"] = False
    game["round_start_time"] = None
    connections.clear()
    await send_state_update()
    return {"ok": True}


@app.post("/api/admin/reset-warmup")
async def reset_warmup_only(_: bool = Depends(require_admin)):
    """Reset warmup only — clears warmup responses, goes back to warmup start."""
    game["mode"] = "warmup"
    game["warmup_index"] = -1
    game["warmup_revealed"] = False
    game["warmup_responses"] = {}
    game["warmup_quiz_revealed"] = []
    anon_connections.clear()
    await send_state_update()
    return {"ok": True}


FAKE_TEAM_NAMES = [
    "Blue Ocean", "Red Team", "Pixel Pirates", "Design Ninjas",
    "UX Wizards", "Strategy Lions", "Bold Ventures",
]

FAKE_STRATEGIES = [
    # Freelancer-focused: ease of use + community
    {"segment": "freelancers", "bias": {"ease_of_use": 5, "community": 4, "ai_quality": 3, "integrations": 3, "customization": 2, "support": 2, "privacy": 1}},
    # Enterprise-focused: privacy + support + integrations
    {"segment": "enterprise", "bias": {"privacy": 5, "support": 4, "integrations": 4, "customization": 3, "ai_quality": 2, "ease_of_use": 1, "community": 1}},
    # Student-focused: AI + ease of use, cheap
    {"segment": "students", "bias": {"ai_quality": 5, "ease_of_use": 4, "community": 3, "customization": 2, "integrations": 2, "support": 2, "privacy": 2}},
    # Generalist spread
    {"segment": "freelancers", "bias": {"ai_quality": 3, "ease_of_use": 3, "customization": 3, "integrations": 3, "community": 3, "support": 3, "privacy": 2}},
    # Enterprise premium
    {"segment": "enterprise", "bias": {"privacy": 4, "support": 5, "customization": 4, "integrations": 3, "ai_quality": 2, "ease_of_use": 1, "community": 1}},
    # Student budget
    {"segment": "students", "bias": {"ai_quality": 4, "ease_of_use": 5, "community": 4, "privacy": 1, "support": 1, "integrations": 1, "customization": 1}},
    # Niche differentiator
    {"segment": "freelancers", "bias": {"community": 5, "ease_of_use": 4, "ai_quality": 4, "integrations": 2, "customization": 2, "support": 2, "privacy": 1}},
]


def _make_allocation(bias: dict) -> dict:
    """Generate a plausible allocation from a bias template with some randomness."""
    alloc = {}
    for act_id in cfg.ACTIVITY_IDS:
        base = bias.get(act_id, 2)
        val = max(0, min(cfg.MAX_PER_ACTIVITY, base + random.randint(-1, 1)))
        alloc[act_id] = val
    total = sum(alloc.values())
    while total > cfg.MAX_POINTS:
        candidates = [a for a in cfg.ACTIVITY_IDS if alloc[a] > 0]
        if not candidates:
            break
        a = random.choice(candidates)
        alloc[a] -= 1
        total -= 1
    return alloc


@app.post("/api/admin/simulate")
async def simulate_teams(_: bool = Depends(require_admin)):
    """Create 7 fake teams with varied strategies and auto-submit them."""
    game["mode"] = "game"
    game["phase"] = "playing"
    if game["round"] == 0:
        game["round"] = 1
    game["round_start_time"] = time.time()

    for i, name in enumerate(FAKE_TEAM_NAMES):
        existing = any(t["name"].lower() == name.lower() for t in game["teams"].values())
        if existing:
            continue
        team = new_team(name)
        strategy = FAKE_STRATEGIES[i % len(FAKE_STRATEGIES)]
        team["current_allocation"] = _make_allocation(strategy["bias"])
        team["current_segment"] = strategy["segment"]
        team["submitted"] = True
        game["teams"][team["id"]] = team

    await send_state_update()
    return {"ok": True, "teams": len(game["teams"])}


@app.get("/api/admin/canvases")
async def get_all_canvases(_: bool = Depends(require_admin)):
    """Return all team canvases for the reveal overlay."""
    canvases = []
    for tid, t in game["teams"].items():
        if t["current_allocation"]:
            canvases.append({
                "team_id": tid,
                "name": t["name"],
                "allocation": t["current_allocation"],
                "segment": t["current_segment"],
                "score": t["cumulative_revenue"],
            })
    return {"canvases": canvases, "activities": cfg.ACTIVITIES}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------


@app.websocket("/ws/{team_id}")
async def team_websocket(websocket: WebSocket, team_id: str):
    await websocket.accept()
    if team_id == "admin":
        token = websocket.cookies.get("admin_token")
        if not token or not hmac.compare_digest(token, _admin_token()):
            await websocket.close(code=4401)
            return
        admin_connections.append(websocket)
        await websocket.send_json({"type": "state_update", "data": get_admin_state()})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in admin_connections:
                admin_connections.remove(websocket)
    elif team_id == "presenter":
        token = websocket.cookies.get("admin_token")
        if not token or not hmac.compare_digest(token, _admin_token()):
            await websocket.close(code=4401)
            return
        presenter_connections.append(websocket)
        await websocket.send_json({"type": "state_update", "data": get_admin_state()})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in presenter_connections:
                presenter_connections.remove(websocket)
    elif team_id.startswith("anon_"):
        anon_connections[team_id] = websocket
        init_state = {**get_public_state(), "your_warmup": _get_anon_warmup(team_id)}
        await websocket.send_json({"type": "state_update", "data": init_state})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            anon_connections.pop(team_id, None)
    else:
        connections[team_id] = websocket
        init_state = {**get_public_state(), **get_team_private_state(team_id)}
        await websocket.send_json({"type": "state_update", "data": init_state})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            connections.pop(team_id, None)


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    print("\n  Strategy Canvas Arena")
    print("  =====================")
    print("  Team view:  http://localhost:8080")
    print("  Admin view: http://localhost:8080/admin\n")
    uvicorn.run(app, host="0.0.0.0", port=8080)
