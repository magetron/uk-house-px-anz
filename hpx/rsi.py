"""Stage 4: our own repeat-sales price index (Case-Shiller style), compared with UK HPI.

BMN regression: for a property sold at months s < t, log(p_t / p_s) = b_t - b_s + e.
Case-Shiller 3-stage weighting: residual variance grows with the gap between sales, so stage 2
fits e^2 = a + c * gap and stage 3 re-weights each pair by 1 / sqrt(fitted variance).
"""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import lsqr

from . import config, db
from .config import posix

BASE = pd.Timestamp("2015-01-01")       # our base; UK HPI (Jan 2023 = 100 in the 2026 files) is rebased to it
MAX_ANNUAL_LOG_GROWTH = 0.35            # drop pairs implying > ~42%/yr: usually renovations or non-market sales
MIN_GAP_DAYS = 182
GEOS = {
    "K04000001": "England and Wales", "E12000007": "London", "E12000008": "South East",
    "E12000009": "South West", "E12000006": "East of England", "E12000005": "West Midlands",
    "E12000004": "East Midlands", "E12000003": "Yorkshire and The Humber", "E12000002": "North West",
    "E12000001": "North East", "W92000004": "Wales",
}


def load_pairs(con) -> pd.DataFrame:
    sales = posix(config.work("sales"))
    return con.sql(f"""
        SELECT region_code,
               datediff('month', DATE '1995-01-01', prev_sale_date) AS m1,
               datediff('month', DATE '1995-01-01', sale_date)      AS m2,
               datediff('day', prev_sale_date, sale_date)           AS gap,
               ln(price) - ln(lag_price)                            AS y
        FROM (SELECT *, lag(price) OVER (PARTITION BY property_id ORDER BY sale_date, transaction_id) AS lag_price,
                        lag(ppd_category) OVER (PARTITION BY property_id ORDER BY sale_date, transaction_id) AS lag_cat
              FROM '{sales}')
        WHERE prev_sale_date IS NOT NULL AND ppd_category = 'A' AND lag_cat = 'A'
          AND ptype = prev_ptype AND ptype <> 'O' AND NOT prev_new_build
          AND price >= 10000 AND lag_price >= 10000
    """).df()


def fit_index(p: pd.DataFrame, n_months: int) -> np.ndarray:
    """Return log index b[0..n_months-1] with b[0] = 0 (Jan 1995)."""
    p = p[(p.gap >= MIN_GAP_DAYS) & (p.m2 > p.m1)]
    p = p[(p.y / np.maximum(p.gap / 365.25, 1.0)).abs() <= MAX_ANNUAL_LOG_GROWTH]
    n = len(p)
    rows = np.repeat(np.arange(n), 2)
    cols = np.column_stack([p.m2.values, p.m1.values]).ravel()
    vals = np.tile([1.0, -1.0], n)
    keep = cols > 0                                         # month 0 is the base, b[0] = 0
    X = csr_matrix((vals[keep], (rows[keep], cols[keep] - 1)), shape=(n, n_months - 1))
    y = p.y.values

    b = lsqr(X, y, atol=1e-10, btol=1e-10, iter_lim=5000)[0]                  # stage 1
    resid2 = (y - X @ b) ** 2
    gap = p.gap.values / 365.25
    A = np.column_stack([np.ones(n), gap])
    coef = np.linalg.lstsq(A, resid2, rcond=None)[0]                          # stage 2
    var = np.clip(A @ coef, np.percentile(resid2, 5) + 1e-6, None)
    w = 1.0 / np.sqrt(var)
    b = lsqr(X.multiply(w[:, None]).tocsr(), y * w, atol=1e-10, btol=1e-10, iter_lim=5000)[0]  # stage 3
    return np.concatenate([[0.0], b]), n


def run() -> None:
    con = db.connect()
    hpi = posix(config.work("hpi"))
    with db.step("load repeat-sales pairs"):
        pairs = load_pairs(con)
    # Price Paid runs a month or so past the latest UK HPI release, so the index can too.
    n_months = int(pairs.m2.max()) + 1                                         # Jan 1995 .. latest sale
    months = pd.date_range("1995-01-01", periods=n_months, freq="MS")
    base_i = months.get_loc(BASE)

    out, summary = [], {}
    for code, name in GEOS.items():
        sub = pairs if code == "K04000001" else pairs[pairs.region_code == code]
        with db.step(f"repeat-sales index: {name}"):
            b, n_used = fit_index(sub, n_months)
        idx = 100 * np.exp(b - b[base_i])
        out.append(pd.DataFrame({"area_code": code, "area_name": name, "month": months, "rsi": idx}))
        summary[name] = {"pairs": int(n_used)}
    rsi = pd.concat(out)

    uk = con.sql(f"SELECT area_code, month, idx AS hpi FROM '{hpi}' WHERE ptype = 'ALL'").df()
    uk["month"] = pd.to_datetime(uk.month)
    base_vals = uk[uk.month == BASE].set_index("area_code").hpi
    uk["hpi"] = 100 * uk.hpi / uk.area_code.map(base_vals)                    # rebase UK HPI to our base month
    both = rsi.merge(uk, on=["area_code", "month"], how="left")
    for name, g in both.groupby("area_name"):
        g = g.sort_values("month").dropna()
        a = np.log(g.rsi).diff(12)
        h = np.log(g.hpi).diff(12)
        ok = a.notna() & h.notna()
        summary[name].update({
            "corr_annual_growth": round(float(np.corrcoef(a[ok], h[ok])[0, 1]), 3),
            "mean_abs_diff_annual_growth_pct": round(float((a[ok] - h[ok]).abs().mean() * 100), 2),
            "rsi_latest": round(float(g.rsi.iloc[-1]), 1), "hpi_latest": round(float(g.hpi.iloc[-1]), 1),
        })
    con.register("rsi_df", both)
    con.execute(f"COPY rsi_df TO '{posix(config.work('rsi'))}' (FORMAT parquet)")
    config.report("rsi_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))

    fig, axes = plt.subplots(3, 4, figsize=(18, 11), sharex=True)
    for ax, name in zip(axes.ravel(), GEOS.values()):
        g = both[both.area_name == name]
        ax.plot(g.month, g.rsi, label="repeat-sales (ours)", lw=1.2)
        ax.plot(g.month, g.hpi, label="UK HPI", lw=1.2, alpha=0.8)
        ax.set_title(f"{name}  (corr of annual growth {summary[name]['corr_annual_growth']})", fontsize=9)
        ax.grid(alpha=0.3)
    axes.ravel()[-1].axis("off")
    axes.ravel()[0].legend(fontsize=8)
    fig.suptitle("Repeat-sales index from Price Paid Data vs UK HPI (both rebased to Jan 2015 = 100)")
    fig.tight_layout()
    fig.savefig(config.report("rsi_vs_hpi.png"), dpi=110)
