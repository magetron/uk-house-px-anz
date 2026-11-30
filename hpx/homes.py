"""Optional stage: value every home with an EPC, for the map app (`python -m hpx homes`).

One row per home (latest EPC certificate per property) in work/homes.parquet:
  where      OS Open UPRN point when the EPC carries a UPRN that OS lists, else the centre of the postcode's located homes
  what       type, bedrooms (EPC habitable rooms rule, as in the rent stage; from floor area when the EPC has no
             room count), floor area, build year, energy rating
  last sale  the property's latest standard Price Paid sale (category A, at least £10,000): price, date, and that
             price moved to the reference month with the local UK HPI (the same `price_adj` the models learn on).
             The model's previous-sale features use the latest sale of any kind, as in training.
  value      the model stage's final model (LightGBM, blended with the neural network when saved) at the
             reference month, as if the home sold then, with its 80% range
             (reports/value_ranges.json, from the model stage)
  gap        value / last sale moved to the reference month - 1 ("discrepancy" in the app)
  odd sale   last sales that look below market are flagged, and those homes valued without their own sales
  rent       the rent stage's model (ONS anchor by council x type, shared by value and bedrooms), gross yield

Shared with the rent stage: `load_homes` and `features` build the model's features for homes that are not being sold.
Set HPX_HOMES_REGION (e.g. E12000007 for London) to build one region only.
"""
from __future__ import annotations

import json
import os

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import config, db, models
from .config import posix
from .models import CAT_COLS

REGION = os.environ.get("HPX_HOMES_REGION", "")
MARKET = "s.ppd_category = 'A' AND s.price >= 10000"
BEDS = ["1", "2", "3", "4+"]
EPC_COLS = ["epc_prop_id", "postcode", "certificate_number", "lodgement_date", "total_floor_area",
            "number_habitable_rooms", "number_heated_rooms", "property_type", "built_form", "build_year_est",
            "current_energy_rating", "current_energy_efficiency", "tenure", "floor_level", "flat_top_storey",
            "flat_storey_count", "extension_count", "number_open_fireplaces", "main_fuel", "mains_gas_flag",
            "glazed_type", "floor_height", "multi_glaze_proportion", "local_authority", "region"]


def load_homes(con, ref: pd.Timestamp, where: str = "", cert_years: int | None = None) -> pd.DataFrame:
    """Latest certificate per EPC property (optionally filtered), its current council, and its last sale."""
    epc, match, sales = (posix(config.work(n)) for n in ("epc", "match", "sales"))
    sample = "" if models.SAMPLE_PCT >= 100 else f"AND hash(epc_prop_id) % 100 < {models.SAMPLE_PCT}"
    recent = "" if cert_years is None else f"AND lodgement_date >= DATE '{ref:%Y-%m-%d}' - INTERVAL {cert_years} YEAR"
    return con.sql(f"""
        WITH latest AS (
          SELECT {', '.join(EPC_COLS)} FROM '{epc}'
          WHERE postcode LIKE '% %' {sample}
          QUALIFY row_number() OVER (PARTITION BY epc_prop_id ORDER BY lodgement_date DESC, certificate_number DESC) = 1
        ), stock AS (
          SELECT * FROM latest
          WHERE total_floor_area BETWEEN 15 AND 1500 {recent} {where}
        ), pc_la AS (            -- current council codes by postcode, from recent certificates
          SELECT postcode, mode(local_authority) AS la_now FROM '{epc}'
          WHERE lodgement_date >= DATE '2024-01-01' AND postcode IN (SELECT postcode FROM stock) GROUP BY postcode
        ), last_sale AS (        -- the same definition of "previous sale" as the sales stage: any category
          SELECT m.epc_prop_id, max_by(s.property_id, s.sale_date) AS property_id,
                 max_by(s.ptype, s.sale_date) AS sale_ptype, max_by(s.duration, s.sale_date) AS sale_duration,
                 max_by(s.price_adj, s.sale_date) AS last_price_adj, max(s.sale_date) AS last_sale_date,
                 max_by(s.price, s.sale_date) AS last_price, max_by(s.new_build, s.sale_date) AS last_new_build,
                 max_by(s.ppd_category, s.sale_date) AS last_category, count(*) AS n_sales,
                 max_by(s.postcode, s.sale_date) AS sale_postcode, max_by(s.saon, s.sale_date) AS saon,
                 max_by(s.paon, s.sale_date) AS paon, max_by(s.street, s.sale_date) AS street,
                 max_by(s.town_city, s.sale_date) AS town, max_by(s.locality, s.sale_date) AS locality,
                 -- the last standard market sale (category A, at least £10,000): what the app compares with
                 max_by(s.price, s.sale_date) FILTER (WHERE {MARKET}) AS mkt_price,
                 max(s.sale_date) FILTER (WHERE {MARKET}) AS mkt_date,
                 max_by(s.price_adj, s.sale_date) FILTER (WHERE {MARKET}) AS mkt_price_adj,
                 max_by(s.new_build, s.sale_date) FILTER (WHERE {MARKET}) AS mkt_new_build
          FROM '{match}' m JOIN '{sales}' s USING (property_id)
          WHERE m.epc_prop_id IN (SELECT epc_prop_id FROM stock)
          GROUP BY m.epc_prop_id
        )
        SELECT st.*, coalesce(p.la_now, st.local_authority) AS la_rent, st.local_authority AS la_code,
               CASE WHEN st.region = 'W99999999' THEN 'W92000004' ELSE st.region END AS region_code,
               ls.* EXCLUDE (epc_prop_id)
        FROM stock st LEFT JOIN pc_la p USING (postcode) LEFT JOIN last_sale ls USING (epc_prop_id)
    """).df()


def features(st: pd.DataFrame, ref: pd.Timestamp, keep_fuel: set, keep_glaze: set) -> pd.DataFrame:
    """The model stage's features for homes that are not being sold, as if each sold at the reference month."""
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
    st["prev_new_build"] = pd.to_numeric(st.last_new_build, errors="coerce").astype("float64").where(st.has_prev == 1)
    st["n_prev_sales"] = pd.to_numeric(st.n_sales, errors="coerce").fillna(0).astype("float64")
    # Location keys as in models.load: Price Paid's postcode and address when the home has sold, else the EPC's.
    pc = st.sale_postcode.astype("string").fillna(st.postcode.astype("string"))
    st["postcode"] = pc
    st["area"] = pc.str.extract(r"^([A-Z]{1,2})", expand=False)
    st["district"] = pc.str.split(" ").str[0]
    st["sector"] = st.district + " " + pc.str.split(" ").str[1].str[0]
    saon = st.saon.astype("string").fillna("")
    st["building"] = np.where(saon != "", (pc + "|" + st.paon.astype("string").fillna("") + "|"
                                           + st.street.astype("string").fillna("")).fillna(""),
                              "epc|" + st.epc_prop_id.astype(str))        # houses and never-sold homes: no block
    st["log_area"] = np.log(st.total_floor_area)
    st["area_per_room"] = st.total_floor_area / st.number_habitable_rooms.where(st.number_habitable_rooms > 0)
    st["floor_num"] = models.parse_floor(st.floor_level)
    st["flat_top"] = st.flat_top_storey.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    st["mains_gas"] = st.mains_gas_flag.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    for src, dst, keep in (("main_fuel", "main_fuel_grp", keep_fuel), ("glazed_type", "glazed_grp", keep_glaze)):
        s = st[src].astype("string").str.lower().str.strip()
        st[dst] = s.where(s.isin(keep), "other").fillna("missing")
    rooms = st.number_habitable_rooms.to_numpy(dtype=float)
    # EPCs count habitable rooms, not bedrooms. Flats and small houses: rooms - 1 (one living room); houses with
    # 4+ rooms: rooms - 2 (living + dining). This matches the ONS bedroom mix of rents (see the rent stage).
    bedrooms = np.where((st.ptype.to_numpy() != "F") & (rooms >= 4), rooms - 2, rooms - 1)
    st["beds"] = pd.cut(bedrooms, [-np.inf, 1, 2, 3, np.inf], labels=BEDS).astype(object)
    st["beds_fine"] = pd.cut(bedrooms, [-np.inf, 0, 1, 2, 3, np.inf], labels=["studio"] + BEDS).astype(object)
    return st


class Valuer:
    """The model stage's training sales (for location encodings), saved LightGBM and neural network, loaded once."""

    def __init__(self, con):
        df = models.load(con)
        self.keep_fuel = set(df.main_fuel_grp.unique()) - {"other", "missing"}
        self.keep_glaze = set(df.glazed_grp.unique()) - {"other", "missing"}
        self.train, _, _ = models.split(df)
        del df
        self.booster = lgb.Booster(model_file=str(config.WORK / "gbm_model.txt"))
        self.feats = self.booster.feature_name()           # whatever the saved model was trained on
        self.levels = [lv for lv in models.ALL_TE_LEVELS if "te_" + "_".join(lv) in self.feats]
        self.net, self.w = models.load_final()                # neural network blended in, when saved

    def __call__(self, raw: pd.DataFrame, ref: pd.Timestamp, ignore_sales: bool = False) -> pd.DataFrame:
        """Features plus `value`, the model's price for each home at the reference month. With `ignore_sales`, as if
        the home had never sold (its own sales already stay out of the location encodings)."""
        st = features(raw, ref, self.keep_fuel, self.keep_glaze)
        if ignore_sales:
            st["has_prev"], st["n_prev_sales"] = 0.0, 0.0
            for c in ("log_prev_adj", "years_since_prev", "prev_same_ptype", "prev_new_build"):
                st[c] = np.nan
        train = self.train.copy()
        models.target_encode(train, [st], levels=self.levels)
        models.set_categories(train, [st])
        del train
        log_v = self.booster.predict(st[self.feats])
        if self.net is not None and self.w > 0:
            log_v = self.w * self.net.predict(st) + (1 - self.w) * log_v
        st["value"] = np.exp(log_v)
        rng = config.report("value_ranges.json")       # written by the model stage alongside the saved model
        if rng.exists():
            lo, hi = models.apply_ranges(json.loads(rng.read_text()), st, log_v)
            st["value_lo"], st["value_hi"] = np.exp(lo), np.exp(hi)
        else:
            st["value_lo"] = st["value_hi"] = np.nan
        for c in CAT_COLS:                                  # back to plain strings for output
            st[c] = st[c].astype("string")
        return st


def rent_for(meta: pd.DataFrame, ref: pd.Timestamp) -> np.ndarray:
    """Monthly rent from the rent stage's fitted model: each council x type's ONS anchor, shared by value and
    bedrooms with the cell means taken over that cell's rented homes (work/rents.parquet)."""
    from . import rent as R
    met = json.loads(config.report("rent_metrics.json").read_text())
    p = next(x["params"] for x in met["fit_half_a"]["ladder"] if x["model"] == met["fit_half_a"]["final"])
    levels = R.pipr_levels(R.read_pipr(), ref)
    rented = pd.read_parquet(config.work("rents"))
    rented["beds"] = rented.beds_fine.replace({"studio": "1"})

    def w(logv, loc, cell_loc_mean, beds):
        home = logv - loc
        return (p["b_loc"] * loc + p["b_home"] * home + p["b_loc_hi"] * np.maximum(loc - cell_loc_mean, 0)
                + p["b_home_hi"] * np.maximum(home, 0) + pd.Series(beds).map({b: p[b] for b in BEDS}).fillna(0.0).to_numpy())

    rented["loc"] = np.log(rented.area_value)
    rented["cell"] = rented.la_rent.astype(str) + "|" + rented.ptype.astype(str)
    rented["cell_loc"] = rented.groupby("cell")["loc"].transform("mean")
    rented["w"] = w(np.log(rented.value.to_numpy()), rented["loc"].to_numpy(), rented.cell_loc.to_numpy(), rented.beds)
    cells = rented.groupby("cell").agg(w_mean=("w", "mean"), loc_mean=("loc", "mean"))
    dist_loc = rented.groupby(["district", "ptype"])["loc"].first()      # area_value is per district x type
    cell = meta.la_rent.astype(str) + "|" + meta.ptype.astype(str)
    c = cells.reindex(cell.to_numpy())
    loc = dist_loc.reindex(pd.MultiIndex.from_arrays([meta.district.astype(str), meta.ptype.astype(str)])).to_numpy()
    loc = np.where(np.isfinite(loc), loc, c.loc_mean.to_numpy())
    anchor = (meta[["la_rent", "ptype"]].set_axis(["area_code", "key"], axis=1)
              .merge(levels[["area_code", "key", "gm"]], on=["area_code", "key"], how="left")["gm"].to_numpy())
    beds = meta.beds_fine.replace({"studio": "1"})
    wi = w(np.log(meta.value.to_numpy()), loc, c.loc_mean.to_numpy(), beds)
    return anchor * np.exp(wi - c.w_mean.to_numpy())


REGIONS = ["E12000007", "E12000008", "E12000006", "E12000009", "E12000005", "E12000004", "E12000003",
           "E12000002", "E12000001", "W99999999"]        # EPC region codes (Wales is W99999999 there)


def uprn_points(con) -> None:
    """work/uprn.parquet (uprn, lat, lon) from the latest OS Open UPRN CSV zip in data/os-open-uprn, if missing."""
    out = config.work("uprn")
    if out.exists():
        return
    import zipfile
    src = sorted((config.DATA / "os-open-uprn").glob("osopenuprn_*_csv.zip"))[-1]
    with zipfile.ZipFile(src) as z, db.step(f"OS Open UPRN points from {src.name}"):
        member = next(n for n in z.namelist() if n.endswith(".csv"))
        csv = config.WORK / member
        z.extract(member, config.WORK)
        con.execute(f"""COPY (SELECT UPRN::BIGINT AS uprn, LATITUDE::DOUBLE AS lat, LONGITUDE::DOUBLE AS lon
                              FROM read_csv('{posix(csv)}', header = true))
                        TO '{posix(out)}' (FORMAT parquet, COMPRESSION zstd)""")
        csv.unlink()


def run() -> None:
    con = db.connect()
    hpi = posix(config.work("hpi"))
    ref = pd.Timestamp(db.one(con, f"SELECT max(month) FROM '{hpi}'")[0])
    uprn_points(con)
    with db.step("training sales and the saved model"):
        valuer = Valuer(con)
    parts = []
    for i, region in enumerate([REGION] if REGION else REGIONS):
        with db.step(f"value homes in {region}"):
            raw = load_homes(con, ref, f"AND region = '{region}'")
            st = valuer(raw, ref)
            del raw
            st["rent_month"] = rent_for(st, ref)
            path = config.WORK / f"homes_part{i}.parquet"
            table(st).to_parquet(path, index=False)
            parts.append(path)
            print(f"[hpx] {region}: {len(st):,} homes", flush=True)
            del st
    locate(con, parts)
    for p in parts:
        p.unlink()
    flag_odd_sales(con, valuer, ref)
    fill_beds(con, ref)
    places(con)


# A last standard sale looks below market (a shared-ownership part share, a Right to Buy discount, a sale between
# relatives) when the model values the home far above it, or well above it while the sale before was much higher.
# How these were chosen: DESIGN.md, "Odd last sales".
ODD_GAP = 50            # value at least this % above the last sale in today's money
ODD_GAP_PREV = 20       # or at least this % above it, and
ODD_PREV = 1.4          # the sale before at least this many times the last sale, both in today's money


def flag_odd_sales(con, valuer: Valuer, ref: pd.Timestamp) -> None:
    """Adds `odd_sale`, `prev_price_now` and `prev_date` (the sale before the last standard sale, any kind, at least
    £10,000 in today's money) to homes.parquet, and values the flagged homes again without their own sales: an odd
    sale says little about the home's price, and the model's previous-sale features would pull the value towards it."""
    homes, sales = posix(config.work("homes")), posix(config.work("sales"))
    if "odd_sale" in {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{homes}'").fetchall()}:
        print("[hpx] homes.parquet is already flagged; run the whole homes stage to rebuild it", flush=True)
        return
    with db.step("flag odd last sales and value those homes without their own sales"):
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE prev AS
            WITH sp AS (SELECT s.epc_prop_id AS id, s.sale_date, s.price, max(s.prev_price_adj) AS prev_price_now,
                               max(s.prev_sale_date) AS prev_date
                        FROM '{sales}' s WHERE {MARKET} AND s.prev_price_adj >= 10000 GROUP BY ALL)
            SELECT h.id, sp.prev_price_now, sp.prev_date,
                   coalesce(h.gap_pct >= {ODD_GAP} OR (h.gap_pct >= {ODD_GAP_PREV}
                            AND sp.prev_price_now >= {ODD_PREV} * h.last_price_now), FALSE) AS odd_sale
            FROM '{homes}' h LEFT JOIN sp ON sp.id = h.id AND sp.sale_date = h.last_date AND sp.price = h.last_price
            WHERE h.last_price IS NOT NULL""")
        # Valued as if never sold, the model puts ordinary sold homes about 6% lower (probably because homes that had
        # not sold since 1995 sell cheaper). So also value a sample of ordinary sold homes that way, and scale the
        # flagged homes' values back up by the median shift for their type, in London or not.
        con.register("redo", con.sql(f"""
            SELECT id, odd_sale, ptype || '|' || (region = 'E12000007')::INT::VARCHAR AS grp, value AS value_now
            FROM '{homes}' h JOIN prev p USING (id)
            WHERE odd_sale OR (abs(gap_pct) < 20 AND hash(id) % 200 = 0)""").df())
        st = valuer(load_homes(con, ref, "AND epc_prop_id IN (SELECT id FROM redo)"), ref, ignore_sales=True)
        st = st.merge(con.sql("SELECT * FROM redo").df(), left_on="epc_prop_id", right_on="id", suffixes=("", "_redo"))
        ok = ~st.odd_sale
        shift = (st.value_now[ok] / st.value[ok]).groupby(st.grp[ok]).median()
        st = st[st.odd_sale].copy()
        f = st.grp.map(shift).fillna(float(shift.median())).to_numpy()
        for c in ("value", "value_lo", "value_hi"):
            st[c] = st[c].to_numpy() * f
        st["rent_month"] = rent_for(st, ref)
        new = table(st)[["id", "value", "value_lo", "value_hi", "rent_month", "gap_pct", "yield_pct"]]
        print("[hpx] never-sold shift by type|London: " + ", ".join(f"{k} x{v:.3f}" for k, v in shift.items()), flush=True)
        del st
        con.register("revalued", new)
        tmp = config.work("homes_tmp")
        con.execute(f"""
            COPY (
              SELECT h.* REPLACE (coalesce(r.value, h.value) AS value, coalesce(r.value_lo, h.value_lo) AS value_lo,
                                  coalesce(r.value_hi, h.value_hi) AS value_hi,
                                  coalesce(r.rent_month, h.rent_month) AS rent_month,
                                  coalesce(r.gap_pct, h.gap_pct) AS gap_pct, coalesce(r.yield_pct, h.yield_pct) AS yield_pct),
                     p.odd_sale, p.prev_price_now, p.prev_date
              FROM '{homes}' h LEFT JOIN prev p USING (id) LEFT JOIN revalued r USING (id)
              ORDER BY h.region, h.district, h.lat
            ) TO '{posix(tmp)}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
        s = con.sql(f"""SELECT count(*) FILTER (WHERE r.id IS NOT NULL) AS n, avg(p.odd_sale::INT) AS share,
                               median(r.value / h.value) AS change
                        FROM '{homes}' h JOIN prev p USING (id) LEFT JOIN revalued r USING (id)""").df().iloc[0]
        final = config.work("homes")
        final.unlink()
        tmp.rename(final)
    print(f"[hpx] odd last sales: {int(s.n):,} homes ({s.share:.1%} of homes with a sale); their values moved by "
          f"x{s.change:.2f} at the median when valued without their own sales", flush=True)


def fill_beds(con, ref: pd.Timestamp) -> None:
    """Bedrooms for homes whose EPC has no room count (most homes built since 2012): the commonest count among homes
    of the same type and floor area (5 m² bands) built since 2000 that have one, else of any age; marked
    `beds_from_area`. Their rent and yield are worked out again with it. On recent homes that have a room count this
    guess matched 71% of the time and was within one bedroom 97% of the time (DESIGN.md, Approach 6)."""
    homes = posix(config.work("homes"))
    if "beds_from_area" in {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM '{homes}'").fetchall()}:
        print("[hpx] homes.parquet already has bedrooms from floor area; run the whole homes stage to rebuild it", flush=True)
        return
    with db.step("bedrooms from floor area where the EPC has no room count"):
        est = con.sql(f"""
            WITH m AS (SELECT ptype, least(floor(area_m2 / 5) * 5, 300) AS band,
                              mode(beds) FILTER (WHERE build_year >= 2000) AS recent, mode(beds) AS any_age
                       FROM '{homes}' WHERE beds IS NOT NULL GROUP BY ALL)
            SELECT h.id, h.la_code AS la_rent, h.ptype, h.district, h.value,
                   coalesce(m.recent, m.any_age) AS beds_fine
            FROM '{homes}' h JOIN m ON m.ptype = h.ptype AND m.band = least(floor(h.area_m2 / 5) * 5, 300)
            WHERE h.beds IS NULL""").df()
        est["rent_month"] = np.round(rent_for(est, ref), 0)
        est["yield_pct"] = 1200 * est.rent_month / est.value
        con.register("est", est[["id", "beds_fine", "rent_month", "yield_pct"]])
        tmp = config.work("homes_tmp")
        con.execute(f"""
            COPY (
              SELECT h.* REPLACE (coalesce(h.beds, e.beds_fine) AS beds, coalesce(e.rent_month, h.rent_month) AS rent_month,
                                  coalesce(e.yield_pct, h.yield_pct) AS yield_pct),
                     e.id IS NOT NULL AS beds_from_area
              FROM '{homes}' h LEFT JOIN est e USING (id)
              ORDER BY h.region, h.district, h.lat
            ) TO '{posix(tmp)}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
        final = config.work("homes")
        final.unlink()
        tmp.rename(final)
    print(f"[hpx] bedrooms from floor area: {len(est):,} homes", flush=True)


def places(con) -> None:
    """Names the app's search box knows, each with its homes' centre and extent: councils (ONS names), postcode
    districts, and Price Paid towns and localities. The extent leaves out the furthest 1% of homes each side."""
    from . import rent as R
    names = R.read_pipr()[["area_code", "Area name"]].drop_duplicates("area_code").set_axis(["la_code", "name"], axis=1)
    con.register("la_names", names)
    homes = posix(config.work("homes"))
    ext = ("count(*) AS homes, median(lat) AS lat, median(lon) AS lon, quantile_cont(lat, 0.01) AS south, "
           "quantile_cont(lat, 0.99) AS north, quantile_cont(lon, 0.01) AS west, quantile_cont(lon, 0.99) AS east")
    with db.step("place names for the search box"):
        con.execute(f"""
            COPY (
              SELECT 'council' AS kind, n.name, la_code AS code, {ext} FROM '{homes}' h JOIN la_names n USING (la_code)
                        GROUP BY n.name, la_code
              UNION ALL SELECT 'district', district, district, {ext} FROM '{homes}' GROUP BY district
              UNION ALL SELECT 'town', town, town, {ext} FROM '{homes}' WHERE town IS NOT NULL GROUP BY town
                        HAVING count(*) >= 50
              UNION ALL SELECT 'locality', locality, locality, {ext} FROM '{homes}' WHERE locality IS NOT NULL
                        GROUP BY locality HAVING count(*) >= 50
            ) TO '{posix(config.work("places"))}' (FORMAT parquet)""")


def table(st: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "id": st.epc_prop_id.astype(str).to_numpy(),
        "uprn": pd.to_numeric(st.epc_prop_id.astype(str).str.extract(r"^U(\d+)$", expand=False),
                              errors="coerce").astype("Int64").to_numpy(),
        "postcode": st.postcode.astype("string").to_numpy(), "district": st.district.astype("string").to_numpy(),
        "la_code": st.la_rent.astype("string").to_numpy(), "region": st.region_code.astype("string").to_numpy(),
        "ptype": st.ptype.astype("string").to_numpy(), "beds": st.beds_fine.astype("string").to_numpy(),
        "area_m2": st.total_floor_area.to_numpy(), "build_year": st.build_year_est.to_numpy(),
        "energy": st.current_energy_rating.astype("string").to_numpy(), "tenure_epc": st.tenure.astype("string").to_numpy(),
        "floor": st.floor_num.to_numpy(), "duration": st.duration.astype("string").to_numpy(),
        "saon": st.saon.astype("string").to_numpy(), "paon": st.paon.astype("string").to_numpy(),
        "street": st.street.astype("string").to_numpy(), "town": st.town.astype("string").to_numpy(),
        "locality": st.locality.astype("string").to_numpy(),
        "last_price": pd.to_numeric(st.mkt_price, errors="coerce").to_numpy(dtype=float),
        "last_date": pd.to_datetime(st.mkt_date).to_numpy(),
        "last_price_now": pd.to_numeric(st.mkt_price_adj, errors="coerce").to_numpy(dtype=float),
        "last_new_build": pd.to_numeric(st.mkt_new_build, errors="coerce").to_numpy(dtype=float),
        "n_sales": st.n_prev_sales.to_numpy(), "value": np.round(st.value.to_numpy(), -2),
        "value_lo": np.round(st.value_lo.to_numpy(), -3), "value_hi": np.round(st.value_hi.to_numpy(), -3),
        "rent_month": np.round(st.rent_month.to_numpy(), 0)})
    out["gap_pct"] = 100 * (out.value / out.last_price_now - 1)
    out["yield_pct"] = 1200 * out.rent_month / out.value
    return out


def locate(con, parts) -> None:
    files = "[" + ", ".join(f"'{posix(p)}'" for p in parts) + "]"
    tmp = config.work("homes_tmp")
    with db.step("locate homes (OS Open UPRN, else postcode centre) and write homes.parquet"):
        con.execute(f"""
            COPY (
              WITH h AS (SELECT h.*, u.lat, u.lon FROM read_parquet({files}) h
                         LEFT JOIN '{posix(config.work("uprn"))}' u ON u.uprn = h.uprn),
                   pc AS (SELECT postcode, avg(lat) AS plat, avg(lon) AS plon FROM h WHERE lat IS NOT NULL GROUP BY postcode)
              SELECT h.* EXCLUDE (lat, lon), coalesce(h.lat, pc.plat) AS lat, coalesce(h.lon, pc.plon) AS lon,
                     h.lat IS NOT NULL AS exact
              FROM h LEFT JOIN pc USING (postcode)
              WHERE coalesce(h.lat, pc.plat) IS NOT NULL
              ORDER BY region, district, lat
            ) TO '{posix(tmp)}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)""")
    final = config.work("homes")
    final.unlink(missing_ok=True)
    tmp.rename(final)
    s = con.sql(f"""SELECT count(*) AS homes, avg(exact::INT) AS exact, avg((last_price IS NOT NULL)::INT) AS sold,
                           median(gap_pct) AS median_gap, median(yield_pct) AS median_yield
                    FROM '{posix(final)}'""").df().iloc[0]
    print(f"[hpx] homes.parquet: {int(s.homes):,} homes, {s.exact:.1%} at their own point, {s.sold:.1%} with a sale; "
          f"median gap to last sale {s.median_gap:+.1f}%, median gross yield {s.median_yield:.1f}%")
