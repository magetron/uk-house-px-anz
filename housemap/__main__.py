"""python -m housemap app | web | term | start | shortcut"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .config import APP_DIR, LOG, REPO_DIR, TERM_PORT, WEB_HOST, WEB_PORT

SERVERS = {"web": f"http://{WEB_HOST}:{WEB_PORT}/api/version", "term": f"http://{WEB_HOST}:{TERM_PORT}/ping"}


def _running(url) -> bool:
    try:
        return urllib.request.urlopen(url, timeout=1).status == 200
    except OSError:
        return False


def start_servers() -> dict:
    """Start the map and Claude pane servers in the background unless they're running; wait until they answer.
    The map server loads every home into memory first, which takes a little while."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # no console window
    APP_DIR.mkdir(parents=True, exist_ok=True)
    for cmd, url in SERVERS.items():
        if not _running(url):
            log = open(LOG, "ab")
            subprocess.Popen([str(pythonw if pythonw.exists() else sys.executable), "-m", "housemap", cmd],
                             cwd=REPO_DIR, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    for _ in range(600):
        if all(_running(url) for url in SERVERS.values()):
            break
        time.sleep(0.2)
    return {cmd: _running(url) for cmd, url in SERVERS.items()}


def main():
    p = argparse.ArgumentParser(prog="housemap")
    sub = p.add_subparsers(dest="cmd", required=True)
    web = sub.add_parser("web", help="run the map server in the foreground")
    web.add_argument("--port", type=int, default=WEB_PORT)
    sub.add_parser("term", help="run the Claude pane server in the foreground")
    sub.add_parser("start", help="start both servers in the background if they aren't running")
    sub.add_parser("app", help="open the app window (starts the servers, closing it stops them)")
    sub.add_parser("shortcut", help="(re)create House Map.lnk in the project folder")
    args = p.parse_args()
    if args.cmd == "web":
        from .web import main as run_web
        return run_web(args.port)
    if args.cmd == "term":
        from .terminal import main as run_term
        return run_term()
    if args.cmd == "app":
        from .window import main as run_window
        return run_window(start_servers)
    if args.cmd == "shortcut":
        from .window import make_shortcut
        return print(make_shortcut())
    if args.cmd == "start":
        return print(json.dumps(start_servers()))


if __name__ == "__main__":
    main()
