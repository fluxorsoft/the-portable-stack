"""Chapter 20: while a canary is on, call the model 500 times, find out which version answered each call, compare
the two, and decide with a rule written down before the test.

    make serve CANARY=v5 PERCENT=10       # the challenger takes 10% of the calls, through the split router
    python labs/ch20/canary_report.py --calls 500 --model http://127.0.0.1:8083     (make canary-report)
    make serve                            # the rollback: the champion alone, on 100%

Which version answered? Three witnesses, which must agree:
  1. the router's response header X-Model-Version (deploy/serve.py writes the router);
  2. the score itself: this script loads both model files (from the registry's addresses, through the KFP UI's
     artifact download) and scores each customer with both, and every answer matches one of the two;
  3. each predictor pod's own request log (kubectl logs), counted before and after.

The decision rule, fixed before the test (change it in RULE below, never after seeing the numbers):
  1. the split worked: the challenger answered between 5% and 15% of the calls, and no call failed;
  2. it is not slower: its median latency is at most 20% above the champion's, or 2 ms, whichever is more;
  3. it is not worse offline: its test AUC in the registry is not below the champion's by more than 0.005;
  4. it does not upset the retention team: on the same customers, it changes the action (call, email or none) for
     at most 10% of them.
All four: PROMOTE (a person runs make promote). Any one fails: ROLL BACK to the champion on 100%.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path

import numpy as np
import xgboost as xgb

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "pipelines")]
from scoring_pipeline import WEEK_SQL  # noqa: E402  this week's customers, as the batch scoring reads them
from tools.stack import champion, connect, model_file, model_inputs, query, registry, versions  # noqa: E402

RULE = {"min_share": 0.05, "max_share": 0.15, "max_slower": 0.20, "slower_floor_ms": 2.0, "auc_margin": 0.005,
        "max_action_change": 0.10}

ap = argparse.ArgumentParser()
ap.add_argument("--calls", type=int, default=500)
ap.add_argument("--model", default="http://127.0.0.1:8083", help="the split router (or the predictor itself)")
ap.add_argument("--registry", default="http://127.0.0.1:8081")
ap.add_argument("--kfp", default="http://127.0.0.1:8080")
a = ap.parse_args()
kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl"))


def kc(*args: str) -> str:
    return subprocess.run([*kubectl, "-n", "gift-serving", *args], check=True, capture_output=True, text=True).stdout


mr = registry(a.registry, author="canary")
champ, all_v = champion(mr), versions(mr)
found = json.loads(kc("get", "inferenceservice", "-l", "gift/part=canary", "-o", "json"))["items"]
if not found:
    sys.exit("no canary is on: make serve CANARY=<version> PERCENT=10 first")
chall = all_v[found[0]["metadata"]["labels"]["model-version"]]
split = json.loads(kc("get", "deployment", "gift-lapse-risk-split", "-o", "json"))
print(f"champion {champ.name} (InferenceService gift-lapse-risk), challenger {chall.name} "
      f"(gift-lapse-risk-canary); router: {split['spec']['template']['metadata']['annotations']['gift/split']}")

# both models, and the order of their inputs, from the registry's addresses
models = {}
for v in (champ, chall):
    uri = mr.get_model_artifact("gift-lapse-risk", v.name).uri
    b = xgb.Booster()
    b.load_model(bytearray(model_file(a.kfp, uri, "serve/model.bst")))
    models[v.name] = (b, json.loads(v.custom_properties["columns"]))

with connect() as conn:
    df = query(conn, WEEK_SQL + " ORDER BY md5(o.customer_id) LIMIT %(n)s", {"week": None, "n": a.calls})
local = {}
for name, (b, cols) in models.items():
    local[name] = b.predict(xgb.DMatrix(model_inputs(df.drop(columns=["score_week"]), cols).values))
x = model_inputs(df.drop(columns=["score_week"]), models[champ.name][1])  # the order the callers use (champion's)
if models[chall.name][1] != models[champ.name][1]:
    sys.exit("the two versions expect their inputs in different orders: a canary cannot share one caller")


def served(pod: str) -> int:
    """How many predict requests a predictor pod has logged (uvicorn's access log)."""
    return kc("logs", pod, "-c", "kserve-container", "--tail", "-1").count('"POST /v1/models/gift-lapse-risk')


predictors = [p for p in kc("get", "pods", "-l", "component=predictor", "-o", "name").split()]
pods_before = {p: served(p) for p in predictors}
answered, by_header, latency, errors, first_headers = [], [], {}, 0, None
risk = np.zeros(len(x))
for i, inst in enumerate(x.to_numpy().tolist()):
    body = json.dumps({"instances": [[None if v != v else v for v in inst]]}).encode()
    req = urllib.request.Request(f"{a.model}/v1/models/gift-lapse-risk:predict", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            first_headers = first_headers or dict(r.headers)
            by_header.append(r.headers.get("X-Model-Version"))
            p = json.load(r)["predictions"][0]
    except OSError:
        errors += 1
        answered.append(None)
        by_header.append(None)
        continue
    ms = (time.perf_counter() - t0) * 1000
    risk[i] = p
    gaps = {name: abs(scores[i] - p) for name, scores in local.items()}
    who = min(gaps, key=gaps.get)
    if gaps[who] > 1e-5:
        who = "neither"
    answered.append(who)
    latency.setdefault(who, []).append(ms)
pods_after = {p: served(p) for p in pods_before}

n, h = Counter(answered), Counter(by_header)
agree = sum(1 for w, hv in zip(answered, by_header, strict=True) if w is not None and w == hv)
print(f"\n{a.calls} calls to {a.model}; headers of the first answer: "
      + ", ".join(f"{k}: {v}" for k, v in sorted(first_headers.items()) if k.lower() != "date"))
print("\nwitness 1, the router's X-Model-Version header: "
      + ", ".join(f"{k} {v}" for k, v in sorted(h.items(), key=lambda kv: str(kv[0]))))
print("witness 2, each answer matched to the two models' own scores:")
same = np.mean(np.abs(local[champ.name] - local[chall.name]) < 1e-5)
for name in (champ.name, chall.name):
    ms = sorted(latency.get(name, []))
    mine = [i for i, w in enumerate(answered) if w == name]
    print(f"  {name}: {n[name]:>4} calls ({n[name] / a.calls:.1%}); latency median "
          f"{ms[len(ms) // 2] if ms else float('nan'):.1f} ms, 95th percentile "
          f"{ms[int(len(ms) * 0.95)] if ms else float('nan'):.1f} ms; average risk "
          f"{risk[mine].mean() if mine else float('nan'):.3f}")
print(f"  unmatched answers: {n['neither']}, failed calls: {errors}; the two models give the same score to "
      f"{same:.1%} of these customers")
print(f"  header and score name the same version for {agree} of {a.calls} calls")
print("witness 3, each predictor pod's request log:")
for p in pods_before:
    print(f"  {p.split('/')[-1]}: {pods_after[p] - pods_before[p]} predict requests")


def action(r: np.ndarray) -> np.ndarray:
    return np.select([r >= 0.7, r >= 0.4], ["call", "email"], "none")


changed = float(np.mean(action(local[champ.name]) != action(local[chall.name])))
share = n[chall.name] / a.calls
med = {k: sorted(v)[len(v) // 2] for k, v in latency.items() if v}
auc_c, auc_n = float(champ.custom_properties["test_roc_auc"]), float(chall.custom_properties["test_roc_auc"])
base = med.get(champ.name, float("nan"))
limit_ms = max(base * (1 + RULE["max_slower"]), base + RULE["slower_floor_ms"])
checks = [
    (f"split worked: challenger share {share:.1%} within {RULE['min_share']:.0%} to {RULE['max_share']:.0%}, "
     f"{errors} failed calls", RULE["min_share"] <= share <= RULE["max_share"] and errors == 0),
    (f"not slower: median {med.get(chall.name, float('nan')):.1f} ms against a limit of {limit_ms:.1f} ms",
     med.get(chall.name, float("inf")) <= limit_ms),
    (f"not worse offline: test AUC {auc_n:.4f} against champion {auc_c:.4f} (margin {RULE['auc_margin']})",
     auc_n + RULE["auc_margin"] >= auc_c),
    (f"same customers, action changed for {changed:.1%} (limit {RULE['max_action_change']:.0%})",
     changed <= RULE["max_action_change"]),
]
print("\nthe decision rule:")
for text, ok in checks:
    print(f"  {'PASS' if ok else 'FAIL'}  {text}")
verdict = all(ok for _, ok in checks)
print(f"\nDECISION: {'PROMOTE ' + chall.name + ' (a person runs make promote)' if verdict else 'ROLL BACK'}"
      f"{'' if verdict else ': make serve puts the champion ' + champ.name + ' back on 100%'}")
