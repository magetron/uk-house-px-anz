"""Optional stage: monthly rent for every privately rented home in England and Wales.

No open dataset records individual rents (Land Registry has no rent equivalent), so rents are anchored to ONS
statistics built from Valuation Office Agency (VOA) rent officer data:

  fit   ONS Price Index of Private Rents (PIPR), September 2026: geometric mean rent by council x property
        type (the anchor) and by council x bedrooms (half the councils, to fit the global parameters)
  test  PIPR bedroom geometric means, other half of councils
        PIPR bedroom medians (separate ONS dataset), other half of councils
        VOA private rental market statistics Oct 2022 - Sep 2023, bedroom medians, other half (England only)
        ONS London rents by postcode district x bedrooms, Apr 2025 - Mar 2026 (no district data used in fitting)

Model, for home i in council c with property type t:
    log rent_i = log ONS[c, t] + (beta * log v_i + gamma[bedrooms_i]) - mean over the c x t cell of the same
so the geometric mean rent of each council x type cell equals the ONS figure, and within the cell rent rises
with the home's value v_i (from the national LightGBM) and bedrooms. beta and gamma are fitted on half the
councils' bedroom averages. Rents for other periods are moved with the council's PIPR index.

Assumptions: bedrooms = EPC habitable rooms - 1, or - 2 for houses with 4+ rooms (living + dining), chosen to
match the ONS bedroom mix of rents; studios count as 1 bed for PIPR averages, which have no studio group; a home is let if its latest EPC, lodged in the last 10 years, says
"rented (private)"; never-sold flats are taken as leasehold and houses as freehold.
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
MIN_CELL = 30                           # homes (ours) and rents (ONS, where counted) needed to score a cell
BETAS = [0.0, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0]
GAMMA_PASSES = 3
GAMMA_STEPS = [-0.2, -0.1, -0.05, 0.05, 0.1, 0.2]          # log steps tried for each bedroom effect
BEDS = ["1", "2", "3", "4+"]
OBJ = "mean_abs_log_err_pct"      # fitting objective: every group counts, unlike the median
TYPE_COL = {"D": "detached", "S": "semidetached", "T": "terraced", "F": "flat maisonette"}
BED_COL = {"1": "one bed", "2": "two bed", "3": "three bed", "4+": "four or more bed"}
RENTS = config.DATA / "rents"
EPC_COLS = ["epc_prop_id", "postcode", "certificate_number", "lodgement_date", "total_floor_area",
            "number_habitable_rooms", "number_heated_rooms", "property_type", "built_form", "build_year_est",
            "current_energy_rating", "current_energy_efficiency", "tenure", "floor_level", "flat_top_storey",
            "flat_storey_count", "extension_count", "number_open_fireplaces", "main_fuel", "mains_gas_flag",
            "glazed_type", "floor_height", "multi_glaze_proportion", "local_authority", "region"]


# ---------------------------------------------------------------- ONS / VOA tables (long format: area_code, key, ons, n)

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
    out = out.melt(id_vars="area_code", var_name="key", value_name="ons").dropna()
    return out.drop_duplicates(["area_code", "key"]).assign(n=np.inf)


def pipr_index(t: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"area_code": t.area_code, "month": t.month,
                         "idx": pd.to_numeric(t["Index"], errors="coerce")}).dropna()


def pipr_medians(ref: pd.Timestamp) -> pd.DataFrame:
    q = pd.read_excel(RENTS / "PIPR-median-quartiles-by-LA.xlsx", sheet_name="Table 1", header=2)
    q = q[pd.to_datetime(q["Time period"]) == ref]
    cols = {c.strip().lower(): c for c in q.columns}
    labels = {"studio": "studio", "1": "one bedrooms", "2": "two bedrooms", "3": "three bedrooms",
              "4+": "four or more bedrooms"}
    rows = []
    for key, lab in labels.items():
        med = next(v for k, v in cols.items() if k.startswith(f"median {lab}"))
        cnt = next(v for k, v in cols.items() if k.startswith("count") and k.endswith(lab))
        rows.append(pd.DataFrame({"area_code": q["Area code"].astype(str), "key": key,
                                  "ons": pd.to_numeric(q[med], errors="coerce"),
                                  "n": pd.to_numeric(q[cnt], errors="coerce")}))
    return pd.concat(rows).dropna(subset=["ons"])


def voa_medians() -> pd.DataFrame:
    f = RENTS / "VOA-private-rental-market-stats-2022-10-to-2023-09.xls"
    sheets = {"Table2.2": "studio", "Table2.3": "1", "Table2.4": "2", "Table2.5": "3", "Table2.6": "4+"}
    rows = []
    for s, key in sheets.items():
        d = pd.read_excel(f, sheet_name=s, header=6)
        rows.append(pd.DataFrame({"area_code": d["Area Code1"].astype(str), "key": key,
                                  "ons": pd.to_numeric(d["Median"], errors="coerce"),
                                  "n": pd.to_numeric(d["Count of rents"], errors="coerce")}))
    return pd.concat(rows).dropna(subset=["ons"])


def london_medians() -> pd.DataFrame:
    d = pd.read_excel(RENTS / "London-rents-by-postcode-district-2025-04-to-2026-03.xlsx", sheet_name="3", header=2)
    keys = {"Studio": "studio", "One Bedroom": "1", "Two Bedrooms": "2", "Three Bedrooms": "3",
            "Four or More Bedrooms": "4+"}
    return pd.DataFrame({"area_code": d["Postcode District"].astype(str).str.strip(),
                         "key": d["Bedroom Category"].map(keys),
                         "ons": pd.to_numeric(d["Median"], errors="coerce"),
                         "n": pd.to_numeric(d["Count of rents"], errors="coerce")}).dropna(subset=["ons", "key"])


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
    """ONS value for each home's council and key, falling back to its region. Returns values and area used."""
    def get(area_col):
        m = meta[[area_col, key_col]].set_axis(["area_code", "key"], axis=1)
        return m.merge(table[["area_code", "key", "ons"]], on=["area_code", "key"], how="left")["ons"].to_numpy()
    la, reg = get("la_rent"), get("region")
    return np.where(np.isfinite(la), la, reg), np.where(np.isfinite(la), meta.la_rent.to_numpy(), meta.region.to_numpy())


def allocate(anchor: np.ndarray, cell: np.ndarray, logv: np.ndarray, beta: float, gamma: dict, beds) -> np.ndarray:
    lw = beta * logv + pd.Series(beds).map(gamma).fillna(0.0).to_numpy()
    lw = lw - pd.Series(lw).groupby(cell).transform("mean").to_numpy()      # cell geometric mean = anchor
    return anchor * np.exp(lw)


def compare(area, key, rent, target: pd.DataFrame, stat: str, areas=None) -> pd.DataFrame:
    d = pd.DataFrame({"area_code": np.asarray(area, dtype=object), "key": np.asarray(key, dtype=object),
                      "v": rent}).dropna()
    if areas is not None:
        d = d[d.area_code.isin(areas)]
    d["lv"] = np.log(d.v)
    g = d.groupby(["area_code", "key"]).agg(lmean=("lv", "mean"), med=("v", "median"), homes=("v", "size"))
    g = g.reset_index()
    g["ours"] = np.exp(g.lmean) if stat == "geomean" else g.med
    g = g[g.homes >= MIN_CELL].merge(target, on=["area_code", "key"], how="inner")
    g = g[g.n >= MIN_CELL]
    g["err"] = g.ours / g.ons - 1
    return g


def summarise(g: pd.DataFrame) -> dict:
    e = g.err.abs()
    return {"cells": int(len(g)), "MdAPE_pct": round(float(e.median() * 100), 2),
            "mean_abs_log_err_pct": round(float(np.abs(np.log1p(g.err)).mean() * 100), 3),
            "within_10_pct": round(float((e <= 0.10).mean() * 100), 1),
            "median_bias_pct": round(float(g.err.median() * 100), 2)}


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
    cell = pd.factorize(pd.Series(area_used).astype(str) + "|" + meta.ptype)[0]
    la_level = float(np.mean(area_used == meta.la_rent.to_numpy()))
    ons_all, _ = lookup(meta.assign(all_key="all"), "all_key", levels)
    logv = np.log(meta.value.to_numpy())

    # Councils split in two by code: half A fits beta and gamma, half B is only ever used for testing.
    las = sorted(set(meta.la_rent.dropna()) & set(levels.area_code))
    half_a = {a for a in las if int(a[3:]) % 2 == 0}
    half_b = set(las) - half_a
    bed_levels = levels[levels.key.isin(BEDS)]

    def fit_score(beta: float, gamma: dict) -> dict:
        return summarise(compare(meta.la_rent, meta.beds, allocate(anchor, cell, logv, beta, gamma, meta.beds),
                                 bed_levels, "geomean", half_a))

    with db.step("fit beta (value) and gamma (bedrooms) on half the councils"):
        grid_value = {b: fit_score(b, {}) for b in BETAS}
        beta_v = min(grid_value, key=lambda b: grid_value[b][OBJ])
        # Coordinate search from the value-only fit; a change is kept only if it lowers the error on half A.
        beta, gamma = beta_v, {b: 0.0 for b in BEDS}
        best = grid_value[beta_v][OBJ]
        for _ in range(GAMMA_PASSES):
            for b in ("1", "3", "4+"):
                for s in GAMMA_STEPS:
                    trial = {**gamma, b: gamma[b] + s}
                    sc = fit_score(beta, trial)[OBJ]
                    if sc < best:
                        best, gamma = sc, trial
            for bb in BETAS:
                sc = fit_score(bb, gamma)[OBJ]
                if sc < best:
                    best, beta = sc, bb
        fit_beds = fit_score(beta, gamma)
    use_beds = fit_beds[OBJ] < grid_value[beta_v][OBJ]
    print(f"[hpx] value only: beta {beta_v} ({grid_value[beta_v][OBJ]}%); value + bedrooms: beta {beta}, "
          f"gamma {gamma} ({fit_beds[OBJ]}%); final: {'value + bedrooms' if use_beds else 'value only'}")

    name_v, name_b = f"+ shared by value (beta {beta_v})", f"+ value and bedrooms (beta {beta})"
    methods = {
        "Council average, same for every home": ons_all,
        "Council x property type average": anchor,
        name_v: allocate(anchor, cell, logv, beta_v, {}, meta.beds),
        name_b: allocate(anchor, cell, logv, beta, gamma, meta.beds),
    }
    final = name_b if use_beds else name_v                 # chosen on half A only
    rent = methods[final]

    # Rents in other periods: move each home's rent by its council's PIPR index (region if missing).
    def period_factor(start: str, end: str) -> np.ndarray:
        w = index[(index.month >= start) & (index.month <= end)].groupby("area_code").idx.mean()
        now = index[index.month == ref].set_index("area_code").idx
        f = (w / now).dropna()
        la = meta.la_rent.map(f).to_numpy(dtype=float)
        return np.where(np.isfinite(la), la, meta.region.map(f).to_numpy(dtype=float))

    f_voa, f_lon = period_factor("2022-10-01", "2023-09-01"), period_factor("2025-04-01", "2026-03-01")
    tests = {
        "ONS bedroom averages, Sep 2026": dict(area=meta.la_rent, key=meta.beds, target=bed_levels,
                                               stat="geomean", areas=half_b, f=1.0),
        "ONS bedroom medians, Sep 2026": dict(area=meta.la_rent, key=meta.beds_fine, target=pipr_medians(ref),
                                              stat="median", areas=half_b, f=1.0),
        "VOA bedroom medians, 2022-23": dict(area=meta.la_rent, key=meta.beds_fine, target=voa_medians(),
                                             stat="median", areas=half_b, f=f_voa),
        "London postcode districts, 2025-26": dict(area=meta.district, key=meta.beds_fine,
                                                   target=london_medians(), stat="median", areas=None, f=f_lon),
    }
    results, kept = {}, {}
    for tname, tst in tests.items():
        for mname, r in methods.items():
            g = compare(tst["area"], tst["key"], r * tst["f"], tst["target"], tst["stat"], tst["areas"])
            results.setdefault(tname, {})[mname] = summarise(g)
            kept[(tname, mname)] = g

    meta["rent_month"] = np.round(rent)
    meta["gross_yield_pct"] = 12 * rent / meta.value * 100
    out = meta[["district", "ptype", "beds_fine", "area_m2", "value", "rent_month", "gross_yield_pct",
                "la_rent", "region"]]
    out.to_parquet(config.work("rents"), index=False)

    by_region = (out.assign(region_name=out.region.map(rp.REGIONS)).dropna(subset=["region_name"])
                 .groupby("region_name").agg(homes=("rent_month", "size"), rent=("rent_month", "median"),
                                             yield_pct=("gross_yield_pct", "median"))
                 .sort_values("yield_pct"))
    metrics = {"reference_month": f"{ref:%Y-%m}", "rented_homes": len(out),
               "share_anchored_at_council_level": round(la_level, 4),
               "fit_half_a": {"value_only": {"beta": beta_v, **grid_value[beta_v]},
                              "value_and_bedrooms": {"beta": beta, "gamma": gamma, **fit_beds},
                              "final": final},
               "beta_grid_value_only": grid_value, "tests": results,
               "by_region": by_region.round(2).reset_index().to_dict(orient="records")}
    config.report("rent_metrics.json").write_text(json.dumps(metrics, indent=2))
    charts(kept[("ONS bedroom averages, Sep 2026", final)], kept[("London postcode districts, 2025-26", final)],
           by_region, ref, len(out))

    ex = out.sample(10, random_state=5)
    rows = ["| Where | Home | Value | Rent / month | Gross yield |", "|---|---|---:|---:|---:|"]
    for _, r in ex.iterrows():
        beds = "studio" if r.beds_fine == "studio" else f"{r.beds_fine} bed" if pd.notna(r.beds_fine) else "? bed"
        rows.append(f"| {r.district} | {rp.TYPES[r.ptype]}, {beds}, {r.area_m2:.0f} m² | {rp.gbp(r.value)} | "
                    f"£{r.rent_month:,.0f} | {r.gross_yield_pct:.1f}% |")
    names = list(methods)
    hdr = "| Method | " + " | ".join(tests) + " |"
    table = [hdr, "|---|" + "---:|" * len(tests)]
    for m in names:
        table.append(f"| {m} | " + " | ".join(f"{results[tn][m]['MdAPE_pct']}% ({results[tn][m]['within_10_pct']}%)"
                                              for tn in tests) + " |")
    cells = " / ".join(f"{results[tn][final]['cells']}" for tn in tests)
    gb = kept[("ONS bedroom averages, Sep 2026", final)]
    by_beds = gb.groupby("key").err.agg(["size", "median", lambda e: (e.abs() <= 0.10).mean()])
    by_beds_rows = "\n".join(f"| {k} | {int(r.iloc[0])} | {r.iloc[1] * 100:+.1f}% | {r.iloc[2] * 100:.0f}% |"
                              for k, r in by_beds.iterrows())
    metrics["final_by_bedrooms_held_out"] = {k: {"groups": int(r.iloc[0]), "median_err_pct": round(r.iloc[1] * 100, 2),
                                                 "within_10_pct": round(r.iloc[2] * 100, 1)} for k, r in by_beds.iterrows()}
    config.report("rent_metrics.json").write_text(json.dumps(metrics, indent=2))
    text = f"""# Rent model

Rented stock: {len(out):,} homes whose latest EPC (lodged in the last {CERT_YEARS} years) says "rented (private)".
Values and rents for {ref:%B %Y}. {la_level:.1%} of homes are anchored to their own council's ONS figures, the rest to their region.

Fitted on half the councils' ONS bedroom averages (mean absolute log error on that half):
value only, beta {beta_v}: {grid_value[beta_v][OBJ]}%; value and bedrooms, beta {beta} with bedroom effects
{", ".join(f"{b}: {np.exp(v):.2f}x" for b, v in gamma.items())} relative to 2 bed: {fit_beds[OBJ]}%.
Final model (chosen on that half only): **{final.lstrip("+ ")}**.

## Held-out checks

Median error, with the share of groups within 10% in brackets. Each group is one area's homes with a given
number of bedrooms (at least {MIN_CELL} of ours and {MIN_CELL} ONS rents). Councils used for fitting are excluded,
except in the London test, whose postcode-district figures were never used. Groups per test: {cells}.

{chr(10).join(table)}

Final model by bedrooms (ONS averages, held-out councils):

| Bedrooms | Groups | Median error | Within 10% |
|---|---:|---:|---:|
{by_beds_rows}

## Ten random rented homes

{chr(10).join(rows)}

Sources: ONS Price Index of Private Rents (monthly, Sep 2026) and its median and quartiles dataset; VOA/ONS
private rental market summary statistics (Oct 2022 to Sep 2023); ONS private rental market in London
(Apr 2025 to Mar 2026). Assumptions: bedrooms = EPC habitable rooms minus one, or minus two for houses with 4+ rooms; a home is let
if its latest EPC says so; never-sold flats leasehold, houses freehold.
Charts: `rent_check.png`, `rent_yield_by_region.png`.
"""
    config.report("rent.md").write_text(text, encoding="utf-8")
    print(text)


def charts(g_la: pd.DataFrame, g_lon: pd.DataFrame, by_region: pd.DataFrame, ref: pd.Timestamp, n: int) -> None:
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
    fig.suptitle("Rent model vs official figures it never saw", x=0.02, ha="left", fontsize=14, fontweight="bold")
    rp.subtitle(fig, "Each dot: one area's 1, 2, 3 or 4+ bed homes. Grey band: within ±10%.")
    fig.savefig(config.report("rent_check.png"))
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=200)
    fig.subplots_adjust(top=0.83, left=0.30, right=0.94, bottom=0.10)
    y = np.arange(len(by_region))
    ax.barh(y, by_region.yield_pct, color=rp.SLOT[0], height=0.72)
    for yi, (v, r) in enumerate(zip(by_region.yield_pct, by_region.rent)):
        ax.text(v + 0.08, yi, f"{v:.1f}%  (£{r:,.0f}/mo)", va="center", color=rp.INK2, fontsize=9.5)
    ax.set_yticks(y, by_region.index), ax.set_xlim(0, by_region.yield_pct.max() * 1.5)
    ax.grid(axis="y", visible=False), ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Median gross yield: 12 x monthly rent / value")
    fig.suptitle("Gross rental yield by region", x=0.02, ha="left", fontsize=14, fontweight="bold")
    rp.subtitle(fig, f"{n / 1e6:.1f}m privately rented homes, valued and rented at {ref:%b %Y} prices.\n"
                     "In brackets: median monthly rent.")
    fig.savefig(config.report("rent_yield_by_region.png"))
    plt.close(fig)
