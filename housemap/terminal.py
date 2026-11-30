"""The Claude pane (adapted from Banker's): runs the Claude Code CLI in a pseudo-terminal and relays it to the page over a websocket.

It runs as its own small server (TERM_PORT), so the dashboard server can restart after code edits
without ending the Claude session. There is one Claude session; pages attach to it and detach again,
so reloading or closing the window doesn't end it. Messages from the page: "i<keystrokes>" or
"r<cols>,<rows>". Messages to the page: raw terminal output.
"""
import collections
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from flask import Flask
from flask_sock import Sock
from winpty import PtyProcess

from .config import APP_DIR, REPO_DIR, TERM_PORT, WEB_HOST

SESSION_FILE = APP_DIR / "pane-session.txt"  # the pane's conversation id, reopened whenever Claude restarts


def claude_exe() -> str:
    """`claude` on PATH, else the newest copy that ships with the Claude desktop app."""
    if found := os.environ.get("HOUSEMAP_CLAUDE") or shutil.which("claude"):
        return found
    copies = sorted(Path(os.environ.get("APPDATA", "")).glob("Claude/claude-code/*/*/claude.exe"),
                    key=lambda p: [int(n) for n in re.findall(r"\d+", p.parts[-3])])
    if not copies:
        raise FileNotFoundError("Claude Code not found: install it, or set HOUSEMAP_CLAUDE to claude.exe")
    return str(copies[-1])


BACKLOG = 200_000  # characters of recent output replayed to a page that (re)attaches
_lock = threading.Lock()
_session = {"proc": None, "pages": set(), "backlog": collections.deque(), "size": 0, "winsize": (30, 100), "last_output": 0}


def _nudge(proc, rows, cols) -> None:
    """Change the width and back, which makes Claude redraw its whole screen. Without the pause it doesn't."""
    proc.setwinsize(rows, max(cols - 1, 20))
    time.sleep(0.3)
    proc.setwinsize(rows, cols)


def _redraw_after_start(proc) -> None:
    """A resumed conversation first comes out with lines overlapping, until a resize makes Claude redraw it.
    So redraw once, as soon as its start-up output has stopped."""
    while proc.isalive():
        time.sleep(0.25)
        if _session["last_output"] and time.time() - _session["last_output"] > 1.5:
            return _nudge(proc, *_session["winsize"])


def _env() -> dict:
    """Claude's environment. If this server was started from inside another Claude session, its CLAUDE*/ANTHROPIC_*
    variables would make the pane a child of that session (no saved transcripts, borrowed login), so start clean."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC_", "MCP_"))}
    # The pane runs the desktop app's copy of Claude Code. The app installs its updates, and the pane starts the newest
    # copy each time. Claude Code's own updater fails on that copy ("Auto-update failed"), so turn it off, as the
    # desktop app does for its own sessions.
    env["DISABLE_AUTOUPDATER"] = "1"
    return env


def _start(rows, cols) -> None:
    """Start Claude in the repo (CLAUDE.md), at the page's size. Call with _lock held."""
    env = _env()
    argv = [claude_exe(), "--strict-mcp-config"]           # no MCP servers: the data is read with DuckDB
    # Reopen the pane's own conversation rather than starting blank (--continue could pick up another
    # Claude session that ran in this folder).
    sid = SESSION_FILE.read_text().strip() if SESSION_FILE.exists() else ""
    if sid:
        argv += ["--resume", sid]
    else:
        sid = str(uuid.uuid4())
        SESSION_FILE.write_text(sid)
        argv += ["--session-id", sid]
    proc = PtyProcess.spawn(argv, cwd=str(REPO_DIR), env=env, dimensions=(rows, cols))
    _session.update(proc=proc, backlog=collections.deque(), size=0, winsize=(rows, cols), last_output=0)
    threading.Thread(target=_pump, args=(proc, time.time()), daemon=True).start()
    threading.Thread(target=_redraw_after_start, args=(proc,), daemon=True).start()


def _pump(proc, started) -> None:
    """Copy Claude's output to every attached page, keeping a backlog, until Claude exits."""
    while True:
        try:
            data = proc.read(4096)
        except Exception:  # EOFError once Claude exits
            break
        with _lock:
            _session["last_output"] = time.time()
            _session["backlog"].append(data)
            _session["size"] += len(data)
            while _session["size"] > BACKLOG:
                _session["size"] -= len(_session["backlog"].popleft())
            pages = list(_session["pages"])
        for ws in pages:
            try:
                ws.send(data)
            except Exception:
                pass
    if time.time() - started < 10:  # it couldn't even open the saved conversation: start fresh next time
        SESSION_FILE.unlink(missing_ok=True)
    with _lock:
        pages = list(_session["pages"])
        _session["pages"].clear()
        if _session["proc"] is proc:
            _session["proc"] = None
    for ws in pages:  # the page then offers to start a new session
        try:
            ws.close()
        except Exception:
            pass


def _size(msg) -> tuple[int, int]:
    cols, rows = map(int, msg[1:].split(","))
    return rows, cols


def serve(ws) -> None:
    """Attach a page to the Claude session, starting one if none is running. Leaving the page only detaches."""
    try:
        msg = ws.receive()
        while not msg.startswith("r"):  # the page sends its size first (once it's visible, if the pane is hidden)
            msg = ws.receive()
        rows, cols = _size(msg)
        with _lock:
            running = _session["proc"] is not None and _session["proc"].isalive()
            if not running:
                _start(rows, cols)
            proc = _session["proc"]
            _session["winsize"] = (rows, cols)
            if _session["backlog"]:
                ws.send("".join(_session["backlog"]))  # under the lock, so it arrives before anything newer
            _session["pages"].add(ws)
        if running:  # so Claude redraws its screen for the new page
            _nudge(proc, rows, cols)
        while proc.isalive():
            msg = ws.receive()
            if msg.startswith("i"):
                proc.write(msg[1:])
            elif msg.startswith("r"):
                _session["winsize"] = _size(msg)
                proc.setwinsize(*_session["winsize"])
    except Exception:  # page closed or reloaded; Claude carries on
        pass
    finally:
        with _lock:
            _session["pages"].discard(ws)


def main(port=TERM_PORT):
    from .web import same_machine_only
    app = Flask(__name__)
    app.before_request(same_machine_only)
    app.get("/ping")(lambda: "ok")
    Sock(app).route("/claude")(serve)
    print(f"House Map Claude pane: ws://{WEB_HOST}:{port}/claude")
    app.run(host=WEB_HOST, port=port, threaded=True)
