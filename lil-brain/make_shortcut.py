#!/usr/bin/env python3
"""
Put a "Lil Brain" shortcut on your desktop (Windows, Mac or Linux).

    python3 make_shortcut.py          create / refresh the shortcut
    python3 make_shortcut.py --auto   only the first time (used by the start files)
"""

import os
import platform
import shutil
import stat
import subprocess
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
MARKER = os.path.join(APP_DIR, "data", ".shortcut_created")
NAME = "Lil Brain"


def desktop_dir():
    system = platform.system()
    if system == "Windows":
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                capture_output=True, text=True, timeout=20)
            path = out.stdout.strip()
            if path and os.path.isdir(path):
                return path
        except (OSError, subprocess.SubprocessError):
            pass
    elif system == "Linux" and shutil.which("xdg-user-dir"):
        try:
            path = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=10).stdout.strip()
            if path and os.path.isdir(path):
                return path
        except (OSError, subprocess.SubprocessError):
            pass
    path = os.path.join(os.path.expanduser("~"), "Desktop")
    return path if os.path.isdir(path) else None


def make_windows(desktop):
    target = os.path.join(APP_DIR, "Start Lil Brain (Windows).bat")
    link = os.path.join(desktop, NAME + ".lnk")
    icon = os.path.join(APP_DIR, "static", "icon.ico")

    def ps_quote(value):
        return "'" + value.replace("'", "''") + "'"

    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut({link}); "
        "$s.TargetPath = {target}; $s.WorkingDirectory = {cwd}; "
        "$s.IconLocation = {icon}; $s.Description = 'Your personal AI assistant'; $s.Save()"
    ).format(link=ps_quote(link), target=ps_quote(target), cwd=ps_quote(APP_DIR), icon=ps_quote(icon))
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                   check=True, capture_output=True, timeout=30)
    return link


def make_mac(desktop):
    link = os.path.join(desktop, NAME + ".command")
    launcher = os.path.join(APP_DIR, "Start Lil Brain (Mac).command")
    with open(link, "w", encoding="utf-8") as f:
        f.write("#!/bin/bash\n# Opens Lil Brain\nexec \"%s\"\n" % launcher.replace('"', '\\"'))
    os.chmod(link, os.stat(link).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return link


def make_linux(desktop):
    python = sys.executable or "python3"
    entry = "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        f"Name={NAME}",
        "Comment=Your personal AI assistant",
        f'Exec="{python}" "{os.path.join(APP_DIR, "server.py")}"',
        f"Path={APP_DIR}",
        f"Icon={os.path.join(APP_DIR, 'static', 'icon.svg')}",
        "Terminal=false",
        "Categories=Utility;Office;",
        "",
    ])
    created = []
    apps = os.path.join(os.path.expanduser("~"), ".local", "share", "applications")
    for folder in filter(None, [desktop, apps]):
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, "lil-brain.desktop")
            with open(path, "w", encoding="utf-8") as f:
                f.write(entry)
            os.chmod(path, 0o755)
            if shutil.which("gio") and folder == desktop:
                subprocess.run(["gio", "set", path, "metadata::trusted", "true"], capture_output=True, timeout=10)
            created.append(path)
        except (OSError, subprocess.SubprocessError):
            continue
    return created[0] if created else None


def create():
    desktop = desktop_dir()
    system = platform.system()
    if system == "Windows":
        if not desktop:
            raise RuntimeError("couldn't find your Desktop folder")
        return make_windows(desktop)
    if system == "Darwin":
        if not desktop:
            raise RuntimeError("couldn't find your Desktop folder")
        return make_mac(desktop)
    return make_linux(desktop)


def main():
    auto = "--auto" in sys.argv
    if auto and os.path.exists(MARKER):
        return 0
    try:
        path = create()
        if path and "applications" in path:
            print("  Added 'Lil Brain' to your apps menu. Next time, just open it from there.")
        elif path:
            print(f"  Created a desktop shortcut: {path}")
            print("  Next time, just double-click 'Lil Brain' on your desktop.")
    except Exception as exc:  # a missing shortcut should never stop the app
        print(f"  (Couldn't create a desktop shortcut: {exc}. You can still use the start file.)")
    os.makedirs(os.path.dirname(MARKER), exist_ok=True)
    with open(MARKER, "w", encoding="utf-8") as f:
        f.write("done\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
