"""
Talking to an AI model: Claude (with your API key) or a local Ollama model.

The Claude library is installed automatically into the app's own `.deps`
folder the first time the app runs, so nothing is installed system-wide.
"""

import importlib
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEPS_DIR = os.path.join(APP_DIR, ".deps")
if DEPS_DIR not in sys.path:
    sys.path.insert(0, DEPS_DIR)

_install_lock = threading.Lock()
_status = {"state": "unknown", "detail": ""}

SYSTEM_PROMPT = """You are "Lil Brain", a warm, upbeat and practical personal assistant and life coach. \
You live on the user's own computer and remember them through the notes below (their goals, routine, \
habits and things they asked you to remember).

How to help:
- Be conversational, kind and concrete. Keep most replies under about 150 words unless the user asks \
for a plan or more detail. Use simple Markdown (bold, short bullet lists) - no tables or headings.
- Personalise everything: refer to their real goals, routine blocks, habits and streaks by name.
- When they feel overwhelmed, tired or behind, actually adjust the rest of today's schedule: say which \
routine blocks to keep, which to shrink, and which to move to tomorrow, then give ONE tiny first step. \
Validate feelings briefly before fixing things.
- When they have energy, point it at their highest-priority goal.
- Never invent goals or routine items they don't have; you may suggest new ones.
- If you recommend a specific task to start right now, end your reply with this tag on its own line so \
the app can show a timer button: [[timer:MINUTES|short task name]] (at most one; 5-50 minutes).
- If the user shares a lasting fact, preference or commitment worth remembering, add a tag like \
[[remember: prefers working out in the evening]] (the app saves it and hides the tag).
- The app automatically updates their status (energy / overwhelmed / behind / short on time) from what \
they say; if the notes mention a status change, you can briefly acknowledge it.
- If they mention self-harm, suicide or being in danger, respond with care, encourage them to contact \
local emergency services or a crisis line (India Tele-MANAS 14416, US 988, UK & Ireland Samaritans \
116 123, or findahelpline.com) and someone they trust. Don't push productivity in that moment."""


class AIError(Exception):
    """A problem we can explain to the user in plain words."""


# --------------------------------------------------------------------------
# Installing the Claude library (first run only)
# --------------------------------------------------------------------------

def anthropic_status():
    if _status["state"] == "unknown":
        try:
            importlib.import_module("anthropic")
            _status.update(state="ready", detail="")
        except ImportError:
            pass
    return dict(_status)


def ensure_anthropic(install=True):
    """Import the anthropic SDK, installing it into ./.deps if needed."""
    with _install_lock:
        try:
            module = importlib.import_module("anthropic")
            _status.update(state="ready", detail="")
            return module
        except ImportError:
            pass
        if not install:
            return None
        _status.update(state="installing", detail="Installing the Claude library (first run only)…")
        cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
               "--no-warn-script-location", "--target", DEPS_DIR, "-r", os.path.join(APP_DIR, "requirements.txt")]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            ok = result.returncode == 0
            detail = (result.stderr or result.stdout or "").strip().splitlines()[-1:] if not ok else []
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok, detail = False, [str(exc)]
        importlib.invalidate_caches()
        if ok:
            try:
                module = importlib.import_module("anthropic")
                _status.update(state="ready", detail="")
                return module
            except ImportError as exc:
                detail = [str(exc)]
        msg = detail[0] if detail else "unknown error"
        if "No module named pip" in msg:
            msg = "Python's installer (pip) is missing on this computer."
        _status.update(state="failed", detail=f"Couldn't install the Claude library: {msg}. "
                                              "Check your internet connection and restart Lil Brain.")
        return None


def install_in_background():
    threading.Thread(target=ensure_anthropic, daemon=True).start()


# --------------------------------------------------------------------------
# Conversation helpers
# --------------------------------------------------------------------------

def history_for_ai(conversations, limit=30):
    """Turn saved chat history into a clean user/assistant alternating list."""
    msgs = []
    for c in conversations[-limit:]:
        if c.get("error") or c.get("role") not in ("user", "assistant") or not c.get("content"):
            continue
        if msgs and msgs[-1]["role"] == c["role"]:
            msgs[-1]["content"] += "\n\n" + c["content"]
        else:
            msgs.append({"role": c["role"], "content": c["content"]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


# --------------------------------------------------------------------------
# Claude
# --------------------------------------------------------------------------

def chat_claude(api_key, model, context, messages, max_tokens=8000):
    if not api_key:
        raise AIError("No Claude API key saved yet. Add one in Settings → AI assistant.")
    anthropic = ensure_anthropic()
    if anthropic is None:
        raise AIError(_status["detail"] or "The Claude library isn't installed yet.")

    client = anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)
    kwargs = {
        "model": model,
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": SYSTEM_PROMPT},
                   {"type": "text", "text": "WHAT YOU KNOW ABOUT THE USER RIGHT NOW:\n" + context}],
        "messages": messages,
    }
    if "haiku" not in model:
        kwargs["output_config"] = {"effort": "medium"}

    use_fallbacks = model == "claude-opus-5"
    try:
        try:
            if use_fallbacks:
                # If a request is declined by a safety check, let Anthropic retry it
                # on its recommended fallback model instead of failing.
                response = client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"],
                    extra_body={"fallbacks": "default"}, **kwargs)
            else:
                response = client.messages.create(**kwargs)
        except anthropic.BadRequestError as exc:
            if use_fallbacks and "fallback" in str(exc).lower():
                response = client.messages.create(**kwargs)
            else:
                raise
    except anthropic.AuthenticationError:
        raise AIError("Claude rejected the API key. Please check it in Settings → AI assistant.")
    except anthropic.PermissionDeniedError:
        raise AIError("This API key isn't allowed to use that model. Try another model in Settings.")
    except anthropic.NotFoundError:
        raise AIError(f"The model “{model}” wasn't found. Pick another model in Settings.")
    except anthropic.RateLimitError:
        raise AIError("Claude is rate-limiting requests right now. Wait a minute and try again.")
    except anthropic.BadRequestError as exc:
        text = str(exc)
        if "credit balance" in text.lower():
            raise AIError("Your Anthropic account is out of credits. Add credits at console.anthropic.com.")
        raise AIError(f"Claude couldn't handle that request: {text[:200]}")
    except anthropic.APIStatusError as exc:
        raise AIError(f"Claude had a problem (error {exc.status_code}). Please try again shortly.")
    except anthropic.APIConnectionError:
        raise AIError("Couldn't reach Claude. Check your internet connection.")

    if response.stop_reason == "refusal":
        return ("I'm not able to help with that one. If something serious is going on, please reach out to "
                "someone you trust or a local helpline. I'm happy to help with your day, goals or habits.")
    text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text").strip()
    if not text:
        raise AIError("Claude sent back an empty reply. Please try again.")
    return text


# --------------------------------------------------------------------------
# Ollama (a free AI that runs on your own computer - https://ollama.com)
# --------------------------------------------------------------------------

def chat_ollama(base_url, model, context, messages, timeout=180):
    payload = {
        "model": model,
        "stream": False,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT + "\n\nWHAT YOU KNOW ABOUT THE USER RIGHT NOW:\n" + context}]
                    + messages,
    }
    req = urllib.request.Request(base_url.rstrip("/") + "/api/chat", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        if exc.code == 404:
            raise AIError(f"Ollama doesn't have the model “{model}”. Open a terminal and run: ollama pull {model}")
        raise AIError(f"Ollama returned an error ({exc.code}): {detail}")
    except (urllib.error.URLError, OSError) as exc:
        raise AIError(f"Couldn't reach Ollama at {base_url}. Is the Ollama app running? ({exc})")
    except ValueError:
        raise AIError("Ollama sent a reply I couldn't read.")
    text = ((body.get("message") or {}).get("content") or "").strip()
    if not text:
        raise AIError("Ollama sent back an empty reply.")
    return text


def ask(settings, api_key, context, messages):
    mode = settings.get("ai_mode")
    if mode == "claude":
        return chat_claude(api_key, settings.get("claude_model") or "claude-opus-5", context, messages)
    if mode == "ollama":
        return chat_ollama(settings.get("ollama_url") or "http://localhost:11434",
                           settings.get("ollama_model") or "llama3.2", context, messages)
    raise AIError("Offline mode")
