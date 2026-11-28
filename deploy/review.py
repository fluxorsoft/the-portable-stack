"""Chapter 22: the review a person reads before promoting a retrained model. Champion against candidate, overall and
for each loyalty tier, from the Kubeflow Model Registry and the metrics each training run logged.

    python deploy/review.py --registry http://127.0.0.1:8081                  (make review)
    python deploy/review.py --registry http://127.0.0.1:8081 --candidate v6   (a given version, not the newest)

It changes nothing. The gate has already checked the floor and the margin; the questions left are a person's: is any
tier worse in a way the business would mind, and is the gain worth a change in production?
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.stack import champion, registry, run_metrics, versions  # noqa: E402

ROWS = [("test AUC", "test_roc_auc"), ("gold", "test_roc_auc_gold"), ("silver", "test_roc_auc_silver"),
        ("bronze", "test_roc_auc_bronze"), ("precision", "precision"), ("recall", "recall"),
        ("depth", "max_depth"), ("learning rate", "learning_rate"), ("trees", "trees")]


def main(a) -> int:
    mr = registry(a.registry, author="review")
    champ = champion(mr)
    all_versions = versions(mr)
    if a.candidate:
        cand = all_versions.get(a.candidate)
        if cand is None:
            print(f"no version {a.candidate} (the registry has: {', '.join(sorted(all_versions))})")
            return 1
    else:
        cands = [v for v in all_versions.values() if v.custom_properties.get("stage") == "candidate"]
        if not cands:
            print(f"no candidate waiting: {champ.name} is champion and nothing newer is registered")
            return 0
        cand = max(cands, key=lambda v: int(v.name.lstrip("v")))
    runs = {v.name: v.custom_properties["pipeline_run"] for v in (champ, cand)}
    m = {name: run_metrics(run) for name, run in runs.items()}

    print(f"{'':<14}{'champion':>12}{'candidate':>12}{'change':>10}")
    print(f"{'version':<14}{champ.name:>12}{cand.name:>12}")
    print(f"{'pipeline run':<14}{runs[champ.name][:8]:>12}{runs[cand.name][:8]:>12}")
    for label, key in ROWS:
        c, n = m[champ.name].get(key), m[cand.name].get(key)
        if c is None or n is None:
            continue
        spec = ".0f" if key in ("max_depth", "trees") else ("g" if key == "learning_rate" else ".4f")
        change = "" if key in ("max_depth", "trees", "learning_rate") else f"{n - c:+.4f}"
        print(f"{label:<14}{format(c, spec):>12}{format(n, spec):>12}{change:>10}")
    worst = min(("gold", "silver", "bronze"),
                key=lambda t: m[cand.name][f"test_roc_auc_{t}"] - m[champ.name][f"test_roc_auc_{t}"])
    drop = m[cand.name][f"test_roc_auc_{worst}"] - m[champ.name][f"test_roc_auc_{worst}"]
    print(f"\nlargest change for one tier: {worst} {drop:+.4f}")
    print(f"""
The gate already checked the floor and the margin. Your questions: is any tier worse in a way the business would mind?
Is the gain worth a change in production? If yes:
  make promote VERSION={cand.name} APPROVED_BY="<your name and role>" REASON="<why>"
If no, do nothing: the champion stays, and this report is your record of looking.""")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default="http://127.0.0.1:8081")
    ap.add_argument("--candidate", help="the version to review (default: the newest candidate)")
    sys.exit(main(ap.parse_args()))
