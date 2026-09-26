#!/usr/bin/env python3
"""
Lil Brain - your personal AI assistant, running on your own computer.

Start it with:   python3 server.py        (or double-click a start file)
Options:
  --port 8765      which port to use
  --phone          also allow phones/tablets on your Wi-Fi to connect (with a secret link)
  --no-browser     don't open the browser automatically
"""

import argparse
import copy
import datetime as dt
import ipaddress
import json
import mimetypes
import os
import secrets as pysecrets
import socket
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)

import ai  # noqa: E402
import brain as B  # noqa: E402

STATIC_DIR = os.path.join(APP_DIR, "static")
DEFAULT_PORT = 8765
MAX_BODY = 5 * 1024 * 1024
APP_NAME = "lilbrain"

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/manifest+json", ".webmanifest")


class Secrets:
    """API keys live in their own file and are never sent to the browser."""

    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "secrets.json")
        self.lock = threading.Lock()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}
        if not self.data.get("phone_token"):
            self.data["phone_token"] = pysecrets.token_urlsafe(18)
            self.save()

    def get(self, key, default=""):
        return self.data.get(key, default)

    def set(self, key, value):
        with self.lock:
            if value:
                self.data[key] = value
            else:
                self.data.pop(key, None)
            self.save()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    def api_key(self):
        return self.get("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY", "")


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packets are actually sent
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


class App:
    def __init__(self, data_dir, phone=False, port=DEFAULT_PORT):
        self.brain = B.Brain(data_dir)
        self.secrets = Secrets(data_dir)
        self.phone = phone
        self.port = port
        self.httpd = None

    # ---- helpers -------------------------------------------------------
    def phone_url(self):
        return f"http://{lan_ip()}:{self.port}/?key={self.secrets.get('phone_token')}"

    def settings_view(self, settings):
        key = self.secrets.api_key()
        view = dict(settings)
        view.update({
            "api_key_set": bool(key),
            "api_key_hint": (key[:7] + "…" + key[-4:]) if len(key) > 12 else ("set" if key else ""),
            "api_key_from_env": bool(os.environ.get("ANTHROPIC_API_KEY")) and not self.secrets.get("anthropic_api_key"),
            "anthropic": ai.anthropic_status(),
        })
        return view

    def public(self, data, now, body=None):
        return {
            "onboarded": data.get("onboarded", False),
            "profile": data.get("profile", {}),
            "goals": data.get("goals", []),
            "routine": [dict(b, emoji=B.BLOCK_TYPES.get(b.get("type"), B.BLOCK_TYPES["other"])[0], label=B.block_label(b))
                        for b in B.clean_routine(data.get("routine", []))],
            "habits": [B.habit_view(h, now) for h in data.get("habits", [])],
            "state": B.effective_state(data, now),
            "memories": data.get("memories", []),
            "conversations": data.get("conversations", [])[-150:],
            "settings": self.settings_view(data.get("settings", {})),
            "stats": B.compute_stats(data, now),
            "whatnow": self.whatnow(data, now, body or {}),
            "block_types": {k: {"emoji": v[0], "label": v[1]} for k, v in B.BLOCK_TYPES.items()},
            "models": list(B.CLAUDE_MODELS),
            "phone": {"enabled": self.phone, "url": self.phone_url() if self.phone else ""},
        }

    # ---- API endpoints -------------------------------------------------
    def api_brain(self, body, now):
        with self.brain.lock:
            return self.public(self.brain.data, now)

    @staticmethod
    def whatnow(data, now, body):
        try:
            skip = max(0, int(body.get("skip") or 0))
        except (TypeError, ValueError):
            skip = 0
        exclude = body.get("exclude") if isinstance(body.get("exclude"), list) else []
        exclude = [t[:200] for t in exclude if isinstance(t, str)][:50]
        return B.what_now(data, now, skip=skip, exclude=exclude)

    def api_whatnow(self, body, now):
        with self.brain.lock:
            return self.whatnow(self.brain.data, now, body)

    def api_state(self, body, now):
        with self.brain.lock:
            data = self.brain.data
            state = B.apply_state_change(data, now, energy=body.get("energy"), toggle=body.get("toggle"),
                                         reset=bool(body.get("reset")))
            self.brain.save()
            return {"state": state, "whatnow": self.whatnow(data, now, body)}

    def api_onboard(self, body, now):
        with self.brain.lock:
            data = self.brain.data
            data["profile"]["name"] = B._text(body.get("name"), 60)
            if body.get("blank"):
                data["goals"], data["routine"], data["habits"] = [], [], []
            data["onboarded"] = True
            self.brain.save()
            return self.public(data, now)

    def api_habit_toggle(self, body, now):
        hid = body.get("habit_id")
        with self.brain.lock:
            data = self.brain.data
            habit = next((h for h in data.get("habits", []) if h["id"] == hid), None)
            if not habit:
                raise ApiError("That habit doesn't exist any more.", 404)
            before = {b["id"] for b in B.compute_stats(data, now)["badges"] if b["earned"]}
            history = set(habit.get("history") or [])
            completed = now.iso not in history
            if completed:
                history.add(now.iso)
            else:
                history.discard(now.iso)
            habit["history"] = sorted(history)
            self.brain.save()
            stats = B.compute_stats(data, now)
            view = B.habit_view(habit, now)
            return {
                "habit": view,
                "completed": completed,
                "milestone": view["streak"] if completed and view["streak"] in B.MILESTONES else None,
                "all_done": completed and stats["habits_done_today"] == stats["habits_total"],
                "new_badges": [b for b in stats["badges"] if b["earned"] and b["id"] not in before],
                "stats": stats,
                "whatnow": self.whatnow(data, now, body),
            }

    def api_session(self, body, now):
        try:
            minutes = max(1, min(600, int(round(float(body.get("minutes") or 0)))))
        except (TypeError, ValueError):
            raise ApiError("Minutes must be a number.")
        with self.brain.lock:
            data = self.brain.data
            before = {b["id"] for b in B.compute_stats(data, now)["badges"] if b["earned"]}
            goal_id = body.get("goal_id") if any(g["id"] == body.get("goal_id") for g in data.get("goals", [])) else None
            data.setdefault("sessions", []).append({
                "id": B.new_id(), "date": now.iso, "time": now.dt.strftime("%H:%M"), "minutes": minutes,
                "title": B._text(body.get("title"), 160) or "Focus session", "goal_id": goal_id,
                "kind": B._text(body.get("kind"), 20) or "timer"})
            data["sessions"] = data["sessions"][-3000:]
            self.brain.save()
            stats = B.compute_stats(data, now)
            return {"stats": stats, "new_badges": [b for b in stats["badges"] if b["earned"] and b["id"] not in before],
                    "whatnow": self.whatnow(data, now, body)}

    def api_chat(self, body, now):
        message = B._text(body.get("message"), 4000)
        if not message:
            raise ApiError("Please type a message first.")
        with self.brain.lock:
            data = self.brain.data
            change = B.detect_state_change(message)
            status_note = ""
            if change["energy"] or change["on"] or change["off"]:
                before = B.effective_state(data, now)
                after = B.apply_state_change(data, now, energy=change["energy"], flags_on=change["on"],
                                             flags_off=change["off"])
                if after != before:
                    status_note = f"Status updated: {B.describe_state(after)}."
            remembered = []
            fact = B.remember_request(message)
            if fact and B.add_memory(data, fact, now):
                remembered.append(fact)
            suggestion = self.whatnow(data, now, body)
            data.setdefault("conversations", []).append({"role": "user", "content": message, "ts": now.dt.isoformat()})
            settings = dict(data.get("settings", {}))
            context = B.build_context(data, now, suggestion)
            if status_note:
                context += f"\n\nNOTE: from the user's latest message the app just set their status to: {B.describe_state(B.effective_state(data, now))}."
            history = ai.history_for_ai(data["conversations"])
            snapshot = copy.deepcopy(data)
            self.brain.save()

        notice, source, timer = "", settings.get("ai_mode", "offline"), None
        if source == "offline":
            reply, timer = B.offline_reply(snapshot, message, now, suggestion)
        else:
            try:
                raw = ai.ask(settings, self.secrets.api_key(), context, history)
                reply, timer, extra = B.extract_tags(raw)
                with self.brain.lock:
                    for fact in extra:
                        if B.add_memory(self.brain.data, fact, now):
                            remembered.append(fact)
            except ai.AIError as exc:
                notice = f"{exc} Using the offline coach for now."
                source = "offline"
                reply, timer = B.offline_reply(snapshot, message, now, suggestion)
            except Exception as exc:  # never lose the user's message to an unexpected error
                notice = f"Something went wrong talking to the AI ({type(exc).__name__}). Using the offline coach for now."
                source = "offline"
                reply, timer = B.offline_reply(snapshot, message, now, suggestion)

        entry = {"role": "assistant", "content": reply, "ts": B.Now().dt.isoformat(), "source": source}
        if timer:
            entry["timer"] = timer
        with self.brain.lock:
            data = self.brain.data
            data["conversations"].append(entry)
            data["conversations"] = data["conversations"][-500:]
            self.brain.save()
            return {"message": entry, "notice": notice, "status_note": status_note, "remembered": remembered,
                    "state": B.effective_state(data, now), "whatnow": self.whatnow(data, now, body),
                    "memories": data.get("memories", [])}

    def api_chat_clear(self, body, now):
        with self.brain.lock:
            self.brain.data["conversations"] = []
            self.brain.save()
        return {"ok": True}

    def api_settings(self, body, now):
        with self.brain.lock:
            data = self.brain.data
            if isinstance(body.get("profile"), dict):
                data["profile"] = {"name": B._text(body["profile"].get("name"), 60),
                                   "about": B._text(body["profile"].get("about"), 1500)}
            if isinstance(body.get("goals"), list):
                data["goals"] = B.clean_goals(body["goals"])
            if isinstance(body.get("routine"), list):
                data["routine"] = B.clean_routine(body["routine"])
            if isinstance(body.get("habits"), list):
                data["habits"] = B.clean_habits(body["habits"], data.get("habits"))
            if isinstance(body.get("memories"), list):
                data["memories"] = B.clean_memories(body["memories"])
            if isinstance(body.get("settings"), dict):
                data["settings"] = B.clean_settings(body["settings"], data.get("settings", {}))
                if data["settings"]["ai_mode"] == "claude":
                    ai.install_in_background()
            self.brain.save()
        if "api_key" in body:
            key = B._text(body.get("api_key"), 300).strip()
            if key and not key.startswith("sk-"):
                raise ApiError("That doesn't look like a Claude API key (they start with “sk-ant-”).")
            self.secrets.set("anthropic_api_key", key)
        with self.brain.lock:
            return self.public(self.brain.data, now)

    def api_test_ai(self, body, now):
        with self.brain.lock:
            settings = dict(self.brain.data.get("settings", {}))
        if settings.get("ai_mode") == "offline":
            return {"ok": True, "reply": "Offline coach is ready — no setup needed. 🧠"}
        try:
            reply = ai.ask(settings, self.secrets.api_key(), "This is a connection test from the settings page.",
                           [{"role": "user", "content": "Say hi to me in one short, cheerful sentence."}])
            return {"ok": True, "reply": B.extract_tags(reply)[0]}
        except ai.AIError as exc:
            return {"ok": False, "reply": str(exc)}

    def api_import(self, body, now):
        incoming = body.get("brain")
        if not isinstance(incoming, dict) or not isinstance(incoming.get("goals", []), list):
            raise ApiError("That file doesn't look like a Lil Brain backup.")
        clean = B.default_brain()
        clean.update({
            "onboarded": True,
            "profile": {"name": B._text((incoming.get("profile") or {}).get("name"), 60),
                        "about": B._text((incoming.get("profile") or {}).get("about"), 1500)},
            "goals": B.clean_goals(incoming.get("goals")),
            "routine": B.clean_routine(incoming.get("routine")),
            "habits": B.clean_habits(incoming.get("habits"), []),
            "memories": B.clean_memories(incoming.get("memories")),
            "settings": B.clean_settings(incoming.get("settings") or {}, clean["settings"]),
        })
        # Keep habit history and logs from the backup.
        by_id = {h.get("id"): h for h in incoming.get("habits", []) if isinstance(h, dict)}
        for h in clean["habits"]:
            hist = (by_id.get(h["id"]) or {}).get("history") or []
            h["history"] = sorted({d for d in hist if isinstance(d, str) and len(d) == 10})
        clean["sessions"] = [s for s in incoming.get("sessions", []) if isinstance(s, dict)][-3000:]
        clean["conversations"] = [c for c in incoming.get("conversations", [])
                                  if isinstance(c, dict) and c.get("role") in ("user", "assistant")][-500:]
        self.brain.replace(clean)
        with self.brain.lock:
            return self.public(self.brain.data, now)

    def api_reset(self, body, now):
        fresh = B.default_brain()
        with self.brain.lock:
            fresh["settings"] = self.brain.data.get("settings", fresh["settings"])
        self.brain.replace(fresh)
        with self.brain.lock:
            return self.public(self.brain.data, now)

    def api_shutdown(self, body, now):
        threading.Timer(0.5, self.httpd.shutdown).start()
        return {"ok": True}


ROUTES = {
    "/api/brain": "api_brain",
    "/api/whatnow": "api_whatnow",
    "/api/state": "api_state",
    "/api/onboard": "api_onboard",
    "/api/habits/toggle": "api_habit_toggle",
    "/api/session": "api_session",
    "/api/chat": "api_chat",
    "/api/chat/clear": "api_chat_clear",
    "/api/settings": "api_settings",
    "/api/test_ai": "api_test_ai",
    "/api/import": "api_import",
    "/api/reset": "api_reset",
    "/api/shutdown": "api_shutdown",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "LilBrain/1.0"
    app = None  # set in make_server

    def log_message(self, fmt, *args):  # keep the console calm
        pass

    # ---- security ------------------------------------------------------
    def _is_loopback(self):
        try:
            return ipaddress.ip_address(self.client_address[0].split("%")[0]).is_loopback
        except ValueError:
            return False

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if name in ("localhost", "127.0.0.1", "[::1]"):
            return True
        return self.app.phone  # phone mode allows the computer's Wi-Fi address

    def _token_ok(self, query):
        if self._is_loopback():
            return True
        if not self.app.phone:
            return False
        token = self.app.secrets.get("phone_token")
        jar = cookies.SimpleCookie(self.headers.get("Cookie") or "")
        if "lb_token" in jar and pysecrets.compare_digest(jar["lb_token"].value, token):
            return True
        given = (query.get("key") or [""])[0]
        return bool(given) and pysecrets.compare_digest(given, token)

    def _guard(self, query):
        if not self._host_ok():
            self._send_json({"error": "Unknown host"}, 403)
            return False
        if not self._token_ok(query):
            self._send(403, "text/html; charset=utf-8",
                      b"<h1>Lil Brain</h1><p>Open the phone link shown in Settings on your computer.</p>")
            return False
        return True

    # ---- responses -----------------------------------------------------
    def _send(self, status, ctype, payload, extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _send_json(self, obj, status=200, extra_headers=None):
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(obj, ensure_ascii=False).encode("utf-8"), extra_headers)

    def _now(self, value):
        return B.Now.parse(value)

    # ---- GET -----------------------------------------------------------
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path == "/api/ping":
            return self._send_json({"app": APP_NAME, "ok": True})
        if not self._guard(query):
            return
        if url.path == "/" and query.get("key") and not self._is_loopback():
            token = self.app.secrets.get("phone_token")
            return self._send(302, "text/plain", b"", {
                "Location": "/",
                "Set-Cookie": f"lb_token={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"})
        if url.path == "/api/brain":
            return self._api("api_brain", {"now": (query.get("now") or [""])[0]})
        if url.path == "/api/export":
            with self.app.brain.lock:
                payload = json.dumps(self.app.brain.data, ensure_ascii=False, indent=2).encode("utf-8")
            name = f"lil-brain-backup-{dt.date.today().isoformat()}.json"
            return self._send(200, "application/json; charset=utf-8", payload,
                              {"Content-Disposition": f'attachment; filename="{name}"'})
        path = "/index.html" if url.path in ("/", "") else url.path
        full = os.path.normpath(os.path.join(STATIC_DIR, path.lstrip("/")))
        if not full.startswith(STATIC_DIR + os.sep) or not os.path.isfile(full):
            return self._send_json({"error": "Not found"}, 404)
        with open(full, "rb") as f:
            payload = f.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json", "svg+xml")):
            ctype += "; charset=utf-8"
        self._send(200, ctype, payload)

    do_HEAD = do_GET

    # ---- POST ----------------------------------------------------------
    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        if not self._guard(urllib.parse.parse_qs(url.query)):
            return
        # Only accept JSON from our own page (blocks other websites from poking the app).
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._send_json({"error": "Expected JSON"}, 415)
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc.lower() != (self.headers.get("Host") or "").lower():
            return self._send_json({"error": "Cross-site request blocked"}, 403)
        name = ROUTES.get(url.path)
        if not name:
            return self._send_json({"error": "Not found"}, 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            return self._send_json({"error": "That's too much data at once."}, 413)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send_json({"error": "Invalid JSON"}, 400)
        self._api(name, body)

    def _api(self, name, body):
        try:
            result = getattr(self.app, name)(body, self._now(body.get("now")))
            self._send_json(result)
        except ApiError as exc:
            self._send_json({"error": str(exc)}, exc.status)
        except Exception as exc:  # pragma: no cover - last-resort safety net
            import traceback
            traceback.print_exc()
            self._send_json({"error": f"Unexpected error: {type(exc).__name__}: {exc}"}, 500)


def make_server(app, host, port):
    handler = type("BoundHandler", (Handler,), {"app": app})
    # On Windows, address reuse would let two programs share one port, so only use it elsewhere.
    server_cls = type("LilBrainServer", (ThreadingHTTPServer,), {"allow_reuse_address": os.name != "nt"})
    httpd = server_cls((host, port), handler)
    httpd.daemon_threads = True
    app.httpd = httpd
    app.port = httpd.server_address[1]
    return httpd


def already_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1.5) as r:
            return json.loads(r.read().decode()).get("app") == APP_NAME
    except Exception:
        return False


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Lil Brain personal assistant")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LILBRAIN_PORT", DEFAULT_PORT)))
    parser.add_argument("--phone", "--lan", action="store_true", help="allow phones on your Wi-Fi to connect")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--data", default=os.environ.get("LILBRAIN_DATA", os.path.join(APP_DIR, "data")))
    args = parser.parse_args(argv)

    url = f"http://localhost:{args.port}/"
    if already_running(args.port):
        print(f"Lil Brain is already running - opening {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    app = App(args.data, phone=args.phone)
    app.phone = app.phone or bool(app.brain.data.get("settings", {}).get("phone_access"))
    host = "0.0.0.0" if app.phone else "127.0.0.1"
    httpd = None
    for port in range(args.port, args.port + 20):
        try:
            httpd = make_server(app, host, port)
            break
        except OSError:
            continue
    if httpd is None:
        print(f"  Couldn't start: ports {args.port}-{args.port + 19} are all busy. Try: python3 server.py --port 9000")
        return 1
    url = f"http://localhost:{app.port}/"
    ai.install_in_background()

    print("")
    print("  Lil Brain is awake!")
    print(f"  Open: {url}")
    if app.phone:
        print(f"  On your phone (same Wi-Fi): {app.phone_url()}")
    print("  Keep this window open while you use it. Close it (or press Ctrl+C) to stop.")
    print("")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        print("Lil Brain is asleep. See you soon!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
