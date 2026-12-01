"""What the map asks for: homes in view (filtered and sorted), area summaries when zoomed out, and place search.

Reads a DuckDB copy of work/homes.parquet (work/app/homes.duckdb), rebuilt whenever the Parquet file is newer.
The copy is sorted in narrow bands of latitude, then by longitude, so a query for the visible map only reads the
row groups whose latitude and longitude ranges overlap it.
"""
import datetime
import functools
import re
import threading

import duckdb

from .config import APP_DIR, CPIH, HOMES, HPI, LISTINGS, PLACES

DB = APP_DIR / "homes.duckdb"
SORTS = {  # key: (SQL, label shown in the app)
    "gap_desc": ("gap_pct DESC NULLS LAST", "Value furthest above last sale"),
    "gap_asc": ("gap_pct ASC NULLS LAST", "Value furthest below last sale"),
    "gap_abs": ("abs(gap_pct) DESC NULLS LAST", "Biggest gap either way"),
    "yield_desc": ("yield_pct DESC NULLS LAST", "Highest gross yield"),
    "value_asc": ("value ASC", "Cheapest"),
    "value_desc": ("value DESC", "Dearest"),
    "recent": ("last_date DESC NULLS LAST", "Sold most recently"),
}
TYPES = {"F", "T", "S", "D"}
PLAUSIBLE = (-50, 100)              # gap % kept in gap-sorted lists unless "odd sales" is ticked
BEDS = {"studio", "1", "2", "3", "4+"}
WANTED = ["id", "lat", "lon", "exact", "postcode", "district", "ptype", "beds", "area_m2", "build_year", "energy",
          "floor", "duration", "saon", "paon", "street", "town", "last_price", "last_date", "last_price_now",
          "last_new_build", "n_sales", "value", "value_lo", "value_hi", "rent_month", "gap_pct", "yield_pct", "odd_sale",
          "prev_price_now", "prev_date", "beds_from_area"]
LIST_COLS = ""                                     # the wanted columns the current data has (set on connecting)
ODD = "FALSE"                                      # SQL: the last sale looks below market (when the data says)
_lock = threading.Lock()
_con = None


def connection() -> duckdb.DuckDBPyConnection:
    """A cursor on the read-only database, building it first if homes.parquet is newer (about a minute)."""
    global _con
    with _lock:
        stale = not DB.exists() or DB.stat().st_mtime < max(HOMES.stat().st_mtime, PLACES.stat().st_mtime)
        if stale and _con is not None:             # homes were rebuilt while the app was open
            _con.close()
            _con = None
        if _con is None:
            if stale:
                build()
            _con = duckdb.connect(str(DB), read_only=True)
            _con.execute("SET threads = 4")
            have = {r[0] for r in _con.execute("DESCRIBE homes").fetchall()}
            global LIST_COLS, ODD
            LIST_COLS = ", ".join(f"strftime({c}, '%Y-%m-%d') AS {c}" if c.endswith("_date") else c
                                  for c in WANTED if c in have)
            ODD = "coalesce(odd_sale, FALSE)" if "odd_sale" in have else "FALSE"
        return _con.cursor()


def build() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DB.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    con.execute("SET threads = 4")
    con.execute(f"""CREATE TABLE homes AS SELECT * EXCLUDE (uprn) FROM '{HOMES.as_posix()}'
                    ORDER BY floor(lat * 50), lon""")
    con.execute(f"CREATE TABLE places AS SELECT *, upper(name) AS key FROM '{PLACES.as_posix()}'")
    con.close()
    DB.unlink(missing_ok=True)
    tmp.rename(DB)


def version() -> float:
    return HOMES.stat().st_mtime if HOMES.exists() else 0.0


def _num(args, key):
    try:
        v = float(args.get(key, ""))
        return v if v == v else None
    except ValueError:
        return None


PLACE_COLS = {"council": "la_code", "district": "district", "town": "town", "locality": "locality",
              "postcode": "postcode"}


def where(args, use_bbox: bool = True) -> tuple[str, list]:
    """SQL conditions and parameters from the page's filters (every value is checked or passed as a parameter)."""
    conds, params = ["TRUE"], []
    if use_bbox:
        bbox = [float(x) for x in args.get("bbox", "-180,-90,180,90").split(",")]
        conds.append("lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?")
        params += [bbox[0], bbox[2], bbox[1], bbox[3]]
    kind, _, code = args.get("place", "").partition(":")
    if kind in PLACE_COLS and code:
        conds.append(f"{PLACE_COLS[kind]} = ?")
        params.append(code)
    types = [t for t in args.get("types", "").split(",") if t in TYPES]
    if types:
        conds.append(f"ptype IN ({', '.join('?' * len(types))})")
        params += types
    beds = [b for b in args.get("beds", "").split(",") if b in BEDS]
    if beds:
        conds.append(f"beds IN ({', '.join('?' * len(beds))})")
        params += beds
    for key, sql in (("vmin", "value >= ?"), ("vmax", "value <= ?"), ("mingap", "abs(gap_pct) >= ?"),
                     ("since", "last_date >= make_date(CAST(? AS INTEGER), 1, 1)")):
        v = _num(args, key)
        if v is not None:
            conds.append(sql)
            params.append(v)
    gap = args.get("gap", "")
    if gap == "above":
        conds.append("gap_pct > 0")
    elif gap == "below":
        conds.append("gap_pct < 0")
    if args.get("sold") == "1" or gap in ("above", "below"):
        conds.append("last_price IS NOT NULL")
    if (gap or _num(args, "mingap") is not None) and args.get("odd") != "1":
        conds.append(f"NOT {ODD}")                 # an odd last sale says little about the home's value
    return " AND ".join(conds), params


def homes(args, limit: int) -> list[dict]:
    cur = connection()                             # first: connecting sets LIST_COLS and ODD
    w, params = where(args, use_bbox=not args.get("place"))     # a chosen place: the whole place, wherever the map is
    sort = args.get("sort", "gap_desc")
    if sort.startswith("gap"):                     # a list sorted by the gap only makes sense for homes that sold
        w += " AND gap_pct IS NOT NULL"
        if args.get("odd") != "1":                 # leave out last sales that look below market, and extreme gaps
            w += f" AND NOT {ODD} AND gap_pct BETWEEN {PLAUSIBLE[0]} AND {PLAUSIBLE[1]}"
    order = SORTS.get(sort, SORTS["gap_desc"])[0]
    rows = cur.execute(f"SELECT {LIST_COLS} FROM homes WHERE {w} ORDER BY {order} LIMIT {int(limit)}", params)
    cols = [d[0] for d in rows.description]
    return [dict(zip(cols, r)) for r in rows.fetchall()]


SALE_COLS = ["id", "lat", "lon", "address", "district", "ptype", "subtype", "beds", "bedrooms", "bathrooms", "area_m2",
             "tenure", "price", "price_qualifier", "model_value", "model_lo", "model_hi", "model_from", "home_dist",
             "home_saon", "home_paon", "home_street", "home_postcode", "gap_pct", "usual_gap", "rel_gap_pct", "shared_ownership", "retirement", "cash_only", "short_lease", "auction", "development", "ordinary",
             "added_or_reduced", "agent", "url"]


SALE_SORTS = {  # key: (SQL, label shown in the app); the gap is the model value vs the asking price
    "area": ("rel_gap_pct DESC NULLS LAST", "Cheap for their area (gap vs the district's usual)"),
    "below": ("gap_pct DESC NULLS LAST", "Biggest gap: model above asking, %"),
    "pounds": ("model_value - price DESC NULLS LAST", "Biggest gap: model above asking, £"),
    "abs": ("abs(gap_pct) DESC NULLS LAST", "Biggest gap either way, %"),
    "above": ("gap_pct ASC NULLS LAST", "Biggest gap: model below asking, %"),
}


def listings_version() -> float:
    return LISTINGS.stat().st_mtime if LISTINGS.exists() else 0.0


def listings(args, limit: int) -> dict:
    """Homes for sale in view (work/listings.parquet, read directly: it is small), filtered like the homes and
    sorted by how cheap each is against the model compared with other listings in its district."""
    if not LISTINGS.exists():
        return {"count": 0, "homes": []}
    bbox = [float(x) for x in args.get("bbox", "-180,-90,180,90").split(",")]
    conds, params = ["lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?"], [bbox[0], bbox[2], bbox[1], bbox[3]]
    types = [t for t in args.get("types", "").split(",") if t in TYPES]
    if types:
        conds.append(f"(ptype IN ({', '.join('?' * len(types))})" + (" OR ptype = 'H')" if set(types) - {"F"} else ")"))
        params += types
    beds = [b for b in args.get("beds", "").split(",") if b in BEDS]
    if beds:
        conds.append(f"beds IN ({', '.join('?' * len(beds))})")
        params += beds
    for key, sql in (("vmin", "price >= ?"), ("vmax", "price <= ?")):
        v = _num(args, key)
        if v is not None:
            conds.append(sql)
            params.append(v)
    if args.get("sized") == "1":                   # without a floor area the model value is a guess from bedrooms
        conds.append("area_m2 IS NOT NULL")
    if args.get("odd") != "1":                     # short leases, shared ownership, retirement, auctions, new homes,
        conds.append("ordinary")                   # and gaps too big to be a price (mostly part shares, short leases)
        conds.append(f"(gap_pct IS NULL OR gap_pct BETWEEN {PLAUSIBLE[0]} AND {PLAUSIBLE[1]})")
    cur = connection()
    src = f"read_parquet('{LISTINGS.as_posix()}')"
    w = " AND ".join(conds)
    n = cur.execute(f"SELECT count(*) FROM {src} WHERE {w}", params).fetchone()[0]
    have = {r[0] for r in cur.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()}
    rows = cur.execute(f"""SELECT {', '.join(c for c in SALE_COLS if c in have)} FROM {src} WHERE {w}
                           ORDER BY {SALE_SORTS.get(args.get("salesort"), SALE_SORTS["area"])[0]}
                           LIMIT {int(limit)}""", params)
    cols = [d[0] for d in rows.description]
    return {"count": n, "homes": [dict(zip(cols, r)) for r in rows.fetchall()]}


def markers(args, limit: int) -> dict:
    """Points for the map at street level, as parallel arrays (smaller than one object per home)."""
    cur = connection()
    w, params = where(args)
    n = cur.execute(f"SELECT count(*) FROM homes WHERE {w}", params).fetchone()[0]
    order = SORTS.get(args.get("sort", ""), SORTS["gap_desc"])[0]
    if ODD != "FALSE":                             # odd last sales after the rest when there are more than fit
        order = f"{ODD}, {order}"
    rows = cur.execute(f"""SELECT id, round(lat, 6), round(lon, 6), CASE WHEN {ODD} THEN NULL ELSE round(gap_pct, 1) END,
                                  value, ptype
                           FROM homes WHERE {w} ORDER BY {order} LIMIT {int(limit)}""", params).fetchall()
    keys = ["id", "lat", "lon", "gap", "value", "ptype"]
    return {"count": n, **{k: [r[i] for r in rows] for i, k in enumerate(keys)}}


def areas(args, level: str) -> list[dict]:
    """Filtered homes in view, summarised by postcode district or sector."""
    cur = connection()
    w, params = where(args)
    key = ("district" if level == "district"
           else "district || ' ' || left(split_part(postcode, ' ', 2), 1)")
    rows = cur.execute(f"""
        SELECT {key} AS area, count(*) AS homes, median(lat) AS lat, median(lon) AS lon,
               median(value) AS value, median(gap_pct) FILTER (WHERE NOT {ODD}) AS gap,
               count(gap_pct) FILTER (WHERE NOT {ODD}) AS sold, median(yield_pct) AS yld
        FROM homes WHERE {w} GROUP BY 1 HAVING count(*) >= 3""", params)
    cols = [d[0] for d in rows.description]
    return [dict(zip(cols, r)) for r in rows.fetchall()]


@functools.cache
def _cpih() -> tuple[dict, object]:
    """ONS CPIH by month, and the model's month (the latest UK HPI month)."""
    with duckdb.connect() as con:
        ref = con.execute(f"SELECT max(month) FROM '{HPI.as_posix()}'").fetchone()[0]
        return dict(con.execute(f"SELECT month, cpih FROM '{CPIH.as_posix()}'").fetchall()), ref


def plus_inflation(price, when) -> float | None:
    """A price moved with consumer prices (CPIH) from its month to the model's month, or None without the data."""
    if price is None or price != price or when is None or not (CPIH.exists() and HPI.exists()):
        return None
    cpih, ref = _cpih()
    month = datetime.date.fromisoformat(str(when)[:7] + "-01")     # a date, timestamp or ISO string
    return round(price * cpih[ref] / cpih[month]) if month in cpih and ref in cpih else None


def home(home_id: str) -> dict | None:
    cur = connection()
    rows = cur.execute(f"SELECT {LIST_COLS}, la_code, region, tenure_epc, locality FROM homes WHERE id = ?", [home_id])
    r = rows.fetchone()
    if not r:
        return None
    h = dict(zip([d[0] for d in rows.description], r))
    h["last_price_cpih"] = plus_inflation(h.get("last_price"), h.get("last_date"))
    return h


def at(args, limit: int) -> list[dict]:
    """Every home matching the filters at one map point (a block of flats shares its building's point), in flat and
    house number order."""
    lat, lon = _num(args, "lat"), _num(args, "lon")
    if lat is None or lon is None:
        return []
    cur = connection()
    w, params = where(args, use_bbox=False)
    rows = cur.execute(f"""SELECT {LIST_COLS} FROM homes WHERE {w} AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?
                           ORDER BY try_cast(regexp_extract(coalesce(saon, ''), '\\d+') AS INT) NULLS FIRST, saon,
                                    try_cast(regexp_extract(coalesce(paon, ''), '\\d+') AS INT), paon
                           LIMIT {int(limit)}""", params + [lat - 1e-6, lat + 1e-6, lon - 1e-6, lon + 1e-6])
    cols = [d[0] for d in rows.description]
    return [dict(zip(cols, r)) for r in rows.fetchall()]


POSTCODE = re.compile(r"^(.*?)\s*([A-Z]{1,2}\d[A-Z\d]?) ?(\d[A-Z]{2})$")


def find_homes(cur, rest: str, postcode: str) -> list[dict]:
    """Homes in a postcode whose flat or house number (or, without a number, name) matches: '28' or 'Flat 28' in
    '28 N4 2WL'."""
    num = re.search(r"\d+[A-Z]?\b", rest)
    if num:
        pat = rf"(^|[^0-9A-Z]){num.group(0)}([^0-9A-Z]|$)"
        cond, params = "(regexp_matches(coalesce(saon, ''), ?) OR regexp_matches(coalesce(paon, ''), ?))", [pat, pat]
    else:
        cond, params = "contains(concat_ws(' ', saon, paon, street), ?)", [rest]
    rows = cur.execute(f"""
        SELECT concat_ws(', ', saon, CASE WHEN regexp_matches(paon, '^\\d+[A-Z]?$') THEN paon || ' ' || street
                                          ELSE concat_ws(', ', paon, street) END) AS name,
               'home' AS kind, id AS code, 1 AS homes, lat, lon, postcode, ptype, beds, value
        FROM homes WHERE postcode = ? AND {cond}
        ORDER BY saon NULLS LAST, paon LIMIT 10""", [postcode] + params)
    cols = [d[0] for d in rows.description]
    return [dict(zip(cols, r)) for r in rows.fetchall()]


def places(q: str) -> list[dict]:
    """Search box suggestions: homes when the text is a flat or house number and a postcode ('28 N4 2WL'), then a
    full postcode, then names starting with the text, then containing it."""
    q = " ".join(q.upper().split())
    if len(q) < 2:
        return []
    cur = connection()
    out, postcode = [], q
    m = POSTCODE.match(q)
    if m:
        postcode = m.group(2) + " " + m.group(3)
        if m.group(1).strip(" ,"):
            out += find_homes(cur, m.group(1).strip(" ,"), postcode)
    pc = cur.execute("""SELECT postcode AS name, 'postcode' AS kind, postcode AS code, count(*) AS homes,
                               median(lat) AS lat,
                               median(lon) AS lon, min(lat) - 0.001 AS south, max(lat) + 0.001 AS north,
                               min(lon) - 0.0015 AS west, max(lon) + 0.0015 AS east
                        FROM homes WHERE postcode = ? GROUP BY postcode""", [postcode])
    cols = [d[0] for d in pc.description]
    out += [dict(zip(cols, r)) for r in pc.fetchall()]
    if out and m:
        return out
    rank = "CASE kind WHEN 'district' THEN 0 WHEN 'council' THEN 1 WHEN 'town' THEN 2 ELSE 3 END"
    rows = cur.execute(f"""SELECT name, kind, code, homes, lat, lon, south, north, west, east FROM places
                           WHERE key LIKE ? ESCAPE '\\' OR key LIKE ? ESCAPE '\\'
                           ORDER BY NOT starts_with(key, ?), {rank}, homes DESC LIMIT 12""",
                       [q.replace("%", "\\%").replace("_", "\\_") + "%",
                        "% " + q.replace("%", "\\%").replace("_", "\\_") + "%", q])
    cols = [d[0] for d in rows.description]
    return out + [dict(zip(cols, r)) for r in rows.fetchall()]
