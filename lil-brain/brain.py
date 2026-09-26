"""
Lil Brain - the assistant's local memory and reasoning.

Everything the assistant knows about you lives in data/brain.json on your own
computer. This module loads/saves that file safely, and contains the
"What now?" engine, habit streak maths, rewards, and the offline coach that
answers chat messages when no AI service is configured.
"""

import copy
import datetime as dt
import json
import os
import re
import shutil
import threading
import uuid

SCHEMA_VERSION = 1

BLOCK_TYPES = {
    "focus": ("🎯", "Focus work"),
    "learning": ("📚", "Learning"),
    "health": ("💪", "Health"),
    "rest": ("🌿", "Rest"),
    "meal": ("🍽️", "Meal"),
    "admin": ("🗂️", "Admin"),
    "social": ("💬", "Social"),
    "sleep": ("😴", "Sleep"),
    "other": ("✨", "Other"),
}
DEEP_TYPES = {"focus", "learning"}
ENERGY_LEVELS = ("high", "normal", "tired")
FLAGS = ("short", "behind", "overwhelmed")
AI_MODES = ("offline", "claude", "ollama")
CLAUDE_MODELS = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5")

LEVEL_TITLES = [
    "Seedling", "Sprout", "Sapling", "Climber", "Trailblazer",
    "Achiever", "Champion", "Master", "Legend", "Lil Brain Sage",
]

MILESTONES = (3, 7, 14, 21, 30, 50, 75, 100, 150, 200, 365)


def new_id():
    return uuid.uuid4().hex[:10]


def _block(start, end, title, btype):
    return {"id": new_id(), "start": start, "end": end, "title": title,
            "type": btype, "days": []}


def default_brain():
    """The example brain a brand-new user starts with (they can edit it all)."""
    today = dt.date.today().isoformat()
    return {
        "version": SCHEMA_VERSION,
        "onboarded": False,
        "profile": {"name": "", "about": ""},
        "goals": [
            {"id": new_id(), "title": "Learn a new skill", "why": "Grow my career and confidence",
             "next_step": "Watch one lesson and write 3 notes", "priority": 1, "created": today},
            {"id": new_id(), "title": "Get healthier and more energetic", "why": "So I feel good every day",
             "next_step": "Go for a 20-minute walk", "priority": 2, "created": today},
            {"id": new_id(), "title": "Keep my space and life organised", "why": "A calm space means a calm mind",
             "next_step": "Clear my desk for 10 minutes", "priority": 3, "created": today},
        ],
        "routine": [
            _block("07:00", "07:30", "Wake up, water & stretch", "health"),
            _block("07:30", "08:00", "Breakfast", "meal"),
            _block("09:00", "11:00", "Deep focus work", "focus"),
            _block("11:00", "11:15", "Break & short walk", "rest"),
            _block("11:15", "13:00", "Work / study", "focus"),
            _block("13:00", "14:00", "Lunch & recharge", "meal"),
            _block("14:00", "16:30", "Work / study", "focus"),
            _block("16:30", "17:00", "Admin, email & messages", "admin"),
            _block("18:00", "18:45", "Exercise", "health"),
            _block("19:30", "20:30", "Dinner & family time", "social"),
            _block("21:30", "22:30", "Wind down & read", "rest"),
            _block("22:30", "06:30", "Sleep", "sleep"),
        ],
        "habits": [
            {"id": new_id(), "name": "Drink 8 glasses of water", "emoji": "💧", "minutes": 5, "history": [], "created": today},
            {"id": new_id(), "name": "Move for 20 minutes", "emoji": "🚶", "minutes": 20, "history": [], "created": today},
            {"id": new_id(), "name": "Read 10 pages", "emoji": "📖", "minutes": 15, "history": [], "created": today},
            {"id": new_id(), "name": "5 minutes of calm", "emoji": "🧘", "minutes": 5, "history": [], "created": today},
        ],
        "state": {"energy": "normal", "flags": [], "date": ""},
        "memories": [],
        "conversations": [],
        "sessions": [],
        "settings": {
            "ai_mode": "offline",
            "claude_model": "claude-opus-5",
            "ollama_url": "http://localhost:11434",
            "ollama_model": "llama3.2",
            "focus_minutes": 25,
            "sound": True,
            "celebrations": True,
            "phone_access": False,
        },
    }


# --------------------------------------------------------------------------
# Time helpers
# --------------------------------------------------------------------------

class Now:
    """The user's local 'now' (sent by their browser, so phones work too)."""

    def __init__(self, when=None):
        self.dt = when or dt.datetime.now()
        self.date = self.dt.date()
        self.iso = self.date.isoformat()
        self.minutes = self.dt.hour * 60 + self.dt.minute
        self.weekday = self.dt.weekday()  # Monday = 0

    @classmethod
    def parse(cls, value):
        if isinstance(value, str) and value:
            try:
                return cls(dt.datetime.fromisoformat(value[:19]))
            except ValueError:
                pass
        return cls()

    @property
    def label(self):
        return fmt_minutes(self.minutes)

    @property
    def part_of_day(self):
        h = self.dt.hour
        if 5 <= h < 12:
            return "morning"
        if 12 <= h < 17:
            return "afternoon"
        if 17 <= h < 22:
            return "evening"
        return "night"


def to_minutes(hhmm):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(hhmm or ""))
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return h * 60 + mi


def fmt_minutes(total):
    total %= 1440
    h, m = divmod(total, 60)
    suffix = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{m:02d} {suffix}"


def block_span(block):
    start = to_minutes(block.get("start"))
    end = to_minutes(block.get("end"))
    if start is None:
        return None, None
    if end is None or end == start:
        end = (start + 30) % 1440
    return start, end


def block_runs_on(block, weekday):
    days = block.get("days") or []
    return not days or weekday in days


def block_is_active(block, now):
    start, end = block_span(block)
    if start is None:
        return False
    m = now.minutes
    if end > start:
        return start <= m < end and block_runs_on(block, now.weekday)
    # Overnight block (e.g. 22:30 - 06:30)
    if m >= start:
        return block_runs_on(block, now.weekday)
    if m < end:
        return block_runs_on(block, (now.weekday - 1) % 7)
    return False


def minutes_left(block, now):
    start, end = block_span(block)
    return (end - now.minutes) % 1440 or 1440


def todays_blocks(data, now):
    blocks = [b for b in data.get("routine", []) if block_runs_on(b, now.weekday) and to_minutes(b.get("start")) is not None]
    return sorted(blocks, key=lambda b: to_minutes(b["start"]))


def current_block(data, now):
    active = [b for b in data.get("routine", []) if block_is_active(b, now)]
    if not active:
        return None
    # If blocks overlap, prefer the one that started most recently.
    return min(active, key=lambda b: (now.minutes - to_minutes(b["start"])) % 1440)


def next_block(data, now):
    upcoming = [b for b in todays_blocks(data, now) if to_minutes(b["start"]) > now.minutes]
    return upcoming[0] if upcoming else None


def block_label(block):
    start, end = block_span(block)
    return f"{fmt_minutes(start)} – {fmt_minutes(end)}"


# --------------------------------------------------------------------------
# Habits, streaks & rewards
# --------------------------------------------------------------------------

def _dates(history):
    out = set()
    for d in history or []:
        try:
            out.add(dt.date.fromisoformat(d))
        except (TypeError, ValueError):
            continue
    return out


def current_streak(history, today):
    days = _dates(history)
    if today in days:
        cursor = today
    elif today - dt.timedelta(days=1) in days:
        cursor = today - dt.timedelta(days=1)
    else:
        return 0
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= dt.timedelta(days=1)
    return streak


def best_streak(history):
    days = sorted(_dates(history))
    best = run = 0
    prev = None
    for d in days:
        run = run + 1 if prev and d - prev == dt.timedelta(days=1) else 1
        best = max(best, run)
        prev = d
    return best


def habit_view(habit, now):
    today = now.date
    history = _dates(habit.get("history"))
    week = []
    for i in range(6, -1, -1):
        d = today - dt.timedelta(days=i)
        week.append({"date": d.isoformat(), "done": d in history, "label": d.strftime("%a")[0]})
    view = dict(habit)
    view.update({
        "done_today": today in history,
        "streak": current_streak(habit.get("history"), today),
        "best": best_streak(habit.get("history")),
        "total": len(history),
        "week": week,
    })
    view.pop("history", None)
    return view


def _had_perfect_day(habits):
    if not habits:
        return False
    common = _dates(habits[0].get("history"))
    for h in habits[1:]:
        common &= _dates(h.get("history"))
    return bool(common)


def compute_stats(data, now):
    habits = data.get("habits", [])
    sessions = data.get("sessions", [])
    checkins = sum(len(_dates(h.get("history"))) for h in habits)
    focus_minutes = sum(int(s.get("minutes") or 0) for s in sessions)
    points = checkins * 10 + focus_minutes
    level = 1 + points // 150
    into_level = points % 150
    streaks = [current_streak(h.get("history"), now.date) for h in habits] or [0]
    bests = [best_streak(h.get("history")) for h in habits] or [0]
    top_best = max(bests + streaks)
    today_sessions = [s for s in sessions if s.get("date") == now.iso]
    badges = [
        ("first-step", "🌱", "First Step", "Complete a habit for the first time", checkins >= 1),
        ("on-a-roll", "🔥", "On a Roll", "Reach a 3-day streak", top_best >= 3),
        ("week-warrior", "🗓️", "Week Warrior", "Reach a 7-day streak", top_best >= 7),
        ("fortnight", "⚡", "Unstoppable", "Reach a 14-day streak", top_best >= 14),
        ("habit-hero", "🏆", "Habit Hero", "Reach a 30-day streak", top_best >= 30),
        ("focus-starter", "⏱️", "Focus Starter", "Finish your first focus session", len(sessions) >= 1),
        ("deep-worker", "🧠", "Deep Worker", "Finish 10 focus sessions", len(sessions) >= 10),
        ("time-lord", "⌛", "Time Master", "Focus for 10 hours in total", focus_minutes >= 600),
        ("perfect-day", "🌟", "Perfect Day", "Tick off every habit in one day", _had_perfect_day(habits)),
    ]
    return {
        "points": points,
        "level": level,
        "level_title": LEVEL_TITLES[min(level - 1, len(LEVEL_TITLES) - 1)],
        "level_progress": into_level,
        "level_size": 150,
        "checkins": checkins,
        "focus_minutes": focus_minutes,
        "focus_minutes_today": sum(int(s.get("minutes") or 0) for s in today_sessions),
        "sessions_today": len(today_sessions),
        "habits_done_today": sum(1 for h in habits if now.iso in (h.get("history") or [])),
        "habits_total": len(habits),
        "badges": [{"id": b[0], "emoji": b[1], "name": b[2], "how": b[3], "earned": bool(b[4])} for b in badges],
    }


# --------------------------------------------------------------------------
# State (energy + quick status toggles)
# --------------------------------------------------------------------------

def effective_state(data, now):
    """Status toggles only last for the day they were set."""
    state = data.get("state") or {}
    if state.get("date") != now.iso:
        return {"energy": "normal", "flags": [], "date": now.iso}
    return {
        "energy": state.get("energy") if state.get("energy") in ENERGY_LEVELS else "normal",
        "flags": [f for f in state.get("flags", []) if f in FLAGS],
        "date": now.iso,
    }


def apply_state_change(data, now, energy=None, flags_on=(), flags_off=(), toggle=None, reset=False):
    state = effective_state(data, now)
    if reset:
        state = {"energy": "normal", "flags": [], "date": now.iso}
    if energy in ENERGY_LEVELS:
        state["energy"] = energy
    flags = [f for f in state["flags"]]
    for f in flags_on:
        if f in FLAGS and f not in flags:
            flags.append(f)
    for f in flags_off:
        if f in flags:
            flags.remove(f)
    if toggle in FLAGS:
        if toggle in flags:
            flags.remove(toggle)
        else:
            flags.append(toggle)
    state["flags"] = flags
    data["state"] = state
    return state


def describe_state(state):
    bits = []
    if state["energy"] == "high":
        bits.append("high energy")
    elif state["energy"] == "tired":
        bits.append("tired")
    if "short" in state["flags"]:
        bits.append("only has about 15 minutes")
    if "behind" in state["flags"]:
        bits.append("behind schedule")
    if "overwhelmed" in state["flags"]:
        bits.append("feeling overwhelmed")
    return ", ".join(bits) if bits else "normal energy, nothing special going on"


# --------------------------------------------------------------------------
# The "What now?" engine
# --------------------------------------------------------------------------

def _goal_last_worked(data):
    last = {}
    for s in data.get("sessions", []):
        gid = s.get("goal_id")
        if gid and s.get("date"):
            last[gid] = max(last.get(gid, ""), s["date"])
    return last


def _cap(minutes, state, focus_default):
    if "overwhelmed" in state["flags"]:
        minutes = min(minutes, 10)
    if "short" in state["flags"]:
        minutes = min(minutes, 15)
    if state["energy"] == "tired":
        minutes = min(minutes, 15)
    return max(1, min(minutes, 90 if state["energy"] == "high" else max(focus_default, 5)))


def what_now(data, now, skip=0, exclude=()):
    """Pick ONE clear action for right now.

    `skip` walks to the next-best option; `exclude` hides titles already done today.
    """
    state = effective_state(data, now)
    energy, flags = state["energy"], state["flags"]
    focus_default = int(data.get("settings", {}).get("focus_minutes") or 25)
    deep_minutes = 50 if energy == "high" else focus_default
    cur = current_block(data, now)
    nxt = next_block(data, now)
    candidates = []

    def add(score, title, detail, minutes, emoji, kind, reasons, **extra):
        candidates.append(dict(score=score, title=title, detail=detail,
                               minutes=_cap(minutes, state, focus_default) if minutes else 0,
                               emoji=emoji, kind=kind, reasons=reasons, **extra))

    energy_reason = {
        "high": "You're feeling ⚡ high energy — a great time for hard, important work.",
        "tired": "You're 😴 tired, so I'm keeping this light and short.",
    }.get(energy)
    flag_reasons = {
        "short": "You've only got ⏱️ about 15 minutes, so this fits the gap.",
        "behind": "You're 🏃 behind schedule — focusing only on what matters most.",
        "overwhelmed": "You're feeling overwhelmed 💛 — one tiny step is enough.",
    }

    def with_state(reasons):
        out = list(reasons)
        if energy_reason:
            out.append(energy_reason)
        out.extend(flag_reasons[f] for f in flags)
        return out

    late = now.minutes >= 23 * 60 or now.minutes < 5 * 60

    # 1. Whatever the routine says right now.
    if cur:
        btype = cur.get("type", "other")
        emoji = BLOCK_TYPES.get(btype, BLOCK_TYPES["other"])[0]
        left = minutes_left(cur, now)
        ends = fmt_minutes(block_span(cur)[1])
        base = f"It's {now.label} and your routine says “{cur['title']}” until {ends}."
        if btype == "sleep":
            add(95 if energy != "high" else 80, "Time to sleep 😴",
                "Put the screen away, dim the lights and rest. Tomorrow-you will thank you.",
                0, "😴", "sleep", with_state([base, "Good sleep is the #1 performance booster."]))
        else:
            score = 60
            if btype in DEEP_TYPES:
                score += {"high": 20, "tired": -25}.get(energy, 0)
                score += 25 if "behind" in flags else 0
                score -= 35 if "overwhelmed" in flags else 0
                score -= 10 if "short" in flags else 0
                minutes = min(left, deep_minutes)
                detail = "Give it one focused block of {m} minutes. Phone away, one tab open."
            elif btype in ("rest", "meal", "health"):
                score += 20 if energy == "tired" else 0
                score += 15 if "overwhelmed" in flags else 0
                score -= 10 if "behind" in flags and btype == "rest" else 0
                minutes = min(left, 60)
                detail = "Honour this part of your routine — it keeps the rest of your day working."
            else:
                score += 10 if "behind" in flags else 0
                minutes = min(left, focus_default)
                detail = "Batch it: do the most important bits first, and stop when the timer rings."
            item_min = _cap(minutes, state, focus_default)
            add(score, cur["title"], detail.replace("{m}", str(item_min)), minutes, emoji,
                "routine", with_state([base]), block_id=cur["id"])

    # 2. Getting ready for what's next.
    if nxt:
        gap = to_minutes(nxt["start"]) - now.minutes
        if gap <= 15:
            add(45 + (20 if "behind" in flags else 0), f"Get ready for “{nxt['title']}”",
                f"It starts at {fmt_minutes(to_minutes(nxt['start']))}. Wrap up, grab water, and set yourself up.",
                max(gap, 3), "🧭", "prepare", with_state([f"“{nxt['title']}” begins in {gap} minutes."]),
                block_id=nxt["id"])

    # 3. Habits not done yet today.
    for h in data.get("habits", []):
        if now.iso in (h.get("history") or []):
            continue
        streak = current_streak(h.get("history"), now.date)
        score = 38
        score += 20 if "short" in flags else 0
        score += 10 if energy == "tired" else 0
        score += 15 if "overwhelmed" in flags else 0
        score += 12 if now.minutes >= 18 * 60 else 0
        score += 15 if streak >= 2 else 0
        score -= 15 if "behind" in flags else 0
        if streak:
            reason = f"You have a {streak}-day streak on this — don't break the chain! 🔥"
        else:
            reason = "A quick win builds momentum for everything else."
        add(score, f"{h.get('emoji', '✅')} {h['name']}",
            "Do it now, then tap it on your habit board to bank the streak.",
            int(h.get("minutes") or 10), h.get("emoji", "✅"), "habit", with_state([reason]), habit_id=h["id"])

    # 4. Move a goal forward.
    last = _goal_last_worked(data)
    for g in data.get("goals", []):
        prio = int(g.get("priority") or 2)
        score = 52 - 9 * (prio - 1)
        last_day = last.get(g["id"])
        if last_day:
            try:
                idle = (now.date - dt.date.fromisoformat(last_day)).days
            except ValueError:
                idle = 7
        else:
            idle = 7
        score += min(idle, 10) * 2
        score += {"high": 22, "tired": -22}.get(energy, 0)
        score -= 28 if "overwhelmed" in flags else 0
        score -= 12 if "behind" in flags and cur else 0
        score += 8 if cur and cur.get("type") in DEEP_TYPES else 0
        score -= 20 if late else 0
        step = (g.get("next_step") or "").strip()
        reasons = [f"“{g['title']}” is one of your {'top ' if prio == 1 else ''}goals."]
        if g.get("why"):
            reasons.append(f"Why it matters to you: {g['why']}")
        if cur and cur.get("type") in DEEP_TYPES:
            reasons.insert(0, f"Your routine has “{cur['title']}” right now — the perfect slot for this.")
        if last_day is None:
            reasons.append("You haven't logged a focus session on it yet.")
        elif idle >= 2:
            reasons.append(f"It hasn't had attention for {idle} days.")
        add(score, f"Move “{g['title']}” forward",
            f"Next step: {step}" if step else "Pick the smallest possible next step and start it — just begin.",
            deep_minutes, "🚀", "goal", with_state(reasons), goal_id=g["id"])

    # 5. Recovery & reset moves.
    if "overwhelmed" in flags:
        add(92, "Brain dump, then pick ONE thing",
            "Write everything on your mind on paper. Circle the single smallest task. Do only that.",
            10, "📝", "reset", with_state(["Getting it out of your head lowers the noise instantly."]))
        add(85, "5-minute breathing reset",
            "Breathe in for 4, hold for 4, out for 6. Shoulders down. Then come back and tap What now? again.",
            5, "🫧", "reset", with_state(["Calming your body first makes every next step easier."]))
    if energy == "tired" and not late:
        add(70, "Recharge: 15-minute power rest or walk",
            "Step away from screens. A short walk, water, or eyes closed — then reassess.",
            15, "🔋", "reset", with_state(["Pushing through fatigue usually costs more time than a short break."]))
    if "behind" in flags:
        add(66 if not cur else 50, "Triage your day in 5 minutes",
            "List what's left today. Keep the 1–2 true must-dos, move the rest to tomorrow. Guilt-free.",
            5, "✂️", "reset", with_state(["When you're behind, cutting is faster than rushing."]))
    if late and not cur:
        add(88, "Wind down for the night",
            "It's late. Lights low, screens off, maybe read a few pages. Sleep is part of the plan.",
            0, "🌙", "sleep", with_state([f"It's {now.label} — rest now so tomorrow goes well."]))

    add(8, "Plan your next hour", "Jot down the one thing that would make the next hour a win, then start it.",
        5, "🗺️", "plan", with_state(["When nothing is scheduled, a tiny plan beats drifting."]))

    candidates.sort(key=lambda c: -c["score"])
    remaining = [c for c in candidates if c["title"] not in set(exclude or ())]
    candidates = remaining or candidates
    pick = dict(candidates[skip % len(candidates)])
    pick.update({
        "index": skip % len(candidates),
        "total": len(candidates),
        "time_label": now.label,
        "part_of_day": now.part_of_day,
        "state": state,
        "current_block": _block_brief(cur),
        "next_block": _block_brief(nxt),
    })
    pick.pop("score", None)
    return pick


def _block_brief(block):
    if not block:
        return None
    btype = block.get("type", "other")
    return {"id": block["id"], "title": block["title"], "type": btype,
            "emoji": BLOCK_TYPES.get(btype, BLOCK_TYPES["other"])[0], "time": block_label(block)}


# --------------------------------------------------------------------------
# Validation of things typed in the Settings panel
# --------------------------------------------------------------------------

def _text(value, limit=300):
    return str(value or "").strip()[:limit]


def _hhmm(value):
    m = to_minutes(value)
    return f"{m // 60:02d}:{m % 60:02d}" if m is not None else None


def clean_goals(goals):
    out = []
    for g in goals or []:
        if not isinstance(g, dict) or not _text(g.get("title")):
            continue
        try:
            prio = min(3, max(1, int(g.get("priority") or 2)))
        except (TypeError, ValueError):
            prio = 2
        out.append({"id": _text(g.get("id"), 40) or new_id(), "title": _text(g.get("title"), 160),
                    "why": _text(g.get("why")), "next_step": _text(g.get("next_step")),
                    "priority": prio, "created": _text(g.get("created"), 10) or dt.date.today().isoformat()})
    return out[:50]


def clean_routine(blocks):
    out = []
    for b in blocks or []:
        if not isinstance(b, dict) or not _text(b.get("title")):
            continue
        start = _hhmm(b.get("start"))
        if not start:
            continue
        end = _hhmm(b.get("end")) or start
        if end == start:
            s = to_minutes(start) + 30
            end = f"{(s // 60) % 24:02d}:{s % 60:02d}"
        days = sorted({int(d) for d in (b.get("days") or []) if str(d).isdigit() and 0 <= int(d) <= 6})
        btype = b.get("type") if b.get("type") in BLOCK_TYPES else "other"
        out.append({"id": _text(b.get("id"), 40) or new_id(), "start": start, "end": end,
                    "title": _text(b.get("title"), 120), "type": btype, "days": days if len(days) < 7 else []})
    out.sort(key=lambda b: to_minutes(b["start"]))
    return out[:80]


def clean_habits(habits, existing):
    history_by_id = {h["id"]: h.get("history", []) for h in existing or []}
    created_by_id = {h["id"]: h.get("created") for h in existing or []}
    out = []
    for h in habits or []:
        if not isinstance(h, dict) or not _text(h.get("name")):
            continue
        hid = _text(h.get("id"), 40) or new_id()
        try:
            minutes = min(180, max(1, int(h.get("minutes") or 10)))
        except (TypeError, ValueError):
            minutes = 10
        out.append({"id": hid, "name": _text(h.get("name"), 100), "emoji": _text(h.get("emoji"), 8) or "✅",
                    "minutes": minutes, "history": list(history_by_id.get(hid, [])),
                    "created": created_by_id.get(hid) or dt.date.today().isoformat()})
    return out[:30]


def clean_settings(new, current):
    s = dict(current)
    if new.get("ai_mode") in AI_MODES:
        s["ai_mode"] = new["ai_mode"]
    if new.get("claude_model") in CLAUDE_MODELS:
        s["claude_model"] = new["claude_model"]
    if "ollama_url" in new:
        url = _text(new.get("ollama_url"), 200)
        if re.match(r"^https?://[^\s]+$", url):
            s["ollama_url"] = url.rstrip("/")
    if "ollama_model" in new and _text(new.get("ollama_model"), 80):
        s["ollama_model"] = _text(new.get("ollama_model"), 80)
    if "focus_minutes" in new:
        try:
            s["focus_minutes"] = min(120, max(5, int(new["focus_minutes"])))
        except (TypeError, ValueError):
            pass
    for key in ("sound", "celebrations", "phone_access"):
        if key in new:
            s[key] = bool(new[key])
    return s


def clean_memories(memories):
    out = []
    for m in memories or []:
        if isinstance(m, dict) and _text(m.get("text")):
            out.append({"id": _text(m.get("id"), 40) or new_id(), "text": _text(m.get("text"), 400),
                        "date": _text(m.get("date"), 10) or dt.date.today().isoformat()})
    return out[-200:]


def add_memory(data, text, now):
    text = _text(text, 400).rstrip(".")
    if not text:
        return None
    existing = {m["text"].lower() for m in data.get("memories", [])}
    if text.lower() in existing:
        return text
    data.setdefault("memories", []).append({"id": new_id(), "text": text, "date": now.iso})
    data["memories"] = data["memories"][-200:]
    return text


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------

class Brain:
    """Thread-safe JSON storage with atomic writes and daily backups."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.path = os.path.join(data_dir, "brain.json")
        self.backup_dir = os.path.join(data_dir, "backups")
        self.lock = threading.RLock()
        os.makedirs(data_dir, exist_ok=True)
        self.data = self._load()

    def _load(self):
        if not os.path.exists(self.path):
            data = default_brain()
            self._write(data)
            return data
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("brain.json is not an object")
        except (OSError, ValueError) as exc:
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            broken = os.path.join(self.data_dir, f"brain.broken-{stamp}.json")
            shutil.copyfile(self.path, broken)
            print(f"[lil brain] brain.json could not be read ({exc}); saved a copy to {broken} and started fresh.")
            data = default_brain()
            self._write(data)
            return data
        return self._migrate(data)

    def _migrate(self, data):
        base = default_brain()
        for key, value in base.items():
            if key not in data:
                data[key] = value if key not in ("goals", "routine", "habits") else []
        for key, value in base["settings"].items():
            data["settings"].setdefault(key, value)
        data["version"] = SCHEMA_VERSION
        return data

    def _write(self, data):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def save(self):
        with self.lock:
            self._backup()
            self._write(self.data)

    def _backup(self):
        """Keep one snapshot per day for the last 14 days."""
        if not os.path.exists(self.path):
            return
        os.makedirs(self.backup_dir, exist_ok=True)
        target = os.path.join(self.backup_dir, f"brain-{dt.date.today().isoformat()}.json")
        if not os.path.exists(target):
            shutil.copyfile(self.path, target)
            snaps = sorted(n for n in os.listdir(self.backup_dir) if n.startswith("brain-"))
            for old in snaps[:-14]:
                try:
                    os.remove(os.path.join(self.backup_dir, old))
                except OSError:
                    pass

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def replace(self, data):
        with self.lock:
            self.data = self._migrate(data)
            self.save()


# --------------------------------------------------------------------------
# Chat helpers shared by every AI mode
# --------------------------------------------------------------------------

CRISIS_RE = re.compile(
    r"\b(suicid\w*|kill (my ?self|me)|end (my|it all)|end my life|self[- ]?harm|hurt(ing)? myself|"
    r"don'?t want to (live|be alive|exist)|want to die|better off dead)\b", re.I)


def detect_state_change(message):
    """Spot how the user feels in a chat message so the brain can adapt."""
    t = message.lower()
    change = {"energy": None, "on": [], "off": []}
    if re.search(r"\b(overwhelm\w*|too much (to do|on my plate)|drowning|stressed( out)?|freaking out|panick?\w*|anxious)\b", t):
        change["on"].append("overwhelmed")
    if re.search(r"\b(tired|exhausted|sleepy|drained|no energy|low energy|burn(ed|t) out|wiped)\b", t):
        change["energy"] = "tired"
    elif re.search(r"\b(energi[sz]ed|pumped|motivated|high energy|full of energy|ready to go|let'?s go|fired up)\b", t):
        change["energy"] = "high"
    if re.search(r"\b(behind( schedule)?|running late|late on|fell behind|falling behind|missed my)\b", t):
        change["on"].append("behind")
    if re.search(r"\b(only (have |got )?(\d{1,2}|a few|fifteen|ten|five|twenty) ?(min|minute)s?|got \d{1,2} ?min|short on time|quick break)\b", t):
        change["on"].append("short")
    if re.search(r"\b(feeling (better|good|great|calm)|calmer now|all good now)\b", t):
        change["off"].extend(["overwhelmed"])
    return change


REMEMBER_RE = re.compile(r"^\s*(?:please\s+)?(?:remember|note to self|don'?t forget)\s*(?:that|:|-)?\s*(.+)$", re.I | re.S)


def remember_request(message):
    m = REMEMBER_RE.match(message.strip())
    return m.group(1).strip() if m else None


TAG_TIMER_RE = re.compile(r"\[\[\s*timer\s*:\s*(\d{1,3})\s*(?:\|\s*([^\]]{0,80}))?\]\]", re.I)
TAG_REMEMBER_RE = re.compile(r"\[\[\s*remember\s*:\s*([^\]]{1,400})\]\]", re.I)


def extract_tags(reply):
    """Pull [[timer:..]] and [[remember:..]] actions out of an AI reply."""
    timer = None
    m = TAG_TIMER_RE.search(reply)
    if m:
        minutes = min(120, max(1, int(m.group(1))))
        timer = {"minutes": minutes, "label": (m.group(2) or "Focus session").strip()}
    remembers = [r.strip() for r in TAG_REMEMBER_RE.findall(reply)]
    clean = TAG_REMEMBER_RE.sub("", TAG_TIMER_RE.sub("", reply))
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    return clean, timer, remembers


def build_context(data, now, suggestion):
    """A plain-English summary of everything the brain knows, for the AI."""
    state = effective_state(data, now)
    p = data.get("profile", {})
    lines = [f"Current local time: {now.dt.strftime('%A %d %B %Y')}, {now.label} ({now.part_of_day})."]
    lines.append(f"User's name: {p.get('name') or 'not given yet'}.")
    if p.get("about"):
        lines.append(f"About the user (in their words): {p['about']}")
    lines.append(f"Current status: {describe_state(state)}.")
    lines.append("\nLONG-TERM GOALS (priority 1 = highest):")
    for g in sorted(data.get("goals", []), key=lambda g: g.get("priority", 2)):
        extra = "; ".join(x for x in [f"why: {g['why']}" if g.get("why") else "",
                                        f"next step: {g['next_step']}" if g.get("next_step") else ""] if x)
        lines.append(f"- [P{g.get('priority', 2)}] {g['title']}" + (f" ({extra})" if extra else ""))
    if not data.get("goals"):
        lines.append("- (none saved yet)")
    lines.append("\nTODAY'S ROUTINE:")
    cur = current_block(data, now)
    for b in todays_blocks(data, now):
        marker = "  <-- NOW" if cur and b["id"] == cur["id"] else ""
        lines.append(f"- {block_label(b)}: {b['title']} [{b.get('type')}]{marker}")
    if not data.get("routine"):
        lines.append("- (no routine saved yet)")
    lines.append("\nHABITS:")
    for h in data.get("habits", []):
        v = habit_view(h, now)
        lines.append(f"- {h.get('emoji', '')} {h['name']}: {'done today' if v['done_today'] else 'not done yet today'}, "
                     f"streak {v['streak']} days (best {v['best']})")
    stats = compute_stats(data, now)
    lines.append(f"\nFocus today: {stats['focus_minutes_today']} minutes in {stats['sessions_today']} timer sessions.")
    mems = data.get("memories", [])[-40:]
    if mems:
        lines.append("\nTHINGS THE USER ASKED YOU TO REMEMBER:")
        lines.extend(f"- {m['text']} (saved {m['date']})" for m in mems)
    if suggestion:
        lines.append(f"\nThe 'What now?' engine currently suggests: {suggestion['title']} — {suggestion['detail']} "
                     f"({suggestion['minutes']} min).")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Offline coach (works with no internet and no API key)
# --------------------------------------------------------------------------

def _hello(data):
    name = (data.get("profile") or {}).get("name")
    return f", {name}" if name else ""


def _suggest_line(s):
    mins = f" ({s['minutes']} min)" if s.get("minutes") else ""
    return f"**{s['title']}**{mins} — {s['detail']}"


def _remaining_plan(data, now):
    blocks = [b for b in todays_blocks(data, now)
              if (block_span(b)[1] > now.minutes or block_span(b)[1] < block_span(b)[0])
              and b.get("type") != "sleep"]
    cur = current_block(data, now)
    if cur and cur.get("type") != "sleep" and cur not in blocks:
        blocks.insert(0, cur)
    return blocks


def _lighter_plan(data, now):
    blocks = _remaining_plan(data, now)
    if not blocks:
        return "There's nothing left on your routine today — so the plan is simply: rest, and go easy on yourself."
    keep, soften, move = [], [], []
    deep_kept = 0
    for b in blocks:
        t = b.get("type")
        if t in ("meal", "rest", "health", "social"):
            keep.append(b)
        elif t in DEEP_TYPES and deep_kept < 1:
            soften.append(b)
            deep_kept += 1
        else:
            move.append(b)
    out = ["Here's a lighter version of the rest of your day:"]
    for b in soften:
        out.append(f"- ✂️ **{b['title']}** ({block_label(b)}) → shrink to ONE 25-minute session on the most important part.")
    for b in keep:
        out.append(f"- ✅ **{b['title']}** ({block_label(b)}) → keep. This looks after you.")
    for b in move:
        out.append(f"- ➡️ **{b['title']}** ({block_label(b)}) → optional today. Move it to tomorrow if you need to.")
    return "\n".join(out)


def _plan_today(data, now):
    blocks = _remaining_plan(data, now)
    if not blocks:
        return "Your routine is finished for today. 🎉 Wind down, and I'll be here tomorrow."
    cur = current_block(data, now)
    lines = [f"Here's what's left today (it's {now.label}):"]
    for b in blocks:
        emoji = BLOCK_TYPES.get(b.get("type"), BLOCK_TYPES["other"])[0]
        now_mark = " ← **you are here**" if cur and b["id"] == cur["id"] else ""
        lines.append(f"- {emoji} {block_label(b)} — {b['title']}{now_mark}")
    return "\n".join(lines)


def offline_reply(data, message, now, suggestion, state_note=""):
    """A friendly rule-based coach. Returns (reply_text, timer_or_None)."""
    t = message.lower().strip()
    hi = _hello(data)
    state = effective_state(data, now)
    goals = sorted(data.get("goals", []), key=lambda g: g.get("priority", 2))
    timer = {"minutes": suggestion["minutes"], "label": suggestion["title"]} if suggestion.get("minutes") else None
    prefix = f"_{state_note}_\n\n" if state_note else ""

    if CRISIS_RE.search(t):
        return (
            "I'm really glad you told me, and I'm sorry you're carrying this much right now. "
            "You deserve support from a real person, right now:\n\n"
            "- If you're in immediate danger, call your local emergency number (112 in India & Europe, 911 in the US).\n"
            "- **India:** Tele-MANAS — call **14416** (free, 24/7).\n"
            "- **US:** call or text **988**. **UK & Ireland:** Samaritans **116 123**.\n"
            "- Anywhere else: **findahelpline.com** lists free, confidential lines.\n\n"
            "If you can, reach out to someone you trust and let them know how you're feeling. "
            "Nothing on your to-do list matters more than you do. I'm here to keep talking too."
        ), None

    remembered = remember_request(message)
    if remembered:
        return f"Got it{hi} — saved to my lil brain 🧠: “{remembered}”. I'll keep it in mind when I help you.", None

    if "overwhelmed" in state["flags"] and re.search(r"overwhelm|too much|stress|anxious|panic|drowning", t):
        return prefix + (
            f"That sounds really heavy{hi}, and it makes total sense to feel that way. Let's make today smaller. 💛\n\n"
            f"**Right now:** take 5 slow breaths (in for 4, out for 6). Then do just one thing:\n{_suggest_line(suggestion)}\n\n"
            f"{_lighter_plan(data, now)}\n\n"
            "You don't have to do everything today. Doing the next small thing is enough."
        ), timer

    if state["energy"] == "tired" and re.search(r"tired|exhausted|sleepy|drained|energy|burn", t):
        if now.part_of_day == "night":
            return prefix + (f"You're tired and it's {now.label}{hi} — the most productive thing you can do now is sleep. "
                             "Put the phone down, dim the lights, and let today be done. 🌙"), None
        return prefix + (
            f"Thanks for being honest{hi}. Low energy is information, not failure. 🔋\n\n"
            f"Let's work *with* it: a glass of water, some daylight, then {_suggest_line(suggestion)}\n\n"
            "Short, easy wins today. If you feel better after, we can pick up the pace."
        ), timer

    if state["energy"] == "high" and re.search(r"energ|motivat|pumped|ready|let'?s go|fired up", t):
        top = goals[0]["title"] if goals else "your most important goal"
        return prefix + (
            f"Love that energy{hi}! ⚡ Let's point it at something that matters — “{top}”.\n\n"
            f"{_suggest_line(suggestion)}\n\nPhone on silent, one tab open, start the timer and go."
        ), timer

    if "behind" in state["flags"] and re.search(r"behind|late|missed", t):
        return prefix + (
            f"Okay{hi}, being behind happens to everyone — the fix is cutting, not rushing. ✂️\n\n"
            f"**Most important right now:** {_suggest_line(suggestion)}\n\n{_lighter_plan(data, now)}"
        ), timer

    if "short" in state["flags"] and re.search(r"min", t):
        return prefix + f"A short window is perfect for a quick win{hi}. ⏱️\n\n{_suggest_line(suggestion)}", timer

    if re.search(r"procrastinat|can'?t focus|cannot focus|distracted|unmotivated|no motivation|lazy|can'?t start|stuck", t):
        return (
            f"Starting is the hardest part{hi} — so let's make it tiny. Try the **5-minute rule**: "
            "commit to just 5 minutes. If you want to stop after that, you can.\n\n"
            f"Here's your 5 minutes: {_suggest_line(suggestion)}"
        ), {"minutes": 5, "label": suggestion["title"]}

    if re.search(r"\b(sad|down|lonely|upset|depress\w*|cry|crying|hopeless|bad day)\b", t):
        return (
            f"I'm sorry you're feeling this way{hi}. 💛 Be gentle with yourself today — you don't need to earn rest.\n\n"
            "Something small that often helps: a glass of water, 10 minutes outside, or messaging someone you like. "
            "If these feelings stick around, talking to a friend or a professional can really help.\n\n"
            "Want me to make today's plan lighter? Just say “make my day lighter”."
        ), None

    if re.search(r"lighter|easier|reduce|less (to do|work)|adjust (my )?(day|schedule)", t):
        return f"Done — here's the gentler version{hi}. 🌿\n\n{_lighter_plan(data, now)}\n\n**Start with:** {_suggest_line(suggestion)}", timer

    if re.search(r"what (should|do|can) i do|what now|what next|next step|what'?s next|suggest|help me (start|decide)", t):
        why = "\n".join(f"- {r}" for r in suggestion.get("reasons", [])[:3])
        return f"Here's your one thing for right now{hi}:\n\n{_suggest_line(suggestion)}\n\n**Why:**\n{why}", timer

    if re.search(r"plan|schedule|routine|my day|today|agenda", t):
        return f"{_plan_today(data, now)}\n\n**Right now I'd do:** {_suggest_line(suggestion)}", timer

    if re.search(r"goal", t):
        if not goals:
            return "You haven't saved any goals yet. Head to **Settings → Goals** and add one or two — then I can guide you towards them.", None
        lines = [f"Here are your goals{hi}:"]
        for g in goals:
            step = f" — next step: {g['next_step']}" if g.get("next_step") else ""
            lines.append(f"- **{g['title']}**{step}")
        return "\n".join(lines) + f"\n\nWant to move one forward now? {_suggest_line(suggestion)}", timer

    if re.search(r"habit|streak", t):
        views = [habit_view(h, now) for h in data.get("habits", [])]
        if not views:
            return "You don't have any habits yet — add some in **Settings → Habits** and I'll track your streaks.", None
        done = [v for v in views if v["done_today"]]
        lines = [f"You've done {len(done)} of {len(views)} habits today{hi}:"]
        for v in views:
            lines.append(f"- {'✅' if v['done_today'] else '⬜'} {v['emoji']} {v['name']} — 🔥 {v['streak']}-day streak")
        return "\n".join(lines), None

    if re.search(r"^(hi|hey|hello|yo|good (morning|afternoon|evening)|namaste|hola)\b", t):
        greet = {"morning": "Good morning", "afternoon": "Good afternoon", "evening": "Good evening"}.get(now.part_of_day, "Hey")
        return (f"{greet}{hi}! 👋 It's {now.label}. Here's what I'd do right now:\n\n{_suggest_line(suggestion)}\n\n"
                "Tell me how you're feeling and I'll adjust."), timer

    if re.search(r"\b(thanks|thank you|thx|ty|appreciate)\b", t):
        return f"Anytime{hi}! 💛 I'm proud of you for showing up. Tap **What now?** whenever you need a nudge.", None

    if re.search(r"\b(done|finished|completed|did it)\b", t):
        return (f"Nice work{hi}! 🎉 That's a real step forward. Take a breath, then here's what's next:\n\n"
                f"{_suggest_line(suggestion)}"), timer

    return prefix + (
        f"I hear you{hi}. I'm running in offline mode, so I understand things like "
        "“I'm overwhelmed”, “I'm tired”, “what should I do?”, “plan my day”, “make my day lighter”, "
        "“remember that …”, or questions about your goals and habits.\n\n"
        f"Based on your routine and goals, right now I'd suggest: {_suggest_line(suggestion)}\n\n"
        "_Tip: connect a Claude API key or a local Ollama model in Settings for full conversations._"
    ), timer
