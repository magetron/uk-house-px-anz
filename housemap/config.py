"""Paths and ports. The data comes from the hpx pipeline (`python -m hpx homes`); the app's own state (window
profile, log, Claude pane conversation, Claude's picks) lives in the work folder, outside git."""
import os
from pathlib import Path

from hpx import config as hpx

REPO_DIR = Path(__file__).resolve().parents[1]      # the Claude pane runs here (CLAUDE.md)
APP_DIR = Path(os.environ.get("HOUSEMAP_HOME", hpx.WORK / "app"))
HOMES = hpx.WORK / "homes.parquet"
PLACES = hpx.WORK / "places.parquet"
CPIH = hpx.WORK / "cpih.parquet"                   # consumer prices (ONS CPIH), for a last sale plus inflation
HPI = hpx.WORK / "hpi.parquet"                     # UK HPI: its latest month is the model's month
LISTINGS = hpx.WORK / "listings.parquet"           # homes for sale with asking prices, if collected (optional)
PICKS = APP_DIR / "picks.json"                     # homes Claude has picked out, shown as their own layer
LOG = APP_DIR / "housemap.log"

WEB_HOST = "127.0.0.1"
WEB_PORT = int(os.environ.get("HOUSEMAP_PORT", 54331))
TERM_PORT = int(os.environ.get("HOUSEMAP_TERM_PORT", WEB_PORT + 1))
# OpenStreetMap's standard tiles; their policy asks apps not to hard-code the URL, so it can be switched here.
TILES = os.environ.get("HOUSEMAP_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
