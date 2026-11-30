"""Optional stage: tune for London. Four variants scored on the same London test sales.

1. national             the model stage's LightGBM, as saved in work/gbm_model.txt
2. national_finetuned   that model plus extra trees fitted on London sales only (continued boosting)
3. london_only          a fresh LightGBM on London sales, same features
4. london_fine_location as 3, plus target encodings for the postcode unit and the block of flats
"""
from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from . import config, db, models
from .models import BASE_TE_LEVELS, CAT_COLS, NUM_COLS, TE_LEVELS

LONDON = "E12000007"
FINE_LEVELS = TE_LEVELS                 # the national model now has postcode and block levels too
ROUNDS = 8000
TYPES = {"D": "Detached", "S": "Semi", "T": "Terrace", "F": "Flat"}
NAMES = {"national": "National model", "national_finetuned": "National + London fine-tune",
         "london_only": "London-only model", "london_fine_location": "London-only + postcode & block prices"}


def london_only(london: pd.DataFrame, levels) -> tuple[np.ndarray, pd.DataFrame, lgb.Booster, list]:
    tr, va, te = models.split(london)
    te_cols = models.target_encode(tr, [va, te], levels=levels)
    models.set_categories(tr, [va, te])
    feats = NUM_COLS + te_cols + CAT_COLS
    model = models.fit_gbm(tr, va, feats, rounds=ROUNDS)
    return model.predict(te[feats], num_iteration=model.best_iteration), te, model, feats


def run() -> None:
    con = db.connect()
    with db.step("load modelling table"):
        df = models.load(con)
    london = df[df.region_code == LONDON].copy()

    with db.step("national features, rebuilt as in the model stage"):
        tr, va, te = models.split(df)
        del df
        te_cols = models.target_encode(tr, [va, te])
        models.set_categories(tr, [va, te])
        feats = NUM_COLS + te_cols + CAT_COLS
        n_tr, n_va, n_te = (d[d.region_code == LONDON].copy() for d in (tr, va, te))
        del tr, va, te
    print(f"[hpx] London: train {len(n_tr):,} (in the national sample)  valid {len(n_va):,}  test {len(n_te):,}")

    preds, iters = {}, {}
    national = lgb.Booster(model_file=str(config.WORK / "gbm_model.txt"))
    preds["national"] = national.predict(n_te[feats])
    iters["national"] = national.current_iteration()

    with db.step("fine-tune the national model on London"):
        ft = models.fit_gbm(n_tr, n_va, feats, rounds=3000, init_model=national,
                            learning_rate=0.02, num_leaves=63, min_data_in_leaf=100)
        preds["national_finetuned"] = ft.predict(n_te[feats], num_iteration=ft.best_iteration)
        iters["national_finetuned"] = ft.best_iteration
    del n_tr, n_va

    with db.step("London-only model"):
        p, te_l, m, _ = london_only(london, BASE_TE_LEVELS)
        preds["london_only"], iters["london_only"] = p, m.best_iteration
    with db.step("London-only model with postcode and block-of-flats prices"):
        p, te_f, m, f = london_only(london, FINE_LEVELS)
        preds["london_fine_location"], iters["london_fine_location"] = p, m.best_iteration
        imp = pd.Series(m.feature_importance("gain"), index=f).sort_values(ascending=False)
    for t in (te_l, te_f):
        assert (t.transaction_id.to_numpy() == n_te.transaction_id.to_numpy()).all(), "test rows differ"

    actual = n_te.price.to_numpy()
    prices = {k: models.to_price(v, n_te) for k, v in preds.items()}
    overall = {NAMES[k]: models.scores(actual, prices[k]) for k in NAMES}
    ptype = n_te.ptype.astype("string").to_numpy()
    by_type = {NAMES[k]: {TYPES[t]: models.scores(actual[ptype == t], prices[k][ptype == t]) for t in TYPES}
               for k in NAMES}
    metrics = {"test_rows": len(n_te), "iterations": iters, "overall": overall, "by_type": by_type,
               "fine_location_top_features": imp.head(12).round(0).to_dict()}
    config.report("london_metrics.json").write_text(json.dumps(metrics, indent=2))

    type_rows = ["| Model | Detached | Semi | Terrace | Flat |", "|---|---:|---:|---:|---:|"]
    for name, s in by_type.items():
        type_rows.append(f"| {name} | " + " | ".join(f"{s[t]['PPE10_pct']}%" for t in TYPES.values()) + " |")
    counts = ", ".join(f"{TYPES[t]} {int((ptype == t).sum()):,}" for t in TYPES)
    period = f"{pd.to_datetime(n_te.sale_date).min():%d/%m/%Y} to {pd.to_datetime(n_te.sale_date).max():%d/%m/%Y}"
    text = f"""# London: national model vs tuned for London

Test: {len(n_te):,} London sales, {period} ({counts}). Same train/test split as `results.md`.

{models.md_table(overall)}

Share within 10% by property type:

{chr(10).join(type_rows)}

Top features of the London-only model with postcode and block prices (gain): {", ".join(imp.head(8).index)}.
"""
    config.report("london.md").write_text(text, encoding="utf-8")
    print(text)
