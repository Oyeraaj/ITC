# 🧠 Lil Brain: your personal AI assistant

Lil Brain is a personal assistant that runs **on your own computer**. It keeps your goals, routine, habits and chats in its own memory (the "lil brain"), and tells you **the one best thing to do right now**.

You don't need to know any code. Double-click to start it, and use it in your web browser on your computer or phone.

---

## ▶️ How to start it (one click)

**First, download it:** on GitHub, click the green **Code** button, then **Download ZIP**. Unzip the file and put the `lil-brain` folder somewhere permanent, such as your Documents folder.

| Your computer | Double-click this file |
|---|---|
| **Windows** | `Start Lil Brain (Windows).bat` |
| **Mac** | `Start Lil Brain (Mac).command` (the first time, **right-click → Open → Open**, because macOS asks before running downloaded files) |
| **Linux** | `start.sh` (or run `./start.sh` in a terminal) |

The first time you start it, Lil Brain:

1. **Adds a "Lil Brain" shortcut to your desktop** (on Linux, to your apps menu). After that, just double-click the shortcut.
2. **Opens in your web browser** at <http://localhost:8765>.
3. **Installs the Claude library in the background.** This happens once, only if you're online, and inside this folder.

A small window stays open while Lil Brain runs. **Keep it open.** To stop Lil Brain, close that window, or go to **Settings → Turn off Lil Brain**.

> **Is Python needed?** Yes. Lil Brain runs on Python 3, which is free. Macs and Linux usually have it already. If it's missing, the start file opens the download page for you. **On Windows, tick "Add python.exe to PATH" when you install it.** Then double-click the start file again.

---

## ✨ What it does

| Feature | Where |
|---|---|
| **✨ What now?** Looks at the time, your routine, your goals, your habits and your energy, then gives you **one clear action**. "Why this?" explains the choice. "Something else" shows the next-best option. | Home |
| **Quick status buttons:** ⚡ High Energy · 🙂 Normal · 😴 Tired · ⏱️ Got 15 Mins · 🏃 Behind Schedule · 🫠 Overwhelmed. Tap one and the advice changes immediately. These reset each new day. | Home |
| **Focus timer and stopwatch:** a progress ring and bar, 5/15/25/50-minute presets, +/− buttons, a sound and confetti at the end, and a browser notification if the tab is hidden. It keeps running if you refresh the page. | Home |
| **Habit streaks and rewards:** tap a habit to mark it done and get a celebration. It tracks 🔥 streaks, points, levels and badges. Streak milestones (3, 7, 14, 30… days) get a bigger celebration. | Home, Habits |
| **Chat companion:** knows your goals, routine, habits and memories. Say *"I'm feeling overwhelmed today"* and it updates your status, gives you a lighter version of your day and offers a short timer. Say *"remember that…"* and it saves the fact. | Chat |
| **Settings:** edit your name, goals, master routine (you can paste it as text), habits, AI choice, timer length, theme and memories. You can also download or restore a backup. | Settings |

---

## 🤖 Choosing the AI (Settings → AI assistant)

- **🧠 Offline coach** (default): free and private, needs no setup, and works without internet. It understands common requests: overwhelmed, tired, "what should I do?", "plan my day", "make my day lighter", goals, habits and "remember that…".
- **✨ Claude:** the most natural conversations. Get an API key at [console.anthropic.com](https://console.anthropic.com/settings/keys), paste it in Settings, then press **Save**. Your key is stored only on your computer, in `data/secrets.json`, and the page never shows it again. Choose one of three models:
  - **Claude Opus 5** (default): the smartest.
  - **Claude Sonnet 5:** cheaper.
  - **Claude Haiku 4.5:** the fastest and cheapest.
  
  With Opus 5, Lil Brain turns on Anthropic's automatic fallback. If Claude declines a message, Anthropic retries it on another model instead of failing. Each chat message uses a small amount of your API credit.
- **🦙 Ollama:** a free AI that runs completely on your computer. Install [Ollama](https://ollama.com), run `ollama pull llama3.2` once, then choose Ollama in Settings.

If the AI can't be reached (for example, you're offline or the key is wrong), Lil Brain tells you why and the offline coach answers instead. You never lose a message.

Press **Test connection** to check that everything works.

---

## 📱 Using it on your phone

1. Go to **Settings → Your data**, tick **"Let my phone connect over Wi-Fi"**, then press **Save**.
2. Close Lil Brain and start it again.
3. Settings now shows a private link like `http://192.168.1.20:8765/?key=…`. Open that link on your phone. Your phone must be on the same Wi-Fi as your computer.
4. Optional: in your phone's browser, choose **Add to Home Screen** to get an app icon.

Your computer has to be on, with Lil Brain running. Keep the link private, because it works like a key. On Windows, click **Allow** if the firewall asks.

---

## 💾 Your memory (the "lil brain")

Everything is saved in the `data` folder inside `lil-brain`:

- `brain.json`: your goals, routine, habits and streak history, chats, memories, focus sessions and settings.
- `secrets.json`: your API key and your phone link key. **Don't share this file.**
- `backups/`: a copy saved automatically each day, kept for 14 days.

To move Lil Brain to a new computer, copy the whole `lil-brain` folder, or use **Settings → Download backup** and then **Restore backup** on the new computer.

---

## 🛠️ Troubleshooting

- **The page says "Can't reach Lil Brain":** the Lil Brain window was closed. Start it again from the desktop shortcut.
- **The browser didn't open:** open <http://localhost:8765> yourself.
- **"Port busy":** Lil Brain automatically tries the next free port (8766, 8767…). The window shows the address it's using.
- **The Mac says it can't open the file:** right-click the `.command` file, choose **Open**, then **Open** again.
- **Claude says the library failed to install:** check your internet connection and restart Lil Brain. The offline coach works in the meantime.

---

## 🧪 For the curious (developers)

- Pure Python 3.8+ standard library server (`server.py`), memory and logic (`brain.py`), and AI connectors (`ai.py`). The web app (`static/`) uses plain HTML, CSS and JS, with no build step.
- The only dependency is the official `anthropic` SDK. It installs itself into `./.deps` the first time it's needed.
- Run the tests: `python3 -m unittest discover -s tests`
- Options: `python3 server.py --port 9000 --no-browser --phone --data /path/to/data`
- Security: by default the server listens only on `127.0.0.1`. It checks the Host header, accepts only JSON POSTs, blocks cross-site requests, and requires a secret token for any device that isn't this computer.
