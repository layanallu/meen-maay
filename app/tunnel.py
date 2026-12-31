"""A temporary https link, so a real phone can open the app and use its microphone. Needs Cloudflare's free cloudflared."""

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

URL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
PATIENCE = 45


def find() -> str | None:
    """The program, even in a window that was open before it was installed."""
    found = shutil.which("cloudflared")
    if found or os.name != "nt":
        return found
    places = [Path(os.getenv(name, "")) / "cloudflared" / "cloudflared.exe" for name in ("ProgramFiles(x86)", "ProgramFiles")]
    places.append(Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe")
    return next((str(place) for place in places if place.is_file()), None)


def ensure() -> str:
    """Return the program, and offer to install it on Windows."""
    program = find()
    if not program and os.name == "nt" and shutil.which("winget"):
        print("\nThe phone link needs cloudflared, a free program from Cloudflare.")
        if input("Install it now? [Y/n] ").strip().lower() not in {"n", "no"}:
            subprocess.run(["winget", "install", "--id", "Cloudflare.cloudflared", "-e"])
            program = find()
    if not program:
        sys.exit("cloudflared is not installed. Get it, then run this again:\n\n"
                 "    Windows  winget install --id Cloudflare.cloudflared\n    macOS    brew install cloudflared\n")
    return program


def show(url: str) -> None:
    print("\n" + "=" * 60)
    try:
        import segno
        segno.make(url).terminal(compact=True)
    except Exception:  # Without the package, or in a window that cannot draw it, the link is enough
        pass
    print(f"  Scan with the phone camera, or open:\n\n  {url}\n")
    print("  Allow the microphone. Keep this window open.")
    print("  Anyone with this link uses your keys. Ctrl+C closes it.")
    print("=" * 60 + "\n", flush=True)


def start(program: str, port: int) -> subprocess.Popen:
    """Open the link beside the server, and show it once it can be reached."""
    process = subprocess.Popen([program, "tunnel", "--url", f"http://localhost:{port}"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    shown = threading.Event()

    def follow() -> None:
        url, last = "", ""
        for line in process.stdout:  # Read to the end, or the program stops when its output fills up
            last = line.strip() or last
            url = url or (match.group() if (match := URL_RE.search(line)) else "")
            if url and "Registered tunnel connection" in line and not shown.is_set():
                shown.set()
                show(url)
        if process.wait() and not shown.is_set():
            shown.set()
            print(f"\nThe phone link did not open. The app still works on this computer.\n  {last[:300]}\n", flush=True)

    def remind() -> None:
        if not shown.wait(PATIENCE) and process.poll() is None:
            print("\nThe phone link is taking long. Check the internet, or press Ctrl+C and try again.\n", flush=True)

    print("  Phone    opening a link, a few seconds...\n", flush=True)
    for job in (follow, remind):
        threading.Thread(target=job, daemon=True).start()
    return process
