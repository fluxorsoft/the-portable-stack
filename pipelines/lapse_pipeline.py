"""Chapter 10: the lapse-risk pipeline on your own Kubeflow Pipelines, in three steps: extract, train, evaluate.

    python pipelines/lapse_pipeline.py                 # compile to lapse_pipeline.yaml
    python pipelines/lapse_pipeline.py --run --wait    # and run it on the KFP at --host

The data comes from PostgreSQL (the gold tables dbt built in Chapter 7). The database password is never in this
file: each step reads it from the Kubernetes secret `gift-postgres`, which you create once (see the README).
The split and the model are the same as in Books 1 and 2, so the results can be compared.
"""

import argparse
import sys
from pathlib import Path

from kfp import Client, compiler, dsl, kubernetes
from kfp.dsl import Dataset, Input, Metrics, Model, Output

PACKAGES = ["pandas==2.2.3", "pyarrow==18.1.0", "xgboost==2.1.4", "scikit-learn==1.6.1", "psycopg[binary]==3.2.3"]
BASE = "python:3.11-slim"

# The ORDER BY matters. PostgreSQL runs this join with parallel workers, and without ORDER BY the rows arrive in a
# different order on every run (the live test of 28 November: three runs of the query, three orders). XGBoost's
# subsample picks rows by position, so a different order gives a different model from the same data and settings.
TRAINING_SQL = """
SELECT e.customer_id, e.snapshot_date, e.lapsed,
  p.country, p.loyalty_tier, p.email_opt_in, p.tenure_days,
  o.orders_30d, o.orders_90d, o.orders_lifetime, o.spend_90d_gbp, o.avg_order_value_90d_gbp,
  o.days_since_last_order, o.return_rate_180d, o.distinct_categories_90d,
  g.sessions_7d, g.sessions_30d, g.active_days_30d, g.product_views_30d, g.add_to_cart_30d, g.searches_30d,
  g.days_since_last_visit,
  s.tickets_90d, s.complaints_90d, s.open_tickets, s.avg_resolution_hours_90d, s.days_since_last_ticket
FROM gold.lapse_entities e
JOIN gold.customer_profile_features p ON p.customer_id = e.customer_id AND p.feature_timestamp = e.snapshot_date::timestamptz
JOIN gold.order_features o ON o.customer_id = e.customer_id AND o.feature_timestamp = e.snapshot_date::timestamptz
JOIN gold.engagement_features g ON g.customer_id = e.customer_id AND g.feature_timestamp = e.snapshot_date::timestamptz
JOIN gold.support_features s ON s.customer_id = e.customer_id AND s.feature_timestamp = e.snapshot_date::timestamptz
WHERE e.snapshot_date <= %(until)s
ORDER BY e.customer_id, e.snapshot_date
"""


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def extract(host: str, sql: str, until: str, data: Output[Dataset]) -> int:
    """Reads the training rows from PostgreSQL, as known on each snapshot date, up to `until`."""
    import os

    import pandas as pd
    import psycopg
    with psycopg.connect(host=host, port=5432, dbname="gift", user="gift", password=os.environ["PGPASSWORD"]) as conn:
        cur = conn.execute(sql, {"until": until})
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    for c in df.columns:  # PostgreSQL's exact numbers arrive as Decimal; the model wants plain floats
        if df[c].dtype == object and c not in ("customer_id", "country", "loyalty_tier"):
            df[c] = pd.to_numeric(df[c])
    df.to_parquet(data.path)
    data.metadata.update({"rows": len(df), "until": until})
    return len(df)


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def train(data: Input[Dataset], train_until: str, evaluate_until: str, model: Output[Model], metrics: Output[Metrics]):
    """XGBoost on the training weeks, stopping early on the evaluation weeks."""
    import json
    import os

    import pandas as pd
    import xgboost as xgb
    from sklearn.metrics import roc_auc_score
    df = pd.read_parquet(data.path)
    x = pd.get_dummies(df.drop(columns=["customer_id", "snapshot_date", "lapsed"]), columns=["country", "loyalty_tier"],
                       dtype=float).astype(float)
    tr = df["snapshot_date"] < train_until
    ev = (df["snapshot_date"] >= train_until) & (df["snapshot_date"] < evaluate_until)
    clf = xgb.XGBClassifier(n_estimators=500, max_depth=6, learning_rate=0.1, subsample=0.8,
                            early_stopping_rounds=20, eval_metric="auc", n_jobs=2, random_state=7)
    clf.fit(x[tr], df.loc[tr, "lapsed"], eval_set=[(x[ev], df.loc[ev, "lapsed"])], verbose=False)
    auc = roc_auc_score(df.loc[ev, "lapsed"], clf.predict_proba(x[ev])[:, 1])
    metrics.log_metric("evaluation_roc_auc", round(float(auc), 4))
    metrics.log_metric("trees", int(clf.best_iteration) + 1)
    os.makedirs(model.path, exist_ok=True)
    # A model server sends plain lists without names, and wants the model alone in its folder: names are dropped,
    # the model goes in serve/, and columns.json keeps the order beside it.
    booster = clf.get_booster()
    booster.feature_names = None
    booster.feature_types = None
    os.makedirs(os.path.join(model.path, "serve"), exist_ok=True)
    booster.save_model(os.path.join(model.path, "serve", "model.bst"))
    with open(os.path.join(model.path, "columns.json"), "w") as f:
        json.dump(list(x.columns), f)


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def evaluate(data: Input[Dataset], model: Input[Model], evaluate_until: str, metrics: Output[Metrics]) -> float:
    """The final exam: the test weeks, never seen in training."""
    import json
    import os

    import pandas as pd
    import xgboost as xgb
    from sklearn.metrics import precision_score, recall_score, roc_auc_score
    df = pd.read_parquet(data.path)
    test = df[df["snapshot_date"] >= evaluate_until]
    cols = json.load(open(os.path.join(model.path, "columns.json")))
    x = pd.get_dummies(test.drop(columns=["customer_id", "snapshot_date", "lapsed"]), columns=["country", "loyalty_tier"],
                       dtype=float).reindex(columns=cols, fill_value=0.0).astype(float)
    booster = xgb.Booster()
    booster.load_model(os.path.join(model.path, "serve", "model.bst"))
    p = booster.predict(xgb.DMatrix(x.values))
    y = test["lapsed"].astype(int)
    auc = float(roc_auc_score(y, p))
    metrics.log_metric("test_roc_auc", round(auc, 4))
    metrics.log_metric("precision", round(float(precision_score(y, p >= 0.5)), 4))
    metrics.log_metric("recall", round(float(recall_score(y, p >= 0.5)), 4))
    metrics.log_metric("test_rows", len(test))
    return auc


@dsl.pipeline(name="gift-lapse-risk-training", description="Extract from PostgreSQL, train and evaluate")
def lapse_pipeline(db_host: str = "gift-postgres", until: str = "2026-08-10", train_until: str = "2026-04-06",
                   evaluate_until: str = "2026-06-01"):
    rows = extract(host=db_host, sql=TRAINING_SQL, until=until).set_display_name("extract from PostgreSQL")
    kubernetes.use_secret_as_env(rows, secret_name="gift-postgres", secret_key_to_env={"password": "PGPASSWORD"})
    rows.set_memory_request("1G").set_memory_limit("3G")
    t = train(data=rows.outputs["data"], train_until=train_until, evaluate_until=evaluate_until)
    t.set_display_name("train XGBoost").set_cpu_limit("2").set_memory_request("1G").set_memory_limit("3G")
    e = evaluate(data=rows.outputs["data"], model=t.outputs["model"], evaluate_until=evaluate_until)
    e.set_display_name("evaluate on the test weeks").set_memory_request("1G").set_memory_limit("3G")


def wait_for(client: Client, run_id: str, timeout: int = 3600):
    """Waits for a run to finish, like client.wait_for_run_completion, but keeps waiting when the KFP API cannot be
    reached for a while. The run itself goes on inside the cluster: the live test of 28 November lost the KFP UI
    (it restarted under load) 20 minutes into a run, and the run finished anyway."""
    import time
    start, done_states = time.time(), {"SUCCEEDED", "FAILED", "SKIPPED", "CANCELED"}
    while time.time() - start < timeout:
        try:
            run = client.get_run(run_id)
            if run.state in done_states:
                return run
        except Exception as e:  # noqa: BLE001  the API is down for a while: say so and keep waiting
            print(f"KFP API not reachable ({type(e).__name__}); still waiting for run {run_id}")
        time.sleep(10)
    raise TimeoutError(f"run {run_id} did not finish within {timeout} s")


def main(a) -> int:
    out = Path(__file__).with_suffix(".yaml")
    compiler.Compiler().compile(lapse_pipeline, str(out))
    print("compiled", out.name)
    if not a.run:
        return 0
    client = Client(host=a.host)
    run = client.create_run_from_pipeline_package(str(out), arguments={}, run_name="gift-lapse-risk-training",
                                                  experiment_name="gift-lapse-risk", enable_caching=a.cache)
    print("run", run.run_id, f"- watch it at {a.host}/#/runs/details/{run.run_id}")
    if a.wait:
        done = wait_for(client, run.run_id)
        print("state:", done.state)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="http://127.0.0.1:8080", help="the KFP address (kubectl port-forward, Chapter 9)")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--cache", action="store_true", help="reuse unchanged steps from earlier runs")
    sys.exit(main(ap.parse_args()))
