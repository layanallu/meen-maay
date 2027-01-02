"""One command to run the project:

    python start.py            asks for keys the first time, then starts
    python start.py --setup    change the keys
    python start.py --demo     no keys: callers read written lines
    python start.py --live     tries the live call, where you can cut in. Needs a paid OpenAI key
    python start.py --game     the whole game with live calls and every agent. Same paid key, stops at $5
    python start.py --phone    also opens a link and a QR code for a real phone
"""

import os
import socket
import sys
import threading
import webbrowser

if sys.version_info < (3, 11):
    sys.exit("Python 3.11 or newer is needed. This is " + sys.version.split()[0])

try:
    import uvicorn

    from app import setup, tunnel
except ModuleNotFoundError as missing:
    sys.exit(f"{missing.name} is not installed. Run this first:\n\n    pip install -r requirements.txt\n")


def free_port(first: int = 8000) -> int:
    for port in range(first, first + 20):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)):
                return port
    sys.exit("Ports 8000 to 8019 are all in use. Close another server and try again.")


def main() -> None:
    options = set(sys.argv[1:])
    if options & {"-h", "--help"}:
        return print(__doc__)
    program = tunnel.ensure() if "--phone" in options else None
    if program:
        os.environ.setdefault("CLIENT_IP_HEADER", "cf-connecting-ip")  # Cloudflare sets it on every request
    if "--live" in options:
        setup.run_live()
    if "--game" in options:
        setup.run_game()
    if "--demo" in options:
        os.environ["DEMO_MODE"] = "1"
    elif not options & {"--live", "--game"} and sys.stdin.isatty() and ("--setup" in options or not any(setup.saved().values())):
        setup.run()

    from app import config  # Read only now, after the keys are in place

    spoken = config.OPENAI_API_KEY and ("--live" in options or config.LIVE_CALLS)
    models = ", ".join(config.PROVIDERS[name]["label"] for name in config.LLM_CHAIN)
    port = free_port()
    address = f"http://localhost:{port}" + ("/live.html" if "--live" in options else "")
    print("\nMeen Maay")
    print(f"  Callers  {'GPT-Live alone, the other agents are off' if '--live' in options else 'written lines, demo mode' if config.DEMO_MODE else models}")
    print(f"  Voice    {'GPT-Live' if spoken else 'Groq, Saudi Arabic' if config.PROVIDERS['groq']['key'] and not config.DEMO_MODE else 'the browser. Edge has an Arabic voice'}")
    print(f"  Open     {address}  in Edge or Chrome, and allow the microphone")
    print("  Stop     Ctrl+C\n")
    if not program:
        threading.Timer(1.5, webbrowser.open, [address]).start()
        return uvicorn.run("app.main:app", port=port, log_level="warning")
    link = tunnel.start(program, port)
    try:
        uvicorn.run("app.main:app", port=port, log_level="warning")
    finally:
        link.terminate()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped.")
