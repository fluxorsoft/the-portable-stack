"""Chapters 11 to 13 and 15: the full lapse-risk pipeline: contract, extract, train, evaluate, gate, register.

    python pipelines/training_pipeline.py --run --wait [--margin 0.005] [--max-depth 6 --learning-rate 0.1]
    python pipelines/training_pipeline.py --run --wait --until latest   # the newest complete week, not a fixed date
    python pipelines/training_pipeline.py --schedule      # Chapter 22: weekly retraining (until=latest), paused

Six steps, all on your own cluster, after a small first one that settles the dates:
  0. resolve the dates: until="latest" becomes the newest complete week in gold (a date stays as it is);
  1. check the data contract in PostgreSQL, for the weeks up to that date, and stop if it is broken;
  2. to 4. extract, train and evaluate, as in Chapter 10 (with the settings as parameters);
  5. the gate: compare with the champion in the Kubeflow Model Registry, and refuse a worse model;
  6. register the new version in the registry (only if the gate passed), with its scores and where its files are.
The registry has no "aliases" like a cloud registry. A version's stage is a property on it: "candidate" when the
pipeline registers it, "champion" only when a person promotes it (deploy/promote.py, Chapter 16).

Caching (Chapter 12, --cache): the steps that ask the world a question are never cached, because the same inputs can
get a different answer tomorrow: the dates and the contract (gold changes), the gate (the champion changes) and the
registration (a cached one would report a version number without registering anything).
"""

import argparse
import sys
from pathlib import Path

from kfp import Client, compiler, dsl, kubernetes
from kfp.dsl import Dataset, Input, Metrics, Model, Output

sys.path.insert(0, str(Path(__file__).parent))
from lapse_pipeline import TRAINING_SQL, extract, wait_for  # noqa: E402  the same SQL and step as Chapter 10

PACKAGES = ["pandas==2.2.3", "pyarrow==18.1.0", "xgboost==2.1.4", "scikit-learn==1.6.1", "psycopg[binary]==3.2.3"]
REGISTRY = ["model-registry==0.3.18"]
BASE = "python:3.11-slim"
MODEL_NAME = "gift-lapse-risk"
REGISTRY_HOST = "http://model-registry-service.kubeflow.svc.cluster.local"


def with_password(task):
    kubernetes.use_secret_as_env(task, secret_name="gift-postgres", secret_key_to_env={"password": "PGPASSWORD"})
    return task


@dsl.component(base_image=BASE, packages_to_install=["psycopg[binary]==3.2.3"])
def resolve_dates(host: str, until: str) -> str:
    """The last snapshot date to train on. "latest" means the newest complete week: the newest snapshot in
    gold.lapse_entities, which only holds weeks whose 90-day label window has closed. A date is checked and kept."""
    import datetime as dt
    import os

    import psycopg
    if until != "latest":
        return dt.date.fromisoformat(until).isoformat()  # a typo fails here, before any work
    with psycopg.connect(host=host, port=5432, dbname="gift", user="gift", password=os.environ["PGPASSWORD"]) as conn:
        newest = conn.execute("SELECT max(snapshot_date) FROM gold.lapse_entities").fetchone()[0]
    if newest is None:
        raise RuntimeError("until=latest: gold.lapse_entities has no complete week")
    print(f"until=latest: the newest complete week in gold.lapse_entities is {newest}")
    return newest.isoformat()


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def check_contract(host: str, until: str) -> str:
    """Stops the run if the gold tables break their contract: too few rows, missing ids, an odd lapse rate, gaps.
    Every check reads the training rows only: the weeks up to `until`, the rows the extract will read."""
    import os

    import psycopg
    with psycopg.connect(host=host, port=5432, dbname="gift", user="gift", password=os.environ["PGPASSWORD"]) as conn:
        rows, newest, rate, missing = conn.execute(
            "SELECT count(*), max(snapshot_date), avg(lapsed), count(*) FILTER (WHERE customer_id IS NULL) "
            "FROM gold.lapse_entities WHERE snapshot_date <= %(until)s", {"until": until}).fetchone()
        # a training row with no order_features row at all counts as empty too (LEFT JOIN): a broken join is a gap
        gap = conn.execute(
            "SELECT avg((o.days_since_last_order IS NULL)::int) FROM gold.lapse_entities e "
            "LEFT JOIN gold.order_features o ON o.customer_id = e.customer_id "
            "AND o.feature_timestamp = e.snapshot_date::timestamptz WHERE e.snapshot_date <= %(until)s",
            {"until": until}).fetchone()[0]
    rate, gap = float(rate or 0), float(gap or 0)
    problems = []
    if rows < 100_000:
        problems.append(f"only {rows} training rows (expected at least 100000)")
    if missing:
        problems.append(f"{missing} rows without a customer_id")
    if not 0.05 <= rate <= 0.60:
        problems.append(f"lapse rate {rate:.3f} is outside 0.05 to 0.60")
    if gap > 0.30:
        problems.append(f"days_since_last_order is empty in {gap:.1%} of the training rows (limit 30%)")
    if problems:
        raise RuntimeError("DATA CONTRACT BROKEN: " + "; ".join(problems))
    summary = f"{rows} rows up to {newest}, lapse rate {rate:.3f}, days_since_last_order empty in {gap:.1%}"
    print(summary)
    return summary


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def train(data: Input[Dataset], train_until: str, evaluate_until: str, max_depth: int, learning_rate: float,
          model: Output[Model], metrics: Output[Metrics]):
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
    clf = xgb.XGBClassifier(n_estimators=500, max_depth=max_depth, learning_rate=learning_rate, subsample=0.8,
                            early_stopping_rounds=20, eval_metric="auc", n_jobs=2, random_state=7)
    clf.fit(x[tr], df.loc[tr, "lapsed"], eval_set=[(x[ev], df.loc[ev, "lapsed"])], verbose=False)
    auc = roc_auc_score(df.loc[ev, "lapsed"], clf.predict_proba(x[ev])[:, 1])
    for k, v in (("evaluation_roc_auc", round(float(auc), 4)), ("trees", int(clf.best_iteration) + 1),
                 ("max_depth", max_depth), ("learning_rate", learning_rate)):
        metrics.log_metric(k, v)
    os.makedirs(model.path, exist_ok=True)
    # A model server sends each customer as a plain list of numbers, without names, so the saved model must not
    # expect names: they are dropped here, and columns.json keeps the order instead.
    booster = clf.get_booster()
    booster.feature_names = None
    booster.feature_types = None
    # a model server wants the model alone in its folder, so it goes in serve/ and columns.json stays beside it
    os.makedirs(os.path.join(model.path, "serve"), exist_ok=True)
    booster.save_model(os.path.join(model.path, "serve", "model.bst"))
    with open(os.path.join(model.path, "columns.json"), "w") as f:
        json.dump(list(x.columns), f)


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def evaluate(data: Input[Dataset], model: Input[Model], evaluate_until: str, metrics: Output[Metrics]) -> float:
    """The final exam on the test weeks, overall and for each loyalty tier."""
    import json
    import os

    import pandas as pd
    import xgboost as xgb
    from sklearn.metrics import precision_score, recall_score, roc_auc_score
    df = pd.read_parquet(data.path)
    test = df[df["snapshot_date"] >= evaluate_until].reset_index(drop=True)
    cols = json.load(open(os.path.join(model.path, "columns.json")))
    x = pd.get_dummies(test.drop(columns=["customer_id", "snapshot_date", "lapsed"]), columns=["country", "loyalty_tier"],
                       dtype=float).reindex(columns=cols, fill_value=0.0).astype(float)
    booster = xgb.Booster()
    booster.load_model(os.path.join(model.path, "serve", "model.bst"))
    p = booster.predict(xgb.DMatrix(x.values))  # plain lists, exactly as a model server will send them
    y = test["lapsed"].astype(int)
    auc = float(roc_auc_score(y, p))
    for k, v in (("test_roc_auc", round(auc, 4)), ("precision", round(float(precision_score(y, p >= 0.5)), 4)),
                 ("recall", round(float(recall_score(y, p >= 0.5)), 4)), ("test_rows", len(test))):
        metrics.log_metric(k, v)
    for tier, part in test.groupby("loyalty_tier"):
        metrics.log_metric(f"test_roc_auc_{tier}", round(float(roc_auc_score(part["lapsed"].astype(int), p[part.index])), 4))
    return auc


@dsl.component(base_image=BASE, packages_to_install=REGISTRY)
def gate(registry: str, model_name: str, candidate_auc: float, min_auc: float, margin: float) -> str:
    """Passes only if the candidate clears the floor and is not worse than the champion by more than `margin`."""
    from model_registry import ModelRegistry
    if candidate_auc < min_auc:
        print(f"GATE FAILED: test AUC {candidate_auc:.4f} is below the floor {min_auc}")
        return "fail"
    mr = ModelRegistry(server_address=registry, port=8080, author="gift-pipelines", is_secure=False)
    champion = None
    if mr.get_registered_model(model_name) is not None:
        champion = next((v for v in mr.get_model_versions(model_name)
                         if v.custom_properties.get("stage") == "champion"), None)
    if champion is None:
        print(f"GATE PASSED: AUC {candidate_auc:.4f}, no champion yet")
        return "pass"
    champ_auc = float(champion.custom_properties["test_roc_auc"])
    if candidate_auc + margin < champ_auc:
        print(f"GATE FAILED: AUC {candidate_auc:.4f} is worse than champion {champion.name}'s {champ_auc:.4f}")
        return "fail"
    print(f"GATE PASSED: AUC {candidate_auc:.4f}, champion {champion.name} {champ_auc:.4f}")
    return "pass"


@dsl.component(base_image=BASE, packages_to_install=REGISTRY)
def register(registry: str, model_name: str, candidate_auc: float, model: Input[Model], run_id: str) -> str:
    """Adds a new version to the Kubeflow Model Registry, with stage "candidate", its score, where its files are, and
    the order of its inputs (so anyone calling the served model can build a customer's list without the files)."""
    import os

    from model_registry import ModelRegistry
    columns = open(os.path.join(model.path, "columns.json")).read()
    mr = ModelRegistry(server_address=registry, port=8080, author="gift-pipelines", is_secure=False)
    existing = list(mr.get_model_versions(model_name)) if mr.get_registered_model(model_name) else []
    version = f"v{len(existing) + 1}"
    mr.register_model(model_name, model.uri, version=version, model_format_name="xgboost", model_format_version="2",
                      description=f"test AUC {candidate_auc:.4f}; pipeline run {run_id}",
                      metadata={"stage": "candidate", "test_roc_auc": f"{candidate_auc:.4f}", "pipeline_run": run_id,
                                "columns": columns})
    print(f"registered {model_name} {version}: {model.uri}")
    return version


@dsl.pipeline(name="gift-lapse-risk-full", description="Contract, extract, train, evaluate, gate, register")
def training_pipeline(db_host: str = "gift-postgres", registry: str = REGISTRY_HOST, until: str = "2026-08-10",
                      train_until: str = "2026-04-06", evaluate_until: str = "2026-06-01", max_depth: int = 6,
                      learning_rate: float = 0.1, min_auc: float = 0.85, margin: float = 0.005):
    d = with_password(resolve_dates(host=db_host, until=until)).set_display_name("resolve the dates")
    d.set_caching_options(False)  # "latest" names a different week as new weeks arrive
    c = with_password(check_contract(host=db_host, until=d.output)).set_display_name("check the data contract")
    c.set_caching_options(False)  # the contract is about gold as it is now, not as it was at the cached run
    rows = with_password(extract(host=db_host, sql=TRAINING_SQL, until=d.output)).after(c)
    rows.set_display_name("extract from PostgreSQL").set_memory_request("1G").set_memory_limit("3G")
    t = train(data=rows.outputs["data"], train_until=train_until, evaluate_until=evaluate_until,
              max_depth=max_depth, learning_rate=learning_rate)
    t.set_display_name("train XGBoost").set_cpu_limit("2").set_memory_request("1G").set_memory_limit("3G")
    e = evaluate(data=rows.outputs["data"], model=t.outputs["model"], evaluate_until=evaluate_until)
    e.set_display_name("evaluate on the test weeks").set_memory_request("1G").set_memory_limit("3G")
    g = gate(registry=registry, model_name="gift-lapse-risk", candidate_auc=e.outputs["Output"], min_auc=min_auc,
             margin=margin).set_display_name("compare with the champion")
    g.set_caching_options(False)  # the champion may have changed since a cached run
    with dsl.If(g.output == "pass", name="only-if-the-gate-passed"):
        r = register(registry=registry, model_name="gift-lapse-risk", candidate_auc=e.outputs["Output"],
                     model=t.outputs["model"], run_id=dsl.PIPELINE_JOB_ID_PLACEHOLDER).set_display_name("register")
        r.set_caching_options(False)  # a cached registration would register nothing


def main(a) -> int:
    out = Path(__file__).with_suffix(".yaml")
    compiler.Compiler().compile(training_pipeline, str(out))
    print("compiled", out.name)
    if not (a.run or a.schedule):
        return 0
    client = Client(host=a.host)
    if a.schedule:
        # Chapter 22: retrain every week on the newest data. A recurring run is created enabled, so it is paused at
        # once: a person turns it on when the team is ready to review a candidate every week. Each run ends at the
        # gate; nothing it trains is promoted without a person (deploy/review.py, then deploy/promote.py).
        # "The newest data" is until=latest: each run resolves it to the newest complete week when it starts.
        exp = client.create_experiment("gift-lapse-risk")
        job = client.create_recurring_run(
            exp.experiment_id, job_name="gift-lapse-risk-weekly-retrain", pipeline_package_path=str(out),
            cron_expression=a.cron, max_concurrency=1, enable_caching=False,
            params={"until": a.until or "latest", "margin": a.margin, "max_depth": a.max_depth,
                    "learning_rate": a.learning_rate})
        print(f"recurring run {job.recurring_run_id}: cron '{a.cron}' (seconds first; UTC)")
        client.disable_recurring_run(job.recurring_run_id)
        print(f"paused: status {client.get_recurring_run(job.recurring_run_id).status}")
        return 0
    # --cache passes enable_caching=None, not True: True would overwrite every top-level step's own setting, and the
    # dates, the contract and the gate would be cached too (the live test of 28 November found that). None keeps the
    # compiled settings: caching on, except where a step says set_caching_options(False).
    run = client.create_run_from_pipeline_package(
        str(out), run_name="gift-lapse-risk-full", experiment_name="gift-lapse-risk",
        enable_caching=None if a.cache else False,
        arguments={"margin": a.margin, "max_depth": a.max_depth, "learning_rate": a.learning_rate,
                   **({"until": a.until} if a.until else {})})
    print("run", run.run_id)
    if a.wait:
        done = wait_for(client, run.run_id)  # keeps waiting if the KFP API restarts
        print("state:", done.state)
        if done.state != "SUCCEEDED":  # so make train (and CI) stops here, not at the next step
            return 1
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="http://127.0.0.1:8080")
    ap.add_argument("--max-depth", type=int, default=6)
    ap.add_argument("--learning-rate", type=float, default=0.1)
    ap.add_argument("--margin", type=float, default=0.005)
    ap.add_argument("--until", help='the last snapshot date, or "latest" (default: the pipeline\'s 2026-08-10; '
                    "with --schedule: latest)")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--cache", action="store_true")
    ap.add_argument("--schedule", action="store_true", help="create the weekly recurring run, then pause it")
    ap.add_argument("--cron", default="0 0 5 * * 1", help="KFP cron, seconds first: 05:00 UTC every Monday")
    sys.exit(main(ap.parse_args()))
