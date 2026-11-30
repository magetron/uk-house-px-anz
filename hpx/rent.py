"""Optional stage: monthly rent for every privately rented home in England and Wales.

No open dataset records individual rents (Land Registry has no rent equivalent), so rents are anchored to ONS
statistics built from Valuation Office Agency (VOA) rent officer data. Councils are split in two by code; half A
fits the few global parameters, half B is only used for testing:

  anchor  ONS Price Index of Private Rents (PIPR), Sep 2026: geometric mean rent by council x property type
  fit     half A: PIPR bedroom geometric means; ONS bedroom lower quartile, median and upper quartile (Sep 2026);
          ONS London rents by postcode district x bedrooms (Apr 2025 - Mar 2026), districts in half A councils
  test    half B: the same three sources, plus VOA private rental market statistics (Oct 2022 - Sep 2023)

Model, for home i in council c with property type t, valued at v_i by the national LightGBM:
    loc_i  = mean log value of rented homes of type t in i's postcode district (the area's price level)
    home_i = log v_i - loc_i                                (what sets the home apart from its area)
    log rent_i = log ONS[c, t] + w_i - mean over the c x t cell of w, with
    w_i = b_loc * loc_i + b_home * home_i + b_loc_hi * max(loc_i - cell mean, 0) + b_home_hi * max(home_i, 0)
          + gamma[bedrooms_i]
The geometric mean rent of each council x type cell equals the ONS figure. b < 1 means rent rises more slowly
than value, so dearer areas and dearer homes get lower gross yields; the _hi terms let the slope change above
the typical value. Matching quartiles as well as averages is what pins the slopes down: with one slope fitted to
averages alone (the first version), every home in a cell got the same yield.

Assumptions: bedrooms = EPC habitable rooms - 1, or - 2 for houses with 4+ rooms (living + dining), chosen to
match the ONS bedroom mix of rents; studios count as 1 bed for PIPR averages, which have no studio group; a home
is let if its latest EPC, lodged in the last 10 years, says "rented (private)"; never-sold flats are taken as
leasehold and houses as freehold; the spread of ONS rents within a group is close to the spread of rents that
values explain (the model has no noise term).
"""
from __future__ import annotations

import json

import lightgbm as lgb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import config, db, models
from . import report as rp
from .config import posix
from .models import CAT_COLS, NUM_COLS

CERT_YEARS = 10
MIN_CELL = 30            # homes (ours) and rents (ONS, where counted) needed to score a group
LOC_MIN = 30             # rented homes of a type a postcode district needs for its own price level
BEDS = ["1", "2", "3", "4+"]
QUANT = {"lq": 0.25, "med": 0.5, "uq": 0.75}
COARSE = [-0.2, -0.1, -0.05, 0.05, 0.1, 0.2]
FINE = [-0.05, -0.025, 0.025, 0.05]
MAX_PASSES = 6           # per step size
MIN_GAIN = 0.0005        # a more complex model is kept only if it lowers the half A error by this much (0.05 pt)
P0 = {"b_loc": 1.0, "b_home": 1.0, "b_loc_hi": 0.0, "b_home_hi": 0.0, "1": 0.0, "2": 0.0, "3": 0.0, "4+": 0.0}
# First version (Nov 2026): one slope fitted to ONS bedroom averages only. It hit the top of its grid (1.0), so
# every home in a council x type cell got the same yield. Kept as a row in the held-out table for comparison.
FIRST_VERSION = {**P0, "1": 0.05, "4+": 0.05}
TYPE_COL = {"D": "detached", "S": "semidetached", "T": "terraced", "F": "flat maisonette"}
BED_COL = {"1": "one bed", "2": "two bed", "3": "three bed", "4+": "four or more bed"}
LONDON = "E12000007"
VALUE_BANDS = [0, 300e3, 500e3, 750e3, 1e6, 2e6, np.inf]
VALUE_LABELS = ["under £300k", "£300k-500k", "£500k-750k", "£750k-1m", "£1m-2m", "£2m+"]
RENTS = config.DATA / "rents"
EPC_COLS = ["epc_prop_id", "postcode", "certificate_number", "lodgement_date", "total_floor_area",
            "number_habitable_rooms", "number_heated_rooms", "property_type", "built_form", "build_year_est",
            "current_energy_rating", "current_energy_efficiency", "tenure", "floor_level", "flat_top_storey",
            "flat_storey_count", "extension_count", "number_open_fireplaces", "main_fuel", "mains_gas_flag",
            "glazed_type", "floor_height", "multi_glaze_proportion", "local_authority", "region"]


# ---------------------------------------------------------------- ONS / VOA tables
# Long format: area_code, key (bedrooms or type), n (rents counted; inf where not published), then statistics
# among gm (geometric mean), lq, med, uq.

def read_pipr() -> pd.DataFrame:
    f = sorted((config.DATA / "pipr").glob("PIPR-monthly-*.xlsx"))[-1]
    t = pd.read_excel(f, sheet_name="Table 1", header=2)
    t["month"] = pd.to_datetime(t["Time period"])
    t["area_code"] = t["Area code"].astype(str)
    return t[t.area_code.str.fullmatch(r"[EWSKN]\d{8}")]


def pipr_levels(t: pd.DataFrame, ref: pd.Timestamp) -> pd.DataFrame:
    """Geometric mean rents for the reference month: keys D/S/T/F, 1/2/3/4+, all."""
    t = t[t.month == ref]
    out = pd.DataFrame({"area_code": t.area_code, "all": pd.to_numeric(t["Rental price"], errors="coerce")})
    for k, c in {**TYPE_COL, **BED_COL}.items():
        out[k] = pd.to_numeric(t[f"Rental price {c}"], errors="coerce").to_numpy()
    out = out.melt(id_vars="area_code", var_name="key", value_name="gm").dropna()
    return out.drop_duplicates(["area_code", "key"]).assign(n=np.inf)


def pipr_index(t: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"area_code": t.area_code, "month": t.month,
                         "idx": pd.to_numeric(t["Index"], errors="coerce")}).dropna()


def pipr_quartiles(ref: pd.Timestamp) -> pd.DataFrame:
    """ONS private rent lower quartile, median and upper quartile by council x bedrooms (incl. studios)."""
    q = pd.read_excel(RENTS / "PIPR-median-quartiles-by-LA.xlsx", sheet_name="Table 1", header=2)
    q = q[pd.to_datetime(q["Time period"]) == ref]
    labels = {"studio": "studio", "1": "one bedrooms", "2": "two bedrooms", "3": "three bedrooms",
              "4+": "four or more"}
    rows = []
    for key, lab in labels.items():
        cols = [c for c in q.columns if lab in c.lower()]
        col = lambda start: next(c for c in cols if c.lower().startswith(start))
        num = lambda start: pd.to_numeric(q[col(start)], errors="coerce").to_numpy()
        rows.append(pd.DataFrame({"area_code": q["Area code"].astype(str).to_numpy(), "key": key, "n": num("count"),
                                  "lq": num("lower"), "med": num("median"), "uq": num("upper")}))
    return pd.concat(rows).dropna(subset=["med"])


def voa_quartiles() -> pd.DataFrame:
    f = RENTS / "VOA-private-rental-market-stats-2022-10-to-2023-09.xls"
    sheets = {"Table2.2": "studio", "Table2.3": "1", "Table2.4": "2", "Table2.5": "3", "Table2.6": "4+"}
    rows = []
    for s, key in sheets.items():
        d = pd.read_excel(f, sheet_name=s, header=6)
        num = lambda c: pd.to_numeric(d[c], errors="coerce").to_numpy()
        rows.append(pd.DataFrame({"area_code": d["Area Code1"].astype(str).to_numpy(), "key": key,
                                  "n": num("Count of rents"), "lq": num("Lower quartile"), "med": num("Median"),
                                  "uq": num("Upper quartile")}))
    return pd.concat(rows).dropna(subset=["med"])


def london_quartiles() -> pd.DataFrame:
    d = pd.read_excel(RENTS / "London-rents-by-postcode-district-2025-04-to-2026-03.xlsx", sheet_name="3", header=2)
    keys = {"Studio": "studio", "One Bedroom": "1", "Two Bedrooms": "2", "Three Bedrooms": "3",
            "Four or More Bedrooms": "4+"}
    num = lambda c: pd.to_numeric(d[c], errors="coerce")
    return pd.DataFrame({"area_code": d["Postcode District"].astype(str).str.strip(),
                         "key": d["Bedroom Category"].map(keys), "n": num("Count of rents"),
                         "lq": num("Lower quartile"), "med": num("Median"),
                         "uq": num("Upper quartile")}).dropna(subset=["med", "key"])


# ---------------------------------------------------------------- rented homes and their values

def load_stock(con, ref: pd.Timestamp) -> pd.DataFrame:
    epc, match, sales = (posix(config.work(n)) for n in ("epc", "match", "sales"))
    sample = "" if models.SAMPLE_PCT >= 100 else f"AND hash(epc_prop_id) % 100 < {models.SAMPLE_PCT}"
    return con.sql(f"""
        WITH latest AS (
          SELECT {', '.join(EPC_COLS)} FROM '{epc}'
          WHERE postcode LIKE '% %' {sample}
          QUALIFY row_number() OVER (PARTITION BY epc_prop_id ORDER BY lodgement_date DESC, certificate_number DESC) = 1
        ), stock AS (
          SELECT * FROM latest
          WHERE lower(tenure) = 'rented (private)'
            AND lodgement_date >= DATE '{ref:%Y-%m-%d}' - INTERVAL {CERT_YEARS} YEAR
            AND total_floor_area BETWEEN 15 AND 1500
        ), pc_la AS (            -- current council codes by postcode, from recent certificates
          SELECT postcode, mode(local_authority) AS la_now FROM '{epc}'
          WHERE lodgement_date >= DATE '2024-01-01' GROUP BY postcode
        ), last_sale AS (
          SELECT m.epc_prop_id, max_by(s.ptype, s.sale_date) AS sale_ptype,
                 max_by(s.duration, s.sale_date) AS sale_duration,
                 max_by(s.price_adj, s.sale_date) AS last_price_adj, max(s.sale_date) AS last_sale_date
          FROM '{match}' m JOIN '{sales}' s USING (property_id)
          GROUP BY m.epc_prop_id
        )
        SELECT st.*, coalesce(p.la_now, st.local_authority) AS la_rent, st.local_authority AS la_code,
               CASE WHEN st.region = 'W99999999' THEN 'W92000004' ELSE st.region END AS region_code,
               ls.sale_ptype, ls.sale_duration, ls.last_price_adj, ls.last_sale_date
        FROM stock st LEFT JOIN pc_la p USING (postcode) LEFT JOIN last_sale ls USING (epc_prop_id)
    """).df()


def features(st: pd.DataFrame, ref: pd.Timestamp, keep_fuel: set, keep_glaze: set) -> pd.DataFrame:
    """The model stage's features for homes that are not being sold (valued at the reference month)."""
    num = ["total_floor_area", "number_habitable_rooms", "number_heated_rooms", "build_year_est",
           "current_energy_efficiency", "flat_storey_count", "extension_count", "number_open_fireplaces",
           "floor_height", "multi_glaze_proportion", "last_price_adj"]
    for c in num:
        st[c] = pd.to_numeric(st[c], errors="coerce").astype("float64")
    pt = st.property_type.astype("string").str.lower()
    bf = st.built_form.astype("string").str.lower()
    epc_type = np.select([pt.isin(["flat", "maisonette"]).fillna(False).to_numpy(),
                          bf.eq("detached").fillna(False).to_numpy(),
                          bf.eq("semi-detached").fillna(False).to_numpy(),
                          bf.str.contains("terrace").fillna(False).to_numpy()],
                         ["F", "D", "S", "T"], default="")
    sale_pt = st.sale_ptype.astype("string")
    st["ptype"] = np.where(sale_pt.isin(list("DSTF")).fillna(False).to_numpy(), sale_pt.fillna(""), epc_type)
    st = st[(st.ptype != "") & ~pt.eq("park home").fillna(False).to_numpy()].copy()
    st["duration"] = st.sale_duration.astype("string").fillna(pd.Series(np.where(st.ptype == "F", "L", "F"),
                                                                        index=st.index))
    days = lambda d: (ref - pd.to_datetime(d)).dt.days / 365.25
    st["new_build"], st["cert_before"] = 0.0, 1.0
    st["cert_age_years"] = days(st.lodgement_date)
    st["t_years"] = (ref - pd.Timestamp("1995-01-01")).days / 365.25
    st["has_prev"] = st.last_price_adj.notna().astype("float64")
    st["log_prev_adj"] = np.log(st.last_price_adj.where(st.last_price_adj >= 10000))
    st["years_since_prev"] = days(st.last_sale_date)
    same = (st.sale_ptype.astype("string") == st.ptype).fillna(False).astype("float64")
    st["prev_same_ptype"] = same.where(st.has_prev == 1)
    pc = st.postcode.astype("string")
    st["area"] = pc.str.extract(r"^([A-Z]{1,2})", expand=False)
    st["district"] = pc.str.split(" ").str[0]
    st["sector"] = st.district + " " + pc.str.split(" ").str[1].str[0]
    st["log_area"] = np.log(st.total_floor_area)
    st["area_per_room"] = st.total_floor_area / st.number_habitable_rooms.where(st.number_habitable_rooms > 0)
    st["floor_num"] = models.parse_floor(st.floor_level)
    st["flat_top"] = st.flat_top_storey.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    st["mains_gas"] = st.mains_gas_flag.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    for src, dst, keep in (("main_fuel", "main_fuel_grp", keep_fuel), ("glazed_type", "glazed_grp", keep_glaze)):
        s = st[src].astype("string").str.lower().str.strip()
        st[dst] = s.where(s.isin(keep), "other").fillna("missing")
    return st


# ---------------------------------------------------------------- model

def lookup(meta: pd.DataFrame, key_col: str, table: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """ONS geometric mean for each home's council and key, falling back to its region. Returns values and area used."""
    def get(area_col):
        m = meta[[area_col, key_col]].set_axis(["area_code", "key"], axis=1)
        return m.merge(table[["area_code", "key", "gm"]], on=["area_code", "key"], how="left")["gm"].to_numpy()
    la, reg = get("la_rent"), get("region")
    return np.where(np.isfinite(la), la, reg), np.where(np.isfinite(la), meta.la_rent.to_numpy(), meta.region.to_numpy())


def cell_mean(x: np.ndarray, cell: np.ndarray) -> np.ndarray:
    return (np.bincount(cell, x) / np.bincount(cell))[cell]


def value_parts(meta: pd.DataFrame, cell: np.ndarray) -> dict:
    """Split log value into the area's price level (postcode district x type) and the home's difference from it."""
    logv = np.log(meta.value.to_numpy())
    key = (meta.district.astype("string") + "|" + meta.ptype.astype("string")).to_numpy(dtype=object)
    g = pd.Series(logv).groupby(key, dropna=False)
    own = g.transform("mean").to_numpy()
    enough = (g.transform("size").to_numpy() >= LOC_MIN) & meta.district.notna().to_numpy()
    loc = np.where(enough, own, cell_mean(logv, cell))
    home = logv - loc
    return {"loc": loc, "home": home, "loc_hi": np.maximum(loc - cell_mean(loc, cell), 0.0),
            "home_hi": np.maximum(home, 0.0)}


def log_rent(p: dict, log_anchor: np.ndarray, cell: np.ndarray, parts: dict, bedcode: np.ndarray) -> np.ndarray:
    w = (p["b_loc"] * parts["loc"] + p["b_home"] * parts["home"] + p["b_loc_hi"] * parts["loc_hi"]
         + p["b_home_hi"] * parts["home_hi"])
    w = w + np.append([p[b] for b in BEDS], 0.0)[bedcode]          # bedcode -1 (unknown) -> no effect
    return log_anchor + w - cell_mean(w, cell)                     # cell geometric mean = anchor


class Groups:
    """Our homes grouped by area x bedrooms and matched to an ONS table, for fast scoring of many candidate fits.

    A group counts if it has at least MIN_CELL of our homes and MIN_CELL ONS rents and every statistic asked for.
    logf moves our reference-month rents to the table's period (log of the council's PIPR index ratio)."""

    def __init__(self, area, key, table: pd.DataFrame, stats: list[str], areas=None, logf=0.0):
        a = pd.Series(np.asarray(area, dtype=object)).astype("string")
        k = pd.Series(np.asarray(key, dtype=object)).astype("string")
        lab = a + "|" + k
        if areas is not None:
            lab = lab.where(a.isin(list(areas)))
        codes, uniq = pd.factorize(lab)                                       # missing -> -1
        homes = np.bincount(codes[codes >= 0], minlength=len(uniq))
        tab = (table.assign(lab=table.area_code.astype(str) + "|" + table.key.astype(str))
               .drop_duplicates("lab").set_index("lab").reindex(uniq))
        good = ((homes >= MIN_CELL) & (tab.n.fillna(0).to_numpy() >= MIN_CELL)
                & tab[stats].notna().all(axis=1).to_numpy())
        remap = np.full(len(uniq) + 1, -1)
        remap[:-1][good] = np.arange(good.sum())
        c = remap[codes]                                                      # codes -1 -> remap[-1] = -1
        self.sel, self.c, self.n = c >= 0, c[c >= 0], int(good.sum())
        self.labels = pd.Index(uniq)[good]
        self.target = {s: np.log(tab[s].to_numpy(dtype=float)[good]) for s in stats}
        self.logf = np.broadcast_to(np.asarray(logf, dtype=float), len(a))[self.sel]
        self.count = np.bincount(self.c, minlength=self.n)
        self.order = None

    def ours(self, lr: np.ndarray) -> dict:
        x = lr[self.sel] + self.logf
        out = {}
        if "gm" in self.target:
            out["gm"] = np.bincount(self.c, x, self.n) / self.count
        qs = [s for s in self.target if s in QUANT]
        if qs:
            o = np.lexsort((x, self.c))
            xs = np.exp(x[o])
            start = np.concatenate([[0], np.cumsum(self.count)[:-1]])
            for s in qs:                                                      # linear interpolation, as pandas
                pos = QUANT[s] * (self.count - 1)
                lo = np.floor(pos).astype(int)
                hi = np.minimum(lo + 1, self.count - 1)
                w = pos - lo
                out[s] = np.log((1 - w) * xs[start + lo] + w * xs[start + hi])
        return out

    def errors(self, lr: np.ndarray, stats=None) -> np.ndarray:
        """Log errors (ours - ONS), all requested statistics stacked."""
        o = self.ours(lr)
        return np.concatenate([o[s] - self.target[s] for s in (stats or self.target)])

    def frame(self, lr: np.ndarray, stat: str) -> pd.DataFrame:
        o = self.ours(lr)[stat]
        area, key = zip(*(lab.split("|", 1) for lab in self.labels)) if self.n else ((), ())
        return pd.DataFrame({"area_code": area, "key": key, "ours": np.exp(o), "ons": np.exp(self.target[stat]),
                             "err": np.expm1(o - self.target[stat])})


def summarise(e: np.ndarray, groups: int) -> dict:
    a = np.abs(np.expm1(e))
    return {"groups": groups, "MdAPE_pct": round(float(np.median(a) * 100), 2),
            "mean_abs_log_err_pct": round(float(np.mean(np.abs(e)) * 100), 3),
            "within_10_pct": round(float(np.mean(a <= 0.10) * 100), 1),
            "median_bias_pct": round(float(np.median(np.expm1(e)) * 100), 2)}


def coordinate_search(score, p: dict, free: list[str], tie: bool = False) -> tuple[dict, float]:
    """Change one parameter at a time, keep a change only if it lowers the score; coarse steps, then fine."""
    best = score(p)
    for steps in (COARSE, FINE):
        for _ in range(MAX_PASSES):
            improved = False
            for name in free:
                for s in steps:
                    q = {**p, name: round(p[name] + s, 4)}
                    if tie:
                        q["b_home"] = q["b_loc"]
                    if q["b_loc"] < 0 or q["b_home"] < 0:
                        continue
                    sc = score(q)
                    if sc < best - 1e-7:
                        best, p, improved = sc, q, True
            if not improved:
                break
    return p, best


def run() -> None:
    con = db.connect()
    hpi = posix(config.work("hpi"))
    ref = pd.Timestamp(db.one(con, f"SELECT max(month) FROM '{hpi}'")[0])
    t = read_pipr()
    levels, index = pipr_levels(t, ref), pipr_index(t)

    with db.step("national model features (as in the model stage)"):
        df = models.load(con)
        keep_fuel = set(df.main_fuel_grp.unique()) - {"other", "missing"}
        keep_glaze = set(df.glazed_grp.unique()) - {"other", "missing"}
        train, _, _ = models.split(df)
        del df
    with db.step("rented homes and their last sale"):
        st = features(load_stock(con, ref), ref, keep_fuel, keep_glaze)
    print(f"[hpx] privately rented homes: {len(st):,}")

    with db.step("value every rented home with the national LightGBM"):
        te_cols = models.target_encode(train, [st])
        # EPCs count habitable rooms, not bedrooms. Flats and small houses: rooms - 1 (one living room);
        # houses with 4+ rooms: rooms - 2 (living + dining). This rule matches the ONS bedroom mix of
        # English rents (Sep 2026) far better than rooms - 1, which put 27% of homes in 4+ beds vs ONS 7.5%.
        rooms = st.number_habitable_rooms.to_numpy(dtype=float)
        bedrooms = np.where((st.ptype.to_numpy() != "F") & (rooms >= 4), rooms - 2, rooms - 1)
        meta = pd.DataFrame({
            "la_rent": st.la_rent.astype("string").to_numpy(dtype=object),
            "region": st.region_code.astype("string").to_numpy(dtype=object),
            "ptype": st.ptype.astype("string").to_numpy(dtype=object),
            "district": st.district.astype("string").to_numpy(dtype=object),
            "area_m2": st.total_floor_area.to_numpy(),
            "beds": pd.cut(bedrooms, [-np.inf, 1, 2, 3, np.inf], labels=BEDS).astype(object),
            "beds_fine": pd.cut(bedrooms, [-np.inf, 0, 1, 2, 3, np.inf], labels=["studio"] + BEDS).astype(object)})
        models.set_categories(train, [st])
        del train
        feats = NUM_COLS + te_cols + CAT_COLS
        booster = lgb.Booster(model_file=str(config.WORK / "gbm_model.txt"))
        meta["value"] = np.exp(booster.predict(st[feats]))       # reference-month pounds
        del st

    anchor, area_used = lookup(meta, "ptype", levels)
    ok = np.isfinite(anchor)
    meta, anchor, area_used = meta[ok].reset_index(drop=True), anchor[ok], area_used[ok]
    log_anchor = np.log(anchor)
    cell = pd.factorize(pd.Series(area_used).astype(str) + "|" + meta.ptype)[0]
    la_level = float(np.mean(area_used == meta.la_rent.to_numpy()))
    ons_all, _ = lookup(meta.assign(all_key="all"), "all_key", levels)
    parts = value_parts(meta, cell)
    bedcode = meta.beds.map({b: i for i, b in enumerate(BEDS)}).fillna(-1).astype(int).to_numpy()

    # Councils split in two by code: half A fits, half B is only ever used for testing. A London postcode
    # district belongs to the half of the council most of its rented homes are in.
    las = sorted(set(meta.la_rent.dropna()) & set(levels.area_code))
    half_a = {a for a in las if int(a[3:]) % 2 == 0}
    half_b = set(las) - half_a
    dist_la = meta.dropna(subset=["district", "la_rent"]).groupby("district").la_rent.agg(lambda x: x.mode().iloc[0])
    dists_a = {d for d, la in dist_la.items() if la in half_a}
    dists_b = {d for d, la in dist_la.items() if la in half_b}

    def log_period_factor(start: str, end: str) -> np.ndarray:
        w = index[(index.month >= start) & (index.month <= end)].groupby("area_code").idx.mean()
        now = index[index.month == ref].set_index("area_code").idx
        f = (w / now).dropna()
        la = meta.la_rent.map(f).to_numpy(dtype=float)
        return np.log(np.where(np.isfinite(la), la, meta.region.map(f).to_numpy(dtype=float)))

    lf_voa, lf_lon = log_period_factor("2022-10-01", "2023-09-01"), log_period_factor("2025-04-01", "2026-03-01")
    bed_levels = levels[levels.key.isin(BEDS)]
    quart, voa, lon = pipr_quartiles(ref), voa_quartiles(), london_quartiles()
    Q = ["lq", "med", "uq"]
    fit_groups = {"ONS bedroom averages": Groups(meta.la_rent, meta.beds, bed_levels, ["gm"], half_a),
                  "ONS bedroom quartiles": Groups(meta.la_rent, meta.beds_fine, quart, Q, half_a),
                  "London district quartiles": Groups(meta.district, meta.beds_fine, lon, Q, dists_a, lf_lon)}
    print("[hpx] fitting groups (half A): " + ", ".join(f"{k} {g.n}" for k, g in fit_groups.items()))

    def families(lr: np.ndarray) -> dict:
        return {k: float(np.mean(np.abs(g.errors(lr)))) for k, g in fit_groups.items()}

    def score(p: dict) -> float:          # every source counts equally, whatever its number of groups
        return float(np.mean(list(families(log_rent(p, log_anchor, cell, parts, bedcode)).values())))

    with db.step("fit value slopes and bedroom effects on half the councils"):
        p_one, s_one = coordinate_search(score, dict(P0), ["b_loc", "1", "3", "4+"], tie=True)
        p_split, s_split = coordinate_search(score, p_one, ["b_loc", "b_home", "1", "3", "4+"])
        p_hi, s_hi = coordinate_search(score, p_split, ["b_loc", "b_home", "b_loc_hi", "b_home_hi", "1", "3", "4+"])
    ladder = [("+ value, one slope", p_one, s_one), ("+ area and home value apart", p_split, s_split),
              ("+ own slopes above typical value", p_hi, s_hi)]
    final_i = 0
    for i in (1, 2):                                # chosen on half A only
        if ladder[i][2] < ladder[final_i][2] - MIN_GAIN:
            final_i = i
    for name, p, s in ladder:
        print(f"[hpx] {name}: half A error {s * 100:.3f}%  {p}")
    final, p_final = ladder[final_i][0], ladder[final_i][1]
    print(f"[hpx] final: {final}")

    methods = {"Council average, same for every home": np.log(np.where(np.isfinite(ons_all), ons_all, anchor)),
               "Council x property type average": log_anchor,
               "First version: slope 1.0, fitted to averages only": log_rent(FIRST_VERSION, log_anchor, cell, parts,
                                                                             bedcode)}
    methods.update({name: log_rent(p, log_anchor, cell, parts, bedcode) for name, p, _ in ladder})
    lr = methods[final]
    rent = np.exp(lr)

    g_avg = Groups(meta.la_rent, meta.beds, bed_levels, ["gm"], half_b)
    g_q = Groups(meta.la_rent, meta.beds_fine, quart, Q, half_b)
    g_voa = Groups(meta.la_rent, meta.beds_fine, voa, ["med"], half_b, lf_voa)
    g_lon = Groups(meta.district, meta.beds_fine, lon, Q, dists_b, lf_lon)
    tests = {"ONS bedroom averages, Sep 2026": (g_avg, ["gm"]),
             "ONS bedroom medians, Sep 2026": (g_q, ["med"]),
             "ONS bedroom quartiles (lower and upper), Sep 2026": (g_q, ["lq", "uq"]),
             "VOA bedroom medians, 2022-23": (g_voa, ["med"]),
             "London postcode districts, medians, 2025-26": (g_lon, ["med"])}
    results = {tn: {mn: summarise(g.errors(m_lr, stats), g.n) for mn, m_lr in methods.items()}
               for tn, (g, stats) in tests.items()}

    meta["rent_month"] = np.round(rent)
    meta["gross_yield_pct"] = 12 * rent / meta.value * 100
    meta["area_value"] = np.exp(parts["loc"])
    out = meta[["district", "ptype", "beds_fine", "area_m2", "value", "area_value", "rent_month", "gross_yield_pct",
                "la_rent", "region"]]
    out.to_parquet(config.work("rents"), index=False)

    by_region = (out.assign(region_name=out.region.map(rp.REGIONS)).dropna(subset=["region_name"])
                 .groupby("region_name").agg(homes=("rent_month", "size"), rent=("rent_month", "median"),
                                             yield_pct=("gross_yield_pct", "median"))
                 .sort_values("yield_pct"))
    london = out[out.region == LONDON].assign(band=lambda d: pd.cut(d.value, VALUE_BANDS, labels=VALUE_LABELS))
    by_value = london.groupby("band", observed=True).agg(homes=("rent_month", "size"), rent=("rent_month", "median"),
                                                         yield_pct=("gross_yield_pct", "median"))
    gb = g_avg.frame(lr, "gm")
    by_beds = gb.groupby("key").err.agg(["size", "median", lambda e: (e.abs() <= 0.10).mean()])
    metrics = {"reference_month": f"{ref:%Y-%m}", "rented_homes": len(out),
               "share_anchored_at_council_level": round(la_level, 4),
               "fit_half_a": {"groups": {k: g.n for k, g in fit_groups.items()},
                              "ladder": [{"model": n, "params": p, "error_pct": round(s * 100, 3),
                                          "by_source_pct": {k: round(v * 100, 3) for k, v in
                                                            families(methods[n]).items()}} for n, p, s in ladder],
                              "final": final},
               "tests_half_b": results,
               "final_by_bedrooms_held_out": {k: {"groups": int(r.iloc[0]), "median_err_pct": round(r.iloc[1] * 100, 2),
                                                  "within_10_pct": round(r.iloc[2] * 100, 1)}
                                              for k, r in by_beds.iterrows()},
               "by_region": by_region.round(2).reset_index().to_dict(orient="records"),
               "london_by_value": by_value.round(2).reset_index().astype({"band": str}).to_dict(orient="records")}
    config.report("rent_metrics.json").write_text(json.dumps(metrics, indent=2))
    charts(gb, g_lon.frame(lr, "med"), by_region, by_value, ref, len(out))

    ex = out.sample(10, random_state=5)
    rows = ["| Where | Home | Value | Rent / month | Gross yield |", "|---|---|---:|---:|---:|"]
    for _, r in ex.iterrows():
        beds = "studio" if r.beds_fine == "studio" else f"{r.beds_fine} bed" if pd.notna(r.beds_fine) else "? bed"
        rows.append(f"| {r.district} | {rp.TYPES[r.ptype]}, {beds}, {r.area_m2:.0f} m² | {rp.gbp(r.value)} | "
                    f"£{r.rent_month:,.0f} | {r.gross_yield_pct:.1f}% |")
    table = ["| Method | " + " | ".join(tests) + " |", "|---|" + "---:|" * len(tests)]
    for m in methods:
        table.append(f"| {m} | " + " | ".join(f"{results[tn][m]['MdAPE_pct']}% ({results[tn][m]['within_10_pct']}%)"
                                              for tn in tests) + " |")
    groups = " / ".join(str(g.n) for g, _ in tests.values())
    lad = "\n".join(f"| {n} | {s * 100:.2f}% | {p['b_loc']:g} | {p['b_home']:g} | {p['b_loc_hi']:+g} | "
                    f"{p['b_home_hi']:+g} | " + ", ".join(f"{b}: {np.exp(p[b]):.2f}x" for b in BEDS) + " |"
                    for n, p, s in ladder)
    beds_rows = "\n".join(f"| {k} | {int(r.iloc[0])} | {r.iloc[1] * 100:+.1f}% | {r.iloc[2] * 100:.0f}% |"
                          for k, r in by_beds.iterrows())
    value_rows = "\n".join(f"| {b} | {int(r.homes):,} | £{r.rent:,.0f} | {r.yield_pct:.1f}% |" for b, r in by_value.iterrows())
    text = f"""# Rent model

Rented stock: {len(out):,} homes whose latest EPC (lodged in the last {CERT_YEARS} years) says "rented (private)".
Values and rents for {ref:%B %Y}. {la_level:.1%} of homes are anchored to their own council's ONS figures, the rest to their region.

## Fit (half the councils)

Each council x property type's ONS geometric mean rent is shared out by value and bedrooms. Value is split into
the area's price level (rented homes of the same type in the postcode district) and the home's difference from
it. The slopes are fitted to ONS bedroom averages, ONS bedroom quartiles and London postcode-district quartiles
in half the councils (mean absolute log error, each source weighted equally). A slope of 1 means rent rises in
step with value (same yield); below 1, dearer homes get lower yields.

| Model | Half A error | Area slope | Home slope | Extra area slope above typical | Extra home slope above typical | Bedrooms vs 2 bed |
|---|---:|---:|---:|---:|---:|---|
{lad}

Final model (chosen on half A; a step is kept only if it lowers the error by {MIN_GAIN * 100:.2f} points): **{final.lstrip("+ ")}**.

## Held-out checks (the other half)

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least {MIN_CELL} of ours and {MIN_CELL} ONS rents). London districts are those of held-out councils.
Groups per test: {groups}.

{chr(10).join(table)}

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
{beds_rows}

## London: gross yield by value

| Value | Rented homes | Median rent / month | Median gross yield |
|---|---:|---:|---:|
{value_rows}

## Ten random rented homes

{chr(10).join(rows)}

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+
rooms; a home is let if its latest EPC says so; never-sold flats leasehold, houses freehold; rents depend only on
value and bedrooms (no noise term), so the model's spread of rents within a group is compared directly with ONS quartiles.
Charts: `rent_check.png`, `rent_yield_by_region.png`, `rent_yield_london_by_value.png`.
"""
    config.report("rent.md").write_text(text, encoding="utf-8")
    print(text)


def charts(g_la: pd.DataFrame, g_lon: pd.DataFrame, by_region: pd.DataFrame, by_value: pd.DataFrame,
           ref: pd.Timestamp, n: int) -> None:
    rp.style()
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 4.4), dpi=200, sharex=True, sharey=True)
    fig.subplots_adjust(top=0.72, left=0.13, right=0.97, bottom=0.15, wspace=0.08)
    lo, hi = 300, 6000
    xs = np.linspace(np.log10(lo), np.log10(hi), 50)
    ticks = [500, 1000, 2000, 4000]
    for ax, g, title in ((axes[0], g_la, "Councils (ONS averages)"), (axes[1], g_lon, "London postcode districts")):
        ax.fill_between(10 ** xs, 0.9 * 10 ** xs, 1.1 * 10 ** xs, color=rp.GRID, lw=0, zorder=1)
        ax.plot([lo, hi], [lo, hi], color=rp.INK2, lw=1, zorder=2)
        ax.scatter(g.ons, g.ours, s=10, color=rp.SLOT[0], alpha=0.7, linewidths=0.3, edgecolors=rp.SURFACE, zorder=3)
        ax.set_xscale("log"), ax.set_yscale("log"), ax.minorticks_off()
        ax.set_xticks(ticks, [f"£{t // 1000}k" if t >= 1000 else f"£{t}" for t in ticks])
        ax.set_yticks(ticks, [f"£{t // 1000}k" if t >= 1000 else f"£{t}" for t in ticks])
        ax.set_xlim(lo, hi), ax.set_ylim(lo, hi)
        w10 = (g.err.abs() <= 0.10).mean() * 100
        ax.set_title(f"{title}\n{len(g):,} groups, {w10:.0f}% within ±10%", fontsize=10, fontweight="normal")
        ax.set_xlabel("ONS monthly rent")
    axes[0].set_ylabel("Our monthly rent")
    fig.suptitle("Rent model vs official figures not used in fitting", x=0.02, ha="left", fontsize=14,
                 fontweight="bold")
    rp.subtitle(fig, "Each dot: one area's 1, 2, 3 or 4+ bed homes, in councils not used for fitting.\n"
                     "Grey band: within ±10%.")
    fig.savefig(config.report("rent_check.png"))
    plt.close(fig)

    yield_charts(by_region, by_value, ref, n)


def yield_bars(df: pd.DataFrame, title: str, sub: str, path: str, height: float) -> None:
    rp.style()
    fig, ax = plt.subplots(figsize=(6.4, height), dpi=200)
    fig.subplots_adjust(top=1 - 0.95 / height, left=0.30, right=0.94, bottom=0.56 / height)
    y = np.arange(len(df))
    ax.barh(y, df.yield_pct, color=rp.SLOT[0], height=0.72)
    for yi, (v, r) in enumerate(zip(df.yield_pct, df.rent)):
        ax.text(v + 0.08, yi, f"{v:.1f}%  (£{r:,.0f}/mo)", va="center", color=rp.INK2, fontsize=9.5)
    ax.set_yticks(y, [str(i) for i in df.index]), ax.set_xlim(0, df.yield_pct.max() * 1.5)
    ax.grid(axis="y", visible=False), ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Median gross yield (%): 12 x monthly rent / value")
    fig.suptitle(title, x=0.02, ha="left", fontsize=14, fontweight="bold")
    rp.subtitle(fig, sub)
    fig.savefig(config.report(path))
    plt.close(fig)


def yield_charts(by_region: pd.DataFrame, by_value: pd.DataFrame, ref: pd.Timestamp, n: int) -> None:
    yield_bars(by_region, "Gross rental yield by region",
               f"{n / 1e6:.1f}m privately rented homes, valued and rented at {ref:%b %Y} prices.\n"
               "In brackets: median monthly rent.", "rent_yield_by_region.png", 5.6)
    yield_bars(by_value.iloc[::-1], "London: gross yield falls as value rises",
               f"{int(by_value.homes.sum()):,} privately rented London homes by value, {ref:%b %Y}.\n"
               "In brackets: median monthly rent.", "rent_yield_london_by_value.png", 4.2)
