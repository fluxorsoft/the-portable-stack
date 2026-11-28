"""Chapter 14: explaining the champion: what drives it overall, why one customer got their score, and who it serves
less well.

    python labs/ch14/explain.py --registry http://127.0.0.1:8081 --kfp http://127.0.0.1:8080     (make explain)

Asks the Kubeflow Model Registry for the champion and where its files are, reads its model.bst and columns.json
through the KFP UI's artifact download, and reads the test weeks from PostgreSQL with the same SQL the pipeline
trains from. Explanations are SHAP values, computed exactly for trees by XGBoost itself (pred_contribs=True, which
is TreeSHAP): for each customer, how much each input pushed the risk up or down from the average, in log-odds.
Nothing leaves your laptop.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "pipelines")]
from lapse_pipeline import TRAINING_SQL  # noqa: E402  the pipeline's own SQL
from tools.stack import champion, connect, model_file, model_inputs, query, registry  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--registry", default="http://127.0.0.1:8081")
ap.add_argument("--kfp", default="http://127.0.0.1:8080")
ap.add_argument("--until", default="2026-08-10")
ap.add_argument("--test-from", default="2026-06-01")
a = ap.parse_args()

champ = champion(registry(a.registry))
uri = registry(a.registry).get_model_artifact("gift-lapse-risk", champ.name).uri
cols = json.loads(model_file(a.kfp, uri, "columns.json"))
booster = xgb.Booster()
booster.load_model(bytearray(model_file(a.kfp, uri, "serve/model.bst")))
print(f"champion {champ.name} (test AUC {champ.custom_properties['test_roc_auc']} in the registry)")
print(f"  files: {uri}")

t0 = time.perf_counter()
with connect() as conn:
    df = query(conn, TRAINING_SQL, {"until": a.until})
test = df[pd.to_datetime(df["snapshot_date"]) >= a.test_from].reset_index(drop=True)
x = model_inputs(test, cols)
dm = xgb.DMatrix(x.values)
risk = booster.predict(dm)
shap = booster.predict(dm, pred_contribs=True)  # one column per input, plus the bias (the average) last
print(f"  {len(test)} test rows from PostgreSQL, test AUC {roc_auc_score(test['lapsed'], risk):.4f}; "
      f"read and explained in {time.perf_counter() - t0:.1f} s")
# SHAP values add up to the model's own score, row by row: a check that the explanation is exact, not an estimate
gap = np.abs(shap.sum(axis=1) - booster.predict(dm, output_margin=True)).max()
print(f"  SHAP values add up to the model's log-odds (largest difference {gap:.1e})")

# 1. Global: which inputs matter most, on average, and in which direction
imp = pd.DataFrame({"input": cols, "mean_abs_shap": np.abs(shap[:, :-1]).mean(axis=0),
                    "corr_with_value": [np.corrcoef(x[c].fillna(x[c].median()), shap[:, i])[0, 1]
                                        if x[c].std() > 0 else 0.0 for i, c in enumerate(cols)]})
imp = imp.sort_values("mean_abs_shap", ascending=False).head(8)
print("\nwhat drives the model (average size of each input's push, test weeks):")
for r in imp.itertuples():
    way = "higher value, higher risk" if r.corr_with_value > 0.2 else (
        "higher value, lower risk" if r.corr_with_value < -0.2 else "mixed")
    print(f"  {r.input:<26} {r.mean_abs_shap:.3f}   {way}")

# 2. Local: one customer, the highest risk in the last test week
last = test["snapshot_date"].max()
i = int(np.argmax(np.where(test["snapshot_date"] == last, risk, -1)))
contrib = pd.Series(shap[i, :-1], index=cols).sort_values(key=np.abs, ascending=False).head(5)
print(f"\nwhy one customer scored {risk[i]:.2f} on {pd.Timestamp(last).date()} (average starting point "
      f"{1 / (1 + np.exp(-shap[i, -1])):.2f}):")
for name, v in contrib.items():
    print(f"  {name:<26} {'+' if v > 0 else '-'}{abs(v):.2f}   (value {x.loc[i, name]:g})")
print(f"  actually lapsed: {'yes' if test.loc[i, 'lapsed'] else 'no'}")

# 3. Slices: is anyone served badly?
print("\ntest AUC by country (slices with at least 500 rows):")
for country, part in test.groupby("country"):
    if len(part) >= 500 and part["lapsed"].nunique() == 2:
        print(f"  {country:<16} {roc_auc_score(part['lapsed'], risk[part.index]):.4f}   ({len(part)} rows, "
              f"lapse rate {part['lapsed'].mean():.1%})")
print("\ntest AUC by loyalty tier:")
for tier, part in test.groupby("loyalty_tier"):
    print(f"  {tier:<16} {roc_auc_score(part['lapsed'], risk[part.index]):.4f}   ({len(part)} rows)")
