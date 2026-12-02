"""Share House Map with a friend in an ordinary browser: a read-only copy of the map and its For sale tab (no Claude
pane, no Claude's picks) on its own port, published through a named Cloudflare Tunnel at a fixed hostname that
Cloudflare Access protects (friends sign in with a one-time PIN sent to their email; who may sign in is set in
the Access policy in Cloudflare's Zero Trust dashboard).

    .venv/Scripts/python -m housemap.share     # Ctrl+C or closing the window stops sharing

Settings (work/app/share.json, outside git): {"hostname": "...", "tunnel_id": "...", "team": "...", "aud": "..."}:
the tunnel's id (`cloudflared tunnel create`), the Zero Trust team name (<team>.cloudflareaccess.com) and the
Access application's AUD tag. The tunnel reaches this viewer's port and nothing else (not the app window's map
server, not the Claude pane's server), and cloudflared turns away any request without a valid Access token for that
application, so a gap in the Access setup fails closed. cloudflared lives in this project's .venv, not on PATH.
"""
import json
import logging
import os
import posixpath
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, render_template_string, request, send_from_directory
from werkzeug.serving import make_server

from . import data
from .config import APP_DIR, HOMES, PLACES, TILES, WEB_HOST, WEB_PORT
from .web import MAX_AT, MAX_LIST, MAX_MARKERS, MAX_SALE, PAGE

VIEW_PORT = int(os.environ.get("HOUSEMAP_VIEW_PORT", WEB_PORT + 7))   # 54338 (54333 is another app's)
SETTINGS = APP_DIR / "share.json"
TUNNEL_CONFIG = APP_DIR / "share-tunnel.yml"       # written on every start, from SETTINGS
CF_LOG = APP_DIR / "share.log"                     # cloudflared's output
CREDENTIALS = Path.home() / ".cloudflared"         # <tunnel id>.json, written by `cloudflared tunnel create`
CLOUDFLARED = Path(os.environ.get("HOUSEMAP_CLOUDFLARED", Path(sys.executable).with_name("cloudflared.exe")))
STATIC = Path(__file__).with_name("static")
SHARED_STATIC = {"app.js", "app.css", "i18n.js", "icon.png"}   # plus vendor/leaflet/; never claude.js or xterm

# The app window's page, minus everything to do with Claude's pane. If web.PAGE changes so that something here no
# longer matches, the check below stops the viewer rather than serve a page with the pane in it.
CUT = [r"<script>(?:(?!</script>).)*pywebview(?:(?!</script>).)*</script>\s*",   # window zoom keys (app window only)
       r"<link [^>]*xterm[^>]*>\s*",
       r'<button id="toggle"[^>]*>.*?</button>\s*',
       r'<div id="grip"[^>]*></div>\s*',
       r'<section id="claude">.*?</section>\s*',
       r'<script src="/static/(?:vendor/xterm|vendor/addon-fit|claude)[^"]*"></script>\s*',
       r"TERM_PORT\s*=\s*\{\{\s*term_port\s*\}\},\s*"]
FORBIDDEN = ("claude.js", "xterm", "addon-fit", "TERM_PORT", "term_port", 'id="claude"', "Hide Claude", 'id="grip"')
VIEW_PAGE = PAGE
for pattern in CUT:
    VIEW_PAGE = re.sub(pattern, "", VIEW_PAGE, flags=re.S)
if left := [s for s in FORBIDDEN if s in VIEW_PAGE]:
    raise SystemExit(f"housemap.share: the map page has changed and still mentions {left}; update CUT in share.py")

app = Flask(__name__, static_folder=None)
BOOT = str(time.time())
public_host = None                                 # the shared hostname, from SETTINGS


@app.before_request
def tunnel_or_this_pc_only():
    """Only this PC and the shared hostname (no DNS-rebinding reads from other sites)."""
    ok = lambda h: h in ("127.0.0.1", "localhost") or (public_host is not None and h == public_host)
    origin = request.headers.get("Origin", "")
    if not ok(request.host.split(":")[0].lower()) or (origin and not ok((urlsplit(origin).hostname or "").lower())):
        abort(403)


@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    return r


def _versioned(m) -> str:
    """/static/app.js -> /static/app.js?v=<file time>: Cloudflare tells browsers to keep scripts and styles for
    hours, so a changed file needs a new address."""
    f = STATIC / m.group(1)
    return f'/static/{m.group(1)}?v={int(f.stat().st_mtime)}"' if f.is_file() else m.group(0)


@app.get("/")
def page():
    html = render_template_string(VIEW_PAGE, tiles=TILES, sorts=data.SORTS, sale_sorts=data.SALE_SORTS)
    return re.sub(r'/static/([\w./-]+\.(?:js|css))"', _versioned, html)


@app.get("/static/<path:name>")
def static_file(name):
    name = posixpath.normpath(name)
    if ".." in name.split("/") or not (name in SHARED_STATIC or name.startswith("vendor/leaflet/")):
        abort(404)
    return send_from_directory(STATIC, name)


@app.get("/api/version")
def api_version():
    return jsonify(v=BOOT, data=data.version(), picks=0, listings=data.listings_version())   # picks 0: no tab


@app.get("/api/picks")
def not_shared():
    return jsonify(title="", homes=[]), 404                           # empty, so the page carries on without them


@app.get("/api/listings")
def api_listings():
    return jsonify(data.listings(request.args, MAX_SALE))


@app.get("/api/map")
def api_map():
    zoom = int(request.args.get("zoom", 6))
    if zoom >= 15:
        return jsonify(level="homes", **data.markers(request.args, MAX_MARKERS))
    return jsonify(level="areas", areas=data.areas(request.args, "district" if zoom <= 12 else "sector"))


@app.get("/api/list")
def api_list():
    return jsonify(homes=data.homes(request.args, MAX_LIST))


@app.get("/api/at")
def api_at():
    return jsonify(homes=data.at(request.args, MAX_AT))


@app.get("/api/home/<home_id>")
def api_home(home_id):
    h = data.home(home_id)
    return jsonify(h) if h else abort(404)


@app.get("/api/places")
def api_places():
    return jsonify(data.places(request.args.get("q", "")))


def _no_build():
    """The app window's map server rebuilds the database after `hpx homes`; two processes building it would clash."""
    abort(503, "The map data is being updated. Try again in a few minutes.")


def _let_go_when_stale():
    """Close the database once homes.parquet is newer, so the app window can replace the file (Windows won't replace
    a file another process has open)."""
    while True:
        time.sleep(15)
        with data._lock:
            try:
                stale = data.DB.stat().st_mtime < max(HOMES.stat().st_mtime, PLACES.stat().st_mtime)
            except OSError:
                stale = True
            if stale and data._con is not None:
                data._con.close()
                data._con = None


def settings() -> dict:
    """share.json, checked: every value goes into cloudflared's config file."""
    pattern = {"hostname": r"[a-z0-9-]+(\.[a-z0-9-]+)+", "tunnel_id": r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}",
               "team": r"[a-z0-9-]+", "aud": r"[0-9a-f]{64}"}
    try:
        s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"Not sharing: can't read {SETTINGS} ({e}). See README, House Map, Sharing.")
    bad = [k for k, p in pattern.items() if not re.fullmatch(p, str(s.get(k, "")).strip().lower())]
    if bad:
        sys.exit(f"Not sharing: {SETTINGS} has no valid {', '.join(bad)}. See README, House Map, Sharing.")
    return {k: str(s[k]).strip().lower() for k in pattern}


def write_tunnel_config(s: dict) -> None:
    """Only the shared hostname, only to this viewer, and only with a valid Access token for its application."""
    creds = CREDENTIALS / f"{s['tunnel_id']}.json"
    if not creds.exists():
        sys.exit(f"Not sharing: {creds} is missing (it is written by `cloudflared tunnel create`).")
    TUNNEL_CONFIG.write_text(f"""# Written by housemap.share on every start; edit work/app/share.json instead.
tunnel: {s['tunnel_id']}
credentials-file: {creds.as_posix()}
no-autoupdate: true
ingress:
  - hostname: {s['hostname']}
    service: http://{WEB_HOST}:{VIEW_PORT}
    originRequest:
      access:
        required: true
        teamName: {s['team']}
        audTag:
          - {s['aud']}
  - service: http_status:404
""", encoding="utf-8")


def main():
    global public_host
    s = settings()
    if not CLOUDFLARED.exists():
        sys.exit(f"Not sharing: {CLOUDFLARED} is missing (see README, House Map, Sharing).")
    write_tunnel_config(s)
    public_host = s["hostname"]
    data.build = _no_build
    logging.getLogger("werkzeug").setLevel(logging.ERROR)     # no line per request in this window
    try:
        server = make_server(WEB_HOST, VIEW_PORT, app, threaded=True)
    except (OSError, SystemExit):                  # werkzeug exits when it can't bind
        sys.exit(f"Not sharing: port {VIEW_PORT} is in use. Is House Map already being shared in another window? "
                 "(Set HOUSEMAP_VIEW_PORT to use another port.)")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=_let_go_when_stale, daemon=True).start()
    try:
        data.connection()                          # open the database now, not on the friend's first request
    except Exception:
        print("The map data needs updating: open House Map on this PC once, and the shared map will follow.")

    proc = subprocess.Popen([str(CLOUDFLARED), "tunnel", "--config", str(TUNNEL_CONFIG), "run"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    print(f"Starting the tunnel for https://{public_host} ...")
    try:
        with open(CF_LOG, "w", encoding="utf-8") as log:
            up = False
            for line in proc.stdout:
                log.write(line)
                log.flush()
                if not up and "Registered tunnel connection" in line:
                    up = True
                    print(f"Sharing at https://{public_host} (Cloudflare Access: one-time PIN for the emails in your "
                          "Access policy). Ctrl+C or close this window to stop.")
                elif " ERR " in line:
                    print(line.rstrip())
        print(f"cloudflared stopped (exit code {proc.wait()}); see {CF_LOG}")
    except KeyboardInterrupt:
        print("Stopping...")
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        server.shutdown()
    print("Sharing stopped.")


if __name__ == "__main__":
    main()
