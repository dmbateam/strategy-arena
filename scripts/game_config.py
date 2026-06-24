"""
Game configuration for Strategy Canvas Arena.
All tunable parameters in one place.
"""

import os

# --- Activities (Strategy Canvas axes) ---
ACTIVITIES = [
    {"id": "ai_quality", "name": "AI Quality", "description": "How good the AI output is"},
    {"id": "ease_of_use", "name": "Ease of Use", "description": "Simplicity and onboarding"},
    {"id": "customization", "name": "Customization", "description": "Control and flexibility"},
    {"id": "integrations", "name": "Integrations", "description": "Works with Figma, Slack, Notion..."},
    {"id": "community", "name": "Community", "description": "Templates, shared assets, marketplace"},
    {"id": "support", "name": "Support", "description": "Human support and onboarding"},
    {"id": "privacy", "name": "Privacy", "description": "On-device processing, SOC2, no data sharing"},
]

ACTIVITY_IDS = [a["id"] for a in ACTIVITIES]

# --- Budget ---
MAX_POINTS = 20
MAX_PER_ACTIVITY = 5

# --- Customer Segments ---
SEGMENTS = {
    "freelancers": {
        "name": "Freelancers",
        "description": "Independent designers who want fast, affordable tools",
        "market_share": 0.40,
        "willingness_to_pay": 30,  # $/month base
        "weights": {
            "ai_quality": 2,
            "ease_of_use": 5,
            "customization": 1,
            "integrations": 2,
            "community": 4,
            "support": 1,
            "privacy": 1,
        },
        "price_sensitivity": 0.8,  # high = very price sensitive
    },
    "enterprise": {
        "name": "Enterprise Teams",
        "description": "Large design teams needing security and collaboration",
        "market_share": 0.35,
        "willingness_to_pay": 120,  # $/month base
        "weights": {
            "ai_quality": 2,
            "ease_of_use": 2,
            "customization": 3,
            "integrations": 4,
            "community": 1,
            "support": 4,
            "privacy": 5,
        },
        "price_sensitivity": 0.2,  # low = not very price sensitive
    },
    "students": {
        "name": "Design Students",
        "description": "Learners who want powerful tools at low cost",
        "market_share": 0.25,
        "willingness_to_pay": 15,  # $/month base
        "weights": {
            "ai_quality": 4,
            "ease_of_use": 4,
            "customization": 1,
            "integrations": 1,
            "community": 3,
            "support": 1,
            "privacy": 1,
        },
        "price_sensitivity": 0.9,  # very price sensitive
    },
}

# --- Market Simulation Parameters ---
TOTAL_MARKET_CUSTOMERS = 10000
DIVERGENCE_BONUS = 0.15  # 15% bonus for unique positioning
FOCUS_BONUS = 0.10  # 10% bonus for sticking with same segment

# --- Market Shock ---
MARKET_SHOCK = {
    "headline": "BREAKING: EU AI Regulation passed — strict data rules now apply to all AI tools",
    "description": "Privacy is now a top concern for ALL customer segments. Teams that invested in Privacy have an advantage.",
    "weight_changes": {
        "freelancers": {"privacy": 4},    # was 1 → now 4
        "enterprise": {"privacy": 5},     # stays 5 (already high)
        "students": {"privacy": 3},       # was 1 → now 3
    },
}

# --- Game Settings ---
TOTAL_ROUNDS = 3
ROUND_DURATION_SECONDS = 420  # 7 min per round

# --- Warm-up Activities ---
WARMUP_ACTIVITIES = [
    {
        "id": "touchpoints",
        "type": "dot_vote",
        "title": "My touch-points with Biz Strategy",
        "subtitle": "Select all that apply to you",
        "options": [
            "I've watched the d.MBA content",
            "I've had to make trade-off decisions between competing strategic priorities",
            "I've led or contributed to developing a strategy for my business or company",
            "I've been involved in strategic planning cycles or annual strategy reviews",
        ],
    },
    {
        "id": "aspiration",
        "type": "open_choice",
        "title": "#1 benefit I hope to get from mastering Business Strategy",
        "subtitle": "Pick one, or write your own",
        "options": [
            "Apply strategic frameworks in my work",
            "Make better business decisions",
            "Communicate strategy to stakeholders",
            "Connect design to business outcomes",
            "Grow my business or career",
            "Have more business impact",
            "Understand competitive positioning",
            "Structure my strategic thinking",
        ],
    },
    {
        "id": "quiz_tradeoff",
        "type": "quiz_yesno",
        "title": "Pop Quiz 1: Is it a trade-off?",
        "subtitle": "For each statement, decide: is this a strategic trade-off?",
        "questions": [
            {
                "statement": "We'll ship faster and cheaper.",
                "answer": False,
                "explanation": "Two positives with no visible sacrifice — where's the 'instead of'?",
            },
            {
                "statement": "We'll make our revenue from data instead of charging customers.",
                "answer": True,
                "explanation": "Choosing one revenue model means deliberately giving up another — that's a strategic trade-off.",
            },
            {
                "statement": "We'll enter five new markets this quarter.",
                "answer": False,
                "explanation": "This is ambition or a goal, not a trade-off. Where's the sacrifice?",
            },
            {
                "statement": "We teach business specifically for designers.",
                "answer": True,
                "explanation": "Choosing a niche audience means intentionally narrowing who you serve.",
            },
            {
                "statement": "We'll only sell online.",
                "answer": True,
                "explanation": "Giving up physical retail for online efficiency — a clear strategic choice.",
            },
            {
                "statement": "We'll improve onboarding.",
                "answer": False,
                "explanation": "This is a UX improvement, not a hard strategic choice — no visible sacrifice.",
            },
        ],
    },
    {
        "id": "quiz_spot",
        "type": "quiz_freetext",
        "title": "Pop Quiz 2: Spot the trade-off",
        "subtitle": "What is each company giving up to gain its advantage?",
        "questions": [
            {
                "company": "Ryanair",
                "prompt": "Keeps prices low by removing...",
                "answer": "Comfort and convenience — no assigned seating, no free checked luggage, no complimentary meals, minimal customer service.",
            },
            {
                "company": "Tesla",
                "prompt": "Sells directly to customers through its own stores, giving up...",
                "answer": "The traditional dealership network — no franchise partners, no third-party sales, but complete control over the brand experience.",
            },
            {
                "company": "IKEA",
                "prompt": "Keeps costs down by locating stores...",
                "answer": "In suburban outskirts — cheaper land and larger showrooms, but customers must travel further from city centres.",
            },
            {
                "company": "citizenM",
                "prompt": "Offers affordable luxury hotels but gives up...",
                "answer": "Large rooms, room service, concierge, and extensive staff — compact tech-driven rooms with self-service check-in.",
            },
        ],
    },
]

# --- Admin auth (set ADMIN_PASSWORD in env for production) ---
ADMIN_PASSWORD = (os.environ.get("ADMIN_PASSWORD") or "arena").strip() or "arena"
ADMIN_SECRET = os.environ.get("ADMIN_SECRET", "strategy-arena-secret")
