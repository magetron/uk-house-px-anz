"""Stage 6: phone-friendly charts and worked examples from the model stage's test predictions."""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from . import config

# Reference palette (dataviz skill, light mode): categorical slots in fixed order, blue ramp, chrome.
SLOT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
BLUE_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]
OVER, UNDER = "#2a78d6", "#e34948"                     # diverging pair: blue = estimate above price, red = below
SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
MODELS = {"final": "LightGBM", "hedonic_ridge": "Hedonic regression", "comparables": "Local £/m² median",
          "prev_sale_index": "Last sale + local index"}
REGIONS = {"E12000001": "North East", "E12000002": "North West", "E12000003": "Yorkshire & Humber",
           "E12000004": "East Midlands", "E12000005": "West Midlands", "E12000006": "East of England",
           "E12000007": "London", "E12000008": "South East", "E12000009": "South West", "W92000004": "Wales"}
TYPES = {"D": "Detached", "S": "Semi", "T": "Terrace", "F": "Flat"}
BANDS = [0, 100e3, 150e3, 200e3, 250e3, 300e3, 400e3, 500e3, 750e3, 1e6, np.inf]
BAND_LABELS = ["< £100k", "£100–150k", "£150–200k", "£200–250k", "£250–300k", "£300–400k",
               "£400–500k", "£500–750k", "£750k–1m", "£1m +"]


def style() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif", "font.sans-serif": ["Segoe UI", "Helvetica", "Arial", "DejaVu Sans"],
        "font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": AXIS, "axes.linewidth": 0.8, "axes.labelcolor": INK2, "text.color": INK,
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": INK2, "ytick.labelcolor": INK2,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
    })


def subtitle(fig, text: str) -> None:
    fig.text(0.02, 0.935, text, color=INK2, fontsize=10, ha="left", va="top")


def within(err: pd.Series, tol: float = 0.10) -> float:
    return float((err.abs() <= tol).mean() * 100)


def pct_fmt(v, _=None) -> str:
    return f"{v:+.0f}%" if v else "0%"


def gbp(v: float) -> str:
    return f"£{v / 1e6:.2f}m" if v >= 1e6 else f"£{v / 1e3:,.0f}k"


def run() -> None:
    style()
    p = pd.read_parquet(config.work("predictions"))
    # The final model: the LightGBM + neural net blend when the model stage made one, else LightGBM alone.
    p["pred_final"] = p.pred_blend if "pred_blend" in p else p.pred_final
    MODELS["final"] = NAME = "LightGBM + neural net" if "pred_blend" in p else "LightGBM"
    p["err_final"] = p.pred_final / p.price - 1
    n, start, end = len(p), p.sale_date.min(), p.sale_date.max()
    count = f"{n / 1e6:.2f}m" if n >= 1e6 else f"{n / 1e3:,.0f}k"
    period = f"{count} sales, {start:%b %Y} to {end:%b %Y}, never seen in training"
    summary = {}

    # 1. Estimate vs actual price -----------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(6.4, 6.8), dpi=200)
    fig.subplots_adjust(top=0.86, left=0.15, right=0.95, bottom=0.11)
    lo, hi = 40e3, 3e6
    q = p[(p.price.between(lo, hi)) & (p.pred_final.between(lo, hi))]
    xs = np.linspace(np.log10(lo), np.log10(hi), 50)
    ax.fill_between(10 ** xs, 0.9 * 10 ** xs, 1.1 * 10 ** xs, color=GRID, alpha=0.9, lw=0, zorder=1)
    ax.hexbin(q.price, q.pred_final, xscale="log", yscale="log", gridsize=70, bins="log", mincnt=3,
                   cmap=LinearSegmentedColormap.from_list("blue", BLUE_RAMP), linewidths=0, zorder=2)
    ax.plot([lo, hi], [lo, hi], color=INK2, lw=1, zorder=3)
    ticks = [50e3, 100e3, 200e3, 500e3, 1e6, 2e6]
    for set_ticks in (ax.set_xticks, ax.set_yticks):
        set_ticks(ticks, [gbp(t) for t in ticks])
    ax.minorticks_off()
    ax.set_xlim(lo, hi), ax.set_ylim(lo, hi)
    ax.set_xlabel("Actual sale price"), ax.set_ylabel("Model estimate")
    ax.text(0.04, 0.95, f"{within(p.err_final):.0f}% of estimates land inside\nthe grey band (within ±10%)",
            transform=ax.transAxes, va="top", fontsize=10, color=INK)
    fig.suptitle(f"{NAME} estimate vs actual sale price", x=0.02, ha="left", fontsize=14, fontweight="bold")
    subtitle(fig, f"{period}.\nDarker hexagons hold more sales (log scale).")
    fig.savefig(config.report("pred_vs_actual.png"))
    plt.close(fig)

    # 2. Error distribution, the model ladder (properties that sold before, so all four apply) -------
    r = p[p.pred_prev_sale_index.notna()]
    fig, ax = plt.subplots(figsize=(6.4, 6.0), dpi=200)
    fig.subplots_adjust(top=0.84, left=0.12, right=0.96, bottom=0.12)
    bins = np.linspace(-0.5, 0.5, 81)
    mid = (bins[:-1] + bins[1:]) / 2 * 100
    summary["ladder_repeat_sales_within10"] = {}
    top = 0.0
    for i, (k, name) in enumerate(MODELS.items()):
        e = r[f"pred_{k}"] / r.price - 1
        h, _ = np.histogram(e, bins=bins)                 # errors beyond ±50% fall outside the bins
        share = h / len(e) * 100
        top = max(top, share.max())
        w10 = within(e)
        summary["ladder_repeat_sales_within10"][k] = round(w10, 1)
        ax.plot(mid, share, color=SLOT[i], lw=2, label=f"{name}  ({w10:.0f}% within ±10%)", zorder=3 + (k == "final"))
    ax.axvspan(-10, 10, color=GRID, alpha=0.6, lw=0, zorder=1)
    ax.xaxis.set_major_formatter(pct_fmt)
    ax.set_xlim(-50, 50), ax.set_ylim(0, top * 1.45)              # headroom for the legend
    ax.set_xlabel("Estimate error (above or below the sale price)"), ax.set_ylabel("Share of sales per 1.25% bin (%)")
    ax.legend(loc="upper left", fontsize=9.5, handlelength=1.4)
    fig.suptitle("Taller, narrower peak = better model", x=0.02, ha="left", fontsize=14, fontweight="bold")
    subtitle(fig, f"{len(r) / 1e3:,.0f}k test sales of homes that sold before, so all four models apply.\n"
                  "Grey band: within ±10%. Errors beyond ±50% are off the chart.")
    fig.savefig(config.report("error_distribution.png"))
    plt.close(fig)

    # 3. By price band: accuracy and bias (two measures, two panels, shared bands) --------------------
    p["band"] = pd.cut(p.price, BANDS, labels=BAND_LABELS, right=False)
    g = p.groupby("band", observed=True).agg(
        sales=("price", "size"), w10=("err_final", lambda e: within(e)), bias=("err_final", lambda e: e.median() * 100))
    summary["by_price_band"] = g.round(1).reset_index().astype({"band": str}).to_dict(orient="records")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(6.4, 6.4), dpi=200, sharey=True)
    fig.subplots_adjust(top=0.82, left=0.21, right=0.97, bottom=0.10, wspace=0.12)
    y = np.arange(len(g))[::-1]
    a1.barh(y, g.w10, color=SLOT[0], height=0.72)
    for yi, v in zip(y, g.w10):
        a1.text(v - 1.5, yi, f"{v:.0f}%", va="center", ha="right", color="#ffffff", fontsize=9)
    a1.set_yticks(y, g.index.astype(str))
    a1.set_xlim(0, 75), a1.set_title("Within ±10%", fontsize=11)
    a1.grid(axis="y", visible=False)
    colors = [OVER if v >= 0 else UNDER for v in g.bias]
    a2.barh(y, g.bias, color=colors, height=0.72)
    for yi, v in zip(y, g.bias):
        a2.text(v + (0.6 if v >= 0 else -0.6), yi, f"{v:+.1f}%", va="center", ha="left" if v >= 0 else "right",
                color=INK2, fontsize=9)
    lim = max(5, float(np.ceil(g.bias.abs().max() * 1.45 + 2)))
    a2.set_xlim(-lim, lim), a2.axvline(0, color=AXIS, lw=0.8)
    a2.xaxis.set_major_formatter(pct_fmt)
    a2.set_title("Median error", fontsize=11), a2.grid(axis="y", visible=False)
    a2.tick_params(axis="y", length=0)
    fig.suptitle(f"{NAME} by sale price", x=0.02, ha="left", fontsize=14, fontweight="bold")
    subtitle(fig, "Right panel: blue = estimate above the price, red = below.\n"
                  "Cheap homes get over-valued and dear ones under-valued.")
    fig.savefig(config.report("by_price_band.png"))
    plt.close(fig)

    # 4. By region -----------------------------------------------------------------------------------
    p["region"] = p.region_code.map(REGIONS)
    g = (p.dropna(subset=["region"]).groupby("region")
         .agg(sales=("price", "size"), w10=("err_final", lambda e: within(e)),
              mdape=("err_final", lambda e: e.abs().median() * 100))
         .sort_values("w10"))
    summary["by_region"] = g.round(1).reset_index().to_dict(orient="records")
    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=200)
    fig.subplots_adjust(top=0.83, left=0.30, right=0.96, bottom=0.10)
    ax.barh(np.arange(len(g)), g.w10, color=SLOT[0], height=0.72)
    for yi, (v, md) in enumerate(zip(g.w10, g.mdape)):
        ax.text(v + 0.8, yi, f"{v:.0f}%", va="center", color=INK2, fontsize=9.5)
    ax.set_yticks(np.arange(len(g)), g.index), ax.set_xlim(0, 75)
    ax.grid(axis="y", visible=False), ax.tick_params(axis="y", length=0)
    ax.set_xlabel("Share of estimates within ±10% of the sale price")
    fig.suptitle(f"{NAME} accuracy by region", x=0.02, ha="left", fontsize=14, fontweight="bold")
    subtitle(fig, period + ".")
    fig.savefig(config.report("by_region.png"))
    plt.close(fig)

    # 5. Worked examples: a random handful of test sales -------------------------------------------
    ex = p.sample(10, random_state=11).sort_values("sale_date")
    rows = ["| Sold | Where | Home | Price | Estimate | Error |", "|---|---|---|---:|---:|---:|"]
    for _, s in ex.iterrows():
        home = f"{TYPES.get(s.ptype, s.ptype)}, {s.total_floor_area:.0f} m²"
        rows.append(f"| {s.sale_date:%b %Y} | {s.district} | {home} | {gbp(s.price)} | {gbp(s.pred_final)} | "
                    f"{s.err_final * 100:+.0f}% |")
    examples = "\n".join(rows)
    config.report("examples.md").write_text(
        f"# Ten random test sales and the {NAME} estimate\n\n"
        "Postcode district only. Prices from HM Land Registry Price Paid Data; floor area from the EPC register.\n\n"
        + examples + "\n", encoding="utf-8")
    summary["overall_within10"] = round(within(p.err_final), 1)
    config.report("report_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(examples)
    print(json.dumps(summary, indent=2, default=str))
