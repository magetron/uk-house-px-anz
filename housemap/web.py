"""The House Map server: the map page (Leaflet) on the left, Claude on the right (served by terminal.py), and the
JSON the map reads. Listens on 127.0.0.1 only; restarts itself when its code changes."""
import json
import time

from flask import Flask, abort, jsonify, render_template_string, request

from . import data
from .config import PICKS, TERM_PORT, TILES, WEB_HOST, WEB_PORT

app = Flask(__name__, static_folder="static", static_url_path="/static")
BOOT = str(time.time())  # new on every restart, so the page reloads after a code change
MAX_MARKERS = 4000
MAX_LIST = 200
MAX_SALE = 1500
MAX_AT = 500

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>House Map</title>
<link rel="icon" href="/static/icon.png">
<link rel="stylesheet" href="/static/vendor/leaflet/leaflet.css">
<link rel="stylesheet" href="/static/vendor/xterm.min.css">
<link rel="stylesheet" href="/static/app.css">
<script>
// Ctrl + / - / 0 zoom the whole window (window.py), as in Banker. Browser shortcuts are off in the window so that
// keys like Ctrl+F reach Claude. In a plain browser there's no pywebview and the browser's own zoom works.
addEventListener('keydown', e => {
  const step = {Equal: 1, NumpadAdd: 1, Minus: -1, NumpadSubtract: -1, Digit0: 0, Numpad0: 0}[e.code];
  const app = window.pywebview;
  if (step === undefined || !e.ctrlKey || e.altKey || !app || !app.api || !app.api.zoom) return;
  e.preventDefault();
  e.stopPropagation();
  app.api.zoom(step);
}, true);
</script>
</head><body>
<header>
  <h1>House Map</h1>
  <div id="search"><input id="q" placeholder="Place, postcode, council, or 28 N4 2WL" autocomplete="off"><ul id="suggest" hidden></ul></div>
  <span id="place" class="chip" hidden><span></span><button type="button" title="Show all places">×</button></span>
  <div class="group" id="types" title="Property type">
    <button data-v="F">Flat</button><button data-v="T">Terrace</button><button data-v="S">Semi</button><button data-v="D">Detached</button>
  </div>
  <div class="group" id="beds" title="Bedrooms: estimated from EPC rooms, or from floor area when the EPC has no room count">
    <button data-v="studio">Studio</button><button data-v="1">1</button><button data-v="2">2</button><button data-v="3">3</button><button data-v="4+">4+</button>
  </div>
  <label>Value £<input id="vmin" class="money" placeholder="min"> to <input id="vmax" class="money" placeholder="max"></label>
  <label>Gap <select id="gap"><option value="">any</option><option value="above">value above last sale</option>
    <option value="below">value below last sale</option></select></label>
  <label>Sold since <select id="since"><option value="">any year</option><option>2010</option><option>2015</option>
    <option>2020</option><option>2023</option><option>2025</option></select></label>
  <label>Sort <select id="sort">{% for k, v in sorts.items() %}<option value="{{ k }}">{{ v[1] }}</option>{% endfor %}</select></label>
  <label title="Include homes whose last sale looks below market (perhaps a part share, Right to Buy or family sale), and gaps beyond -50% or +100%"><input type="checkbox" id="odd"> odd sales</label>
  <span id="down" class="down" hidden>Map server not responding</span>
  <button id="lang" type="button" title="English / 中文">中文</button>
  <button id="toggle" type="button">Hide Claude</button>
</header>
<div id="panes">
  <aside id="side"><div id="tabs"><button data-tab="view" class="on">In view</button><button data-tab="sale" hidden>For sale</button><button data-tab="picks" hidden>Claude's picks</button></div>
    <div id="salesortbox" hidden><label>Sort <select id="salesort">{% for k, v in sale_sorts.items() %}<option value="{{ k }}">{{ v[1] }}</option>{% endfor %}</select></label>
      <label title="Leave out listings that give no floor area: their model value is a guess from bedrooms alone"><input type="checkbox" id="sized"> floor area given</label></div>
    <div id="summary"></div><ol id="list"></ol></aside>
  <div id="mapwrap"><div id="map"></div>
    <div id="legend"><div>Model value vs last sale, at today's local prices</div><div class="bar"></div>
      <div class="ticks"><span>-30%</span><span>0</span><span>+30%</span></div><div class="nosale"><i></i> no sale to compare: none since 1995, or an odd last sale</div></div>
    <div id="about"><details><summary>Data</summary>Values: our model (LightGBM blended with a neural network), Sep 2026 prices; last sale moved to Sep 2026 with the
      local UK HPI. Rent: ONS-anchored rent model. Contains HM Land Registry data © Crown copyright and database right 2026,
      licensed under the Open Government Licence v3.0. Contains OS data © Crown copyright and database right 2026.
      EPC data: MHCLG, Open Government Licence. Model estimates, not valuations.</details></div>
  </div>
  <div id="grip" title="Drag to resize"></div>
  <section id="claude"><div id="term"></div><div id="ended" hidden>Claude has stopped.<button>Reopen</button></div></section>
</div>
<script>const TERM_PORT = {{ term_port }}, TILES = {{ tiles|tojson }};</script>
<script src="/static/i18n.js"></script>
<script src="/static/vendor/leaflet/leaflet.js"></script>
<script src="/static/vendor/xterm.min.js"></script>
<script src="/static/vendor/addon-fit.min.js"></script>
<script src="/static/app.js"></script>
<script src="/static/claude.js"></script>
</body></html>"""


@app.before_request
def same_machine_only():
    """Refuse requests from other web pages: DNS-rebinding reads, and cross-site websocket connections (which
    could otherwise type into the Claude pane)."""
    origin = request.headers.get("Origin", "")
    hosts = ("127.0.0.1", "localhost")
    if request.host.split(":")[0] not in hosts or (origin and origin.split("//")[-1].split(":")[0] not in hosts):
        abort(403)


@app.get("/")
def page():
    return render_template_string(PAGE, term_port=TERM_PORT, tiles=TILES, sorts=data.SORTS, sale_sorts=data.SALE_SORTS)


@app.get("/api/version")
def api_version():
    picks = PICKS.stat().st_mtime if PICKS.exists() else 0
    return jsonify(v=BOOT, data=data.version(), picks=picks, listings=data.listings_version())


@app.get("/api/map")
def api_map():
    """Zoomed out: area summaries. Street level: one point per home."""
    zoom = int(request.args.get("zoom", 6))
    if zoom >= 15:
        return jsonify(level="homes", **data.markers(request.args, MAX_MARKERS))
    return jsonify(level="areas", areas=data.areas(request.args, "district" if zoom <= 12 else "sector"))


@app.get("/api/list")
def api_list():
    return jsonify(homes=data.homes(request.args, MAX_LIST))


@app.get("/api/listings")
def api_listings():
    return jsonify(data.listings(request.args, MAX_SALE))


@app.get("/api/at")
def api_at():
    """All homes at one point, e.g. every flat in a block."""
    return jsonify(homes=data.at(request.args, MAX_AT))


@app.get("/api/home/<home_id>")
def api_home(home_id):
    h = data.home(home_id)
    return jsonify(h) if h else abort(404)


@app.get("/api/places")
def api_places():
    return jsonify(data.places(request.args.get("q", "")))


@app.get("/api/picks")
def api_picks():
    """Homes Claude has picked out (work/app/picks.json: {"title": ..., "ids": [...], "notes": {id: text}})."""
    if not PICKS.exists():
        return jsonify(title="", homes=[])
    try:
        p = json.loads(PICKS.read_text(encoding="utf-8"))
    except ValueError:
        return jsonify(title="picks.json is not valid JSON", homes=[])
    homes = [h for h in (data.home(str(i)) for i in p.get("ids", [])[:500]) if h]
    notes = p.get("notes", {})
    for h in homes:
        h["note"] = notes.get(h["id"], "")
    return jsonify(title=p.get("title", "Claude's picks"), homes=homes)


def main(port=WEB_PORT):
    print(f"House Map: http://{WEB_HOST}:{port}")
    app.run(host=WEB_HOST, port=port, threaded=True, use_reloader=True)  # picks up Claude's code edits
