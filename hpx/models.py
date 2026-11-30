"""Stage 5: model ladder on a time split. See DESIGN.md, Approach 3.

Every model predicts log(price_adj), the price moved to the reference month with the local UK HPI.
Predictions are moved back to sale-month pounds with the same index before scoring.
"""
from __future__ import annotations

import json
import os

import lightgbm as lgb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.linear_model import Ridge
from sklearn.preprocessing import OneHotEncoder

from . import config, db
from .config import posix

TRAIN_START = os.environ.get("HPX_TRAIN_START", "2015-01-01")
CUTOFF = os.environ.get("HPX_CUTOFF", "2025-01-01")          # test = sales on or after this date
VALID_MONTHS = 3                                              # last months of train used for early stopping
MAX_TRAIN = int(os.environ.get("HPX_MAX_TRAIN", "8000000"))
COMPARABLES_YEARS = 5
SEED = 7
SAMPLE_PCT = int(os.environ.get("HPX_SAMPLE_PCT", "100"))     # e.g. 2 for a quick smoke test (sampled by property)

CAT_COLS = ["ptype", "duration", "property_type", "built_form", "current_energy_rating", "tenure",
            "main_fuel_grp", "glazed_grp", "region_code", "la_code", "area"]
NUM_COLS = ["log_area", "total_floor_area", "number_habitable_rooms", "number_heated_rooms", "area_per_room",
            "build_year_est", "current_energy_efficiency", "floor_num", "flat_top", "flat_storey_count",
            "extension_count", "number_open_fireplaces", "mains_gas", "floor_height", "multi_glaze_proportion",
            "new_build", "cert_age_years", "cert_before", "t_years",
            "has_prev", "log_prev_adj", "years_since_prev", "prev_same_ptype"]
TE_LEVELS = [("area",), ("district",), ("sector",), ("sector", "ptype")]


# ---------------------------------------------------------------- data

def load(con) -> pd.DataFrame:
    sales = posix(config.work("sales"))
    df = con.sql(f"""
        SELECT transaction_id, property_id, sale_date, price, price_adj, idx_sale, idx_ref,
               ptype, new_build::INT AS new_build, duration, postcode, la_code, region_code,
               total_floor_area, number_habitable_rooms, number_heated_rooms, property_type, built_form,
               build_year_est, current_energy_rating, current_energy_efficiency, tenure, floor_level,
               flat_top_storey, flat_storey_count, extension_count, number_open_fireplaces, main_fuel,
               mains_gas_flag, glazed_type, floor_height, multi_glaze_proportion, cert_before::INT AS cert_before,
               datediff('day', lodgement_date, sale_date) / 365.25 AS cert_age_years,
               datediff('day', DATE '1995-01-01', sale_date) / 365.25 AS t_years,
               prev_price_adj, prev_ptype,
               datediff('day', prev_sale_date, sale_date) / 365.25 AS years_since_prev,
               regexp_extract(postcode, '^([A-Z]{{1,2}})', 1)                       AS area,
               split_part(postcode, ' ', 1)                                         AS district,
               split_part(postcode, ' ', 1) || ' ' || left(split_part(postcode, ' ', 2), 1) AS sector,
               -- Block of flats: units (SAON) sharing a postcode, building number/name and street.
               -- Houses get their own sale id, so the level never pools them (always falls back to postcode).
               CASE WHEN coalesce(saon, '') <> '' THEN postcode || '|' || coalesce(paon, '') || '|' || coalesce(street, '')
                    ELSE transaction_id END                                         AS building
        FROM '{sales}'
        WHERE ppd_category = 'A' AND ptype IN ('D', 'S', 'T', 'F')
          AND sale_date >= DATE '{TRAIN_START}'
          AND total_floor_area BETWEEN 15 AND 1500
          AND price >= 10000 AND idx_sale IS NOT NULL AND postcode LIKE '% %'
          {'' if SAMPLE_PCT >= 100 else f'AND hash(property_id) % 100 < {SAMPLE_PCT}'}
    """).df()
    raw_num = ["price", "price_adj", "idx_sale", "idx_ref", "prev_price_adj", "total_floor_area",
               "number_habitable_rooms", "number_heated_rooms", "build_year_est", "current_energy_efficiency",
               "flat_storey_count", "extension_count", "number_open_fireplaces", "floor_height",
               "multi_glaze_proportion", "new_build", "cert_before", "cert_age_years", "t_years", "years_since_prev"]
    for c in raw_num:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")    # nullable ints -> float with NaN
    df["y"] = np.log(df.price_adj)
    df["log_area"] = np.log(df.total_floor_area)
    df["area_per_room"] = df.total_floor_area / df.number_habitable_rooms.where(df.number_habitable_rooms > 0)
    df["has_prev"] = df.prev_price_adj.notna().astype("float64")
    df["log_prev_adj"] = np.log(df.prev_price_adj.where(df.prev_price_adj >= 10000))
    same = (df.prev_ptype.astype("string") == df.ptype.astype("string")).fillna(False).astype("float64")
    df["prev_same_ptype"] = same.where(df.has_prev == 1)
    df["floor_num"] = parse_floor(df.floor_level)
    df["flat_top"] = df.flat_top_storey.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    df["mains_gas"] = df.mains_gas_flag.astype("string").map({"Y": 1.0, "N": 0.0}).astype("float64")
    df["main_fuel_grp"] = top_n(df.main_fuel, 12)
    df["glazed_grp"] = top_n(df.glazed_type, 8)
    return df


def parse_floor(s: pd.Series) -> pd.Series:
    t = s.astype("string").str.lower().str.strip()
    num = pd.to_numeric(t.str.extract(r"^(-?\d+)", expand=False), errors="coerce")
    num = num.mask(t.str.contains("ground", na=False), 0).mask(t.str.contains("basement", na=False), -1)
    return num.where(num.between(-1, 60)).astype(float)


def top_n(s: pd.Series, n: int) -> pd.Series:
    s = s.astype("string").str.lower().str.strip()
    keep = s.value_counts().index[:n]
    return s.where(s.isin(keep), "other").fillna("missing")


def split(df: pd.DataFrame):
    cutoff = pd.Timestamp(CUTOFF)
    valid_start = cutoff - pd.DateOffset(months=VALID_MONTHS)
    d = pd.to_datetime(df.sale_date)
    train, valid, test = df[d < valid_start], df[(d >= valid_start) & (d < cutoff)], df[d >= cutoff]
    if len(train) > MAX_TRAIN:
        train = train.sample(MAX_TRAIN, random_state=SEED)
    return train.copy(), valid.copy(), test.copy()


# ---------------------------------------------------------------- location encodings

def target_encode(train, others, m=30.0, k=5, levels=TE_LEVELS):
    """Hierarchical, smoothed target encoding of log GBP/m2 (reference-month money).

    Each level shrinks to the level above (area -> district -> sector -> sector x type).
    Train rows get out-of-fold values (folds by property, so repeat sales never leak); other frames use all of train.
    """
    y = train.y - train.log_area
    fold = pd.util.hash_pandas_object(train.property_id, index=False).values % k
    prior_tr = pd.Series(y.mean(), index=train.index)
    priors_o = [pd.Series(y.mean(), index=o.index) for o in others]
    def key(d, keys):
        out = d[keys[0]].astype(str)
        for k_ in keys[1:]:
            out = out + "|" + d[k_].astype(str)
        return out

    for level in levels:
        keys = list(level)
        name = "te_" + "_".join(keys)
        grp = key(train, keys)
        frame = pd.DataFrame({"g": grp.values, "f": fold, "y": y.values}, index=train.index)
        s_all = frame.groupby("g")["y"].transform("sum")
        n_all = frame.groupby("g")["y"].transform("count")
        s_f = frame.groupby(["g", "f"])["y"].transform("sum")
        n_f = frame.groupby(["g", "f"])["y"].transform("count")
        s, n = s_all - s_f, n_all - n_f
        train[name] = (s + m * prior_tr) / (n + m)
        train["n_" + name[3:]] = np.log1p(n)
        stats = frame.groupby("g")["y"].agg(["sum", "count"])
        for o, prior in zip(others, priors_o):
            st = stats.reindex(key(o, keys).values)
            ss, nn = st["sum"].fillna(0).values, st["count"].fillna(0).values
            o[name] = (ss + m * prior.values) / (nn + m)
            o["n_" + name[3:]] = np.log1p(nn)
        prior_tr = train[name]
        priors_o = [o[name] for o in others]
    return [c for lv in levels for c in ("te_" + "_".join(lv), "n_" + "_".join(lv))]


# ---------------------------------------------------------------- models

def comparables(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Median log GBP/m2 of recent sales nearby, most specific level with >= 5 sales."""
    recent = train[pd.to_datetime(train.sale_date) >= pd.Timestamp(CUTOFF) - pd.DateOffset(years=COMPARABLES_YEARS)]
    recent = recent.assign(ppm=recent.y - recent.log_area)
    pred = np.full(len(test), np.nan)
    for keys in [["sector", "ptype"], ["sector"], ["district", "ptype"], ["district"],
                 ["area", "ptype"], ["area"], ["ptype"]]:
        g = recent.groupby(keys)["ppm"].agg(["median", "count"])
        g = g[g["count"] >= 5][["median"]].reset_index()
        val = test[keys].merge(g, on=keys, how="left")["median"].to_numpy(dtype=float)  # left merge keeps row order
        pred = np.where(np.isnan(pred), val, pred)
    return pred + test.log_area.to_numpy()


def hedonic_ridge(train, test):
    cats = ["ptype", "duration", "property_type", "built_form", "current_energy_rating", "tenure",
            "region_code", "sector", "rooms_cap", "age_band"]
    def prep(d):
        d = d.copy()
        d["rooms_cap"] = d.number_habitable_rooms.clip(0, 10).fillna(-1).astype(int).astype(str)
        d["age_band"] = (d.build_year_est // 10 * 10).fillna(0).astype(int).astype(str)
        return d
    tr, te = prep(train), prep(test)
    enc = OneHotEncoder(handle_unknown="ignore", min_frequency=20, sparse_output=True, dtype=np.float32)
    Xc_tr = enc.fit_transform(tr[cats].astype(str))
    Xc_te = enc.transform(te[cats].astype(str))
    num = lambda d: sparse.csr_matrix(np.column_stack([d.log_area, d.log_area ** 2, d.new_build]).astype(np.float32))
    X_tr, X_te = sparse.hstack([num(tr), Xc_tr]).tocsr(), sparse.hstack([num(te), Xc_te]).tocsr()
    model = Ridge(alpha=1.0, solver="sparse_cg", max_iter=2000).fit(X_tr, tr.y)
    return model.predict(X_te)


GBM_PARAMS = dict(objective="huber", alpha=0.5, learning_rate=0.05, num_leaves=255, min_data_in_leaf=200,
                  feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0,
                  max_cat_to_onehot=8, cat_smooth=20, verbose=-1, seed=SEED, num_threads=config.THREADS)


def set_categories(train, others) -> None:
    """Categorical columns -> pandas categories fixed by the training frame (unseen values become missing)."""
    for d in (train, *others):
        for c in CAT_COLS:
            d[c] = d[c].astype("string").fillna("missing")
    cats = {c: pd.CategoricalDtype(sorted(train[c].unique())) for c in CAT_COLS}
    for d in (train, *others):
        for c in CAT_COLS:
            d[c] = d[c].astype(cats[c])


def fit_gbm(train, valid, feats, rounds=3000, init_model=None, **overrides) -> lgb.Booster:
    dtr = lgb.Dataset(train[feats], train.y, categorical_feature=CAT_COLS, free_raw_data=False)
    dva = lgb.Dataset(valid[feats], valid.y, reference=dtr)
    return lgb.train({**GBM_PARAMS, **overrides}, dtr, num_boost_round=rounds, valid_sets=[dva],
                     init_model=init_model, callbacks=[lgb.early_stopping(100), lgb.log_evaluation(500)])


def gbm(train, valid, test, te_cols):
    feats = NUM_COLS + te_cols + CAT_COLS
    set_categories(train, [valid, test])
    model = fit_gbm(train, valid, feats)
    imp = pd.Series(model.feature_importance("gain"), index=feats).sort_values()
    model.save_model(str(config.WORK / "gbm_model.txt"), num_iteration=model.best_iteration)
    return model.predict(test[feats], num_iteration=model.best_iteration), imp, model.best_iteration


# ---------------------------------------------------------------- evaluation

def to_price(pred_log_adj, d):
    return np.exp(pred_log_adj) * d.idx_sale.values / d.idx_ref.values


def scores(actual, pred) -> dict:
    ok = np.isfinite(pred)
    a, p = np.asarray(actual)[ok], np.asarray(pred)[ok]
    ape = np.abs(p / a - 1)
    return {"n": int(ok.sum()), "MdAPE_pct": round(float(np.median(ape) * 100), 2),
            "PPE10_pct": round(float((ape <= 0.10).mean() * 100), 1),
            "PPE20_pct": round(float((ape <= 0.20).mean() * 100), 1),
            "median_bias_pct": round(float(np.median(p / a - 1) * 100), 2)}


def md_table(rows: dict) -> str:
    out = ["| Model | Sales | MdAPE | Within 10% | Within 20% | Median bias |", "|---|---:|---:|---:|---:|---:|"]
    for name, s in rows.items():
        out.append(f"| {name} | {s['n']:,} | {s['MdAPE_pct']}% | {s['PPE10_pct']}% | {s['PPE20_pct']}% | "
                   f"{s['median_bias_pct']}% |")
    return "\n".join(out)


def run() -> None:
    con = db.connect()
    with db.step("load modelling table"):
        df = load(con)
        train, valid, test = split(df)
        del df
    print(f"[hpx] train {len(train):,}  valid {len(valid):,}  test {len(test):,}")

    with db.step("location target encodings"):
        te_cols = target_encode(train, [valid, test])

    preds = {}
    with db.step("comparables"):
        preds["comparables"] = comparables(pd.concat([train, valid]), test)
    with db.step("hedonic ridge"):
        preds["hedonic_ridge"] = hedonic_ridge(pd.concat([train, valid]), test)
    with db.step("LightGBM"):
        preds["gbm"], imp, best_iter = gbm(train, valid, test, te_cols)
    preds["prev_sale_index"] = test.log_prev_adj.values

    actual = test.price.values
    prices = {k: to_price(v, test) for k, v in preds.items()}
    order = ["prev_sale_index", "comparables", "hedonic_ridge", "gbm"]

    # One row per test sale with every model's estimate (sale-month pounds), for `python -m hpx report`.
    keep = ["transaction_id", "sale_date", "district", "ptype", "new_build", "region_code", "la_code",
            "total_floor_area", "number_habitable_rooms", "build_year_est", "has_prev", "price"]
    pred_df = test[keep].copy()
    for c in ("ptype", "region_code", "la_code"):
        pred_df[c] = pred_df[c].astype("string")
    for k in order:
        pred_df[f"pred_{k}"] = prices[k]
    pred_df.to_parquet(config.work("predictions"), index=False)
    all_rows = {k: scores(actual, prices[k]) for k in order}
    rep = test.has_prev.values == 1
    rep_rows = {k: scores(actual[rep], prices[k][rep]) for k in order}
    by_type = {f"gbm, {t}": scores(actual[test.ptype.values == t], prices["gbm"][test.ptype.values == t])
               for t in ["D", "S", "T", "F"]}
    london = test.region_code.values == "E12000007"
    by_region = {"gbm, London": scores(actual[london], prices["gbm"][london]),
                 "gbm, rest of England and Wales": scores(actual[~london], prices["gbm"][~london])}

    metrics = {"train_start": TRAIN_START, "cutoff": CUTOFF, "train_rows": len(train), "valid_rows": len(valid),
               "test_rows": len(test), "gbm_best_iteration": best_iter, "all_test": all_rows,
               "repeat_sales_subset": rep_rows, "gbm_by_type": by_type, "gbm_by_region": by_region}
    config.report("metrics.json").write_text(json.dumps(metrics, indent=2))

    fig, ax = plt.subplots(figsize=(8, 9))
    imp.tail(30).plot.barh(ax=ax)
    ax.set_title("LightGBM feature importance (gain)")
    fig.tight_layout()
    fig.savefig(config.report("gbm_importance.png"), dpi=110)

    test_period = f"{pd.to_datetime(test.sale_date).min():%d/%m/%Y} to {pd.to_datetime(test.sale_date).max():%d/%m/%Y}"
    config.report("results.md").write_text(f"""# Results

Train: matched sales from {TRAIN_START} to the cutoff ({len(train):,} rows, sampled if over {MAX_TRAIN:,}; plus {len(valid):,} validation rows in the last {VALID_MONTHS} months).
Test: every matched standard sale from {CUTOFF} ({len(test):,} sales, {test_period}).
Scored on the actual sale price. MdAPE = median absolute percentage error; "within 10%" = share of estimates within 10% of the sale price.

## All test sales

{md_table(all_rows)}

`prev_sale_index` only covers properties that sold before, so compare it on the subset below.

## Test sales of properties that sold before

{md_table(rep_rows)}

## LightGBM by property type and area

{md_table({**by_type, **by_region})}

Feature importance: `gbm_importance.png`. Repeat-sales index vs UK HPI: `rsi_vs_hpi.png`, `rsi_summary.json`.
""", encoding="utf-8")
    print(config.report("results.md").read_text(encoding="utf-8"))
