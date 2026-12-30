"""Interactive updater for Windows source installations."""

import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
REPO = "PickledCakes/MyAnimeList-Plex-Metadata-Provider"
FILES = (
    "app.py",
    "artwork.py",
    "control.py",
    "metadata.py",
    "sync.py",
    "panel.html",
    "updater.py",
    "UPDATE_PROVIDER.bat",
    "README.md",
)
TASK = "MAL Plex Metadata Provider"


def get(url):
    with urllib.request.urlopen(url, timeout=25) as response:
        data = response.read(4000001)
        if not data or len(data) > 4000000:
            raise ValueError("Unexpected download size")
        return data


def version(data):
    match = re.search(rb'^VERSION = "(\d+\.\d+\.\d+)"\r?$', data, re.M)
    if not match:
        raise ValueError("Missing provider version")
    return match[1].decode()


def release():
    sha = json.loads(
        get(f"https://api.github.com/repos/{REPO}/commits/provider-updates")
    )["sha"]
    if not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("Invalid GitHub revision")
    url = f"https://raw.githubusercontent.com/{REPO}/{sha}/"
    return url, version(get(url + "app.py"))


def stage(url, folder):
    requirements = get(url + "requirements.txt")
    if (
        requirements.splitlines()
        != (ROOT / "requirements.txt").read_bytes().splitlines()
    ):
        raise RuntimeError("Dependencies changed. Follow the new installation guide.")
    for name in FILES:
        print("Downloading", name)
        data = get(url + name)
        if name.endswith(".py"):
            compile(data, name, "exec")
        (folder / name).write_bytes(data)


def health():
    try:
        with urllib.request.urlopen("http://127.0.0.1:4567/health", timeout=2) as r:
            return json.load(r)["version"]
    except (OSError, ValueError, KeyError):
        return None


def switch(start, expected=None):
    command = "Start" if start else "Stop"
    script = f"""$ErrorActionPreference='Stop'
$t=Get-ScheduledTask -TaskPath '\\' -TaskName '{TASK}'
if ($t.Actions.WorkingDirectory -ne (Get-Location).Path) {{throw 'Wrong installation folder'}}
$t | {command}-ScheduledTask"""
    subprocess.run(
        [
            os.path.join(
                os.environ["SystemRoot"],
                "System32",
                "WindowsPowerShell",
                "v1.0",
                "powershell.exe",
            ),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        cwd=ROOT,
        check=True,
    )
    for _ in range(45):
        time.sleep(1)
        if health() == expected:
            return
    raise RuntimeError(f"{command} health check failed")


def install(folder, old, new):
    backup = Path(tempfile.mkdtemp(prefix="backup-" + old + "-", dir=ROOT))
    print("Backup:", backup)
    for name in FILES:
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, backup / name)
    switch(False)
    replaced = []
    try:
        for name in FILES:
            os.replace(folder / name, ROOT / name)
            replaced.append(name)
        switch(True, new)
    except BaseException:
        if len(replaced) == len(FILES):
            switch(False)
        for name in reversed(replaced):
            original = backup / name
            if original.exists():
                shutil.copy2(original, ROOT / name)
            else:
                (ROOT / name).unlink()
        switch(True, old)
        print("Restored", old)
        raise


def main():
    if os.name != "nt" or not ctypes.windll.shell32.IsUserAnAdmin():
        raise RuntimeError("Run as administrator on the Windows server.")
    if any((ROOT / p / "MALPlexProvider.exe").exists() for p in (".", "dist")):
        raise RuntimeError(
            "Executable detected. This updater requires a source installation."
        )
    old = version((ROOT / "app.py").read_bytes())
    url, new = release()
    print("Installed:", old, "Available:", new, url)
    if tuple(map(int, new.split("."))) <= tuple(map(int, old.split("."))):
        print("Already up to date.")
        return
    if (
        input("Maintenance idle? Install and restart now [y/N]? ").strip().lower()
        != "y"
    ):
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        folder = Path(tmp)
        stage(url, folder)
        if health() != old or version((folder / "app.py").read_bytes()) != new:
            raise RuntimeError("Check running provider and downloaded version.")
        install(folder, old, new)
    print("Provider running:", new)


if __name__ == "__main__":
    import msvcrt

    with (ROOT / ".update.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        main()
