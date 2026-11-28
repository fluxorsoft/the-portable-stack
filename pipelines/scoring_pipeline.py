"""Chapter 17: batch scoring. Every customer active this week, scored by the champion, and the weekly list written to
PostgreSQL for the retention team.

    python pipelines/scoring_pipeline.py --run --wait          (make score)

Two steps:
  1. ask the Kubeflow Model Registry which version is the champion, and where its files are;
  2. read that model file and this week's features from PostgreSQL, score every customer, and write
     ml.weekly_at_risk: "call" at a risk of 0.7 or more, "email" from 0.4 to 0.7, with the model version and this
     run's id on every row. A rerun for the same week replaces that week's rows, so it never doubles the list.

Why not a KFP importer for the model file, so the run's lineage would show it as an input? In KFP 2.18 an importer
cannot take its address from another step's output ("parent DAG does not have input parameter"), and inside a
nested pipeline the next step cannot find it ("cannot find producer task importer_14"). Both were tried live. So the
scoring step reads the file itself, through the KFP UI's artifact download inside the cluster, and records which
model it used on its output (the list's metadata) and on every row it writes.
"""
import argparse
import sys
from pathlib import Path
from typing import NamedTuple

from kfp import Client, compiler, dsl, kubernetes
from kfp.dsl import Dataset, Metrics, Output

sys.path.insert(0, str(Path(__file__).parent))
from lapse_pipeline import wait_for  # noqa: E402  waits for a run, even through a KFP API restart

PACKAGES = ["pandas==2.2.3", "pyarrow==18.1.0", "xgboost==2.1.4", "scikit-learn==1.6.1", "psycopg[binary]==3.2.3"]
REGISTRY = ["model-registry==0.3.18"]
BASE = "python:3.11-slim"
REGISTRY_HOST = "http://model-registry-service.kubeflow.svc.cluster.local"
KFP_UI = "http://ml-pipeline-ui.kubeflow.svc.cluster.local"

WEEK_SQL = """
SELECT o.customer_id, o.feature_timestamp::date AS score_week, p.country, p.loyalty_tier, p.email_opt_in,
  p.tenure_days, o.orders_30d, o.orders_90d, o.orders_lifetime, o.spend_90d_gbp, o.avg_order_value_90d_gbp,
  o.days_since_last_order, o.return_rate_180d, o.distinct_categories_90d,
  g.sessions_7d, g.sessions_30d, g.active_days_30d, g.product_views_30d, g.add_to_cart_30d, g.searches_30d,
  g.days_since_last_visit,
  s.tickets_90d, s.complaints_90d, s.open_tickets, s.avg_resolution_hours_90d, s.days_since_last_ticket
FROM gold.order_features o
JOIN gold.customer_profile_features p USING (customer_id, feature_timestamp)
JOIN gold.engagement_features g USING (customer_id, feature_timestamp)
JOIN gold.support_features s USING (customer_id, feature_timestamp)
WHERE o.feature_timestamp = COALESCE(%(week)s::timestamptz, (SELECT max(feature_timestamp) FROM gold.order_features))
  AND o.days_since_last_order <= 365
"""


@dsl.component(base_image=BASE, packages_to_install=REGISTRY)
def find_champion(registry: str, model_name: str) -> NamedTuple("Champion", [("version", str), ("uri", str),
                                                                             ("columns", str)]):
    """The champion's version, the place of its files, and the order of its inputs, from the registry."""
    from collections import namedtuple

    from model_registry import ModelRegistry
    mr = ModelRegistry(server_address=registry, port=8080, author="gift-scoring", is_secure=False)
    champ = next((v for v in mr.get_model_versions(model_name) if v.custom_properties.get("stage") == "champion"),
                 None)
    if champ is None:
        raise RuntimeError("no champion in the registry: nothing approved to score with")
    uri = mr.get_model_artifact(model_name, champ.name).uri
    print(f"champion {model_name} {champ.name}: {uri}")
    return namedtuple("Champion", ["version", "uri", "columns"])(champ.name, uri, champ.custom_properties["columns"])


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def score(host: str, sql: str, week: str, kfp_ui: str, model_uri: str, model_version: str, columns: str, run_id: str,
          call_from: float, email_from: float, metrics: Output[Metrics], weekly_list: Output[Dataset]) -> str:
    """Scores every active customer of the week and writes the list. Returns a one-line summary."""
    import json
    import os
    import urllib.parse
    import urllib.request

    import pandas as pd
    import psycopg
    import xgboost as xgb
    cols = json.loads(columns)
    with psycopg.connect(host=host, port=5432, dbname="gift", user="gift", password=os.environ["PGPASSWORD"]) as conn:
        cur = conn.execute(sql, {"week": week or None})
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        for c in df.columns:  # PostgreSQL's exact numbers arrive as Decimal; the model wants plain floats
            if df[c].dtype == object and c not in ("customer_id", "country", "loyalty_tier", "score_week"):
                df[c] = pd.to_numeric(df[c])
        x = pd.get_dummies(df.drop(columns=["customer_id", "score_week"]), columns=["country", "loyalty_tier"],
                           dtype=float).reindex(columns=cols, fill_value=0.0).astype(float)
        bucket, key = model_uri.split("://", 1)[1].split("/", 1)
        q = urllib.parse.urlencode({"source": "minio", "namespace": "kubeflow", "bucket": bucket,
                                    "key": key.rstrip("/") + "/serve/model.bst"})
        booster = xgb.Booster()
        booster.load_model(bytearray(urllib.request.urlopen(f"{kfp_ui}/artifacts/get?{q}", timeout=120).read()))
        df["risk"] = booster.predict(xgb.DMatrix(x.values))
        df["action"] = pd.cut(df["risk"], [-1, email_from, call_from, 2], right=False, labels=["none", "email", "call"])
        week_of = df["score_week"].iloc[0]
        listed = df[df["action"] != "none"]
        conn.execute("CREATE SCHEMA IF NOT EXISTS ml")
        conn.execute("""CREATE TABLE IF NOT EXISTS ml.weekly_at_risk (
            score_week date, customer_id text, risk double precision, action text, model_version text,
            pipeline_run text, scored_at timestamptz DEFAULT now(), PRIMARY KEY (score_week, customer_id))""")
        conn.execute("DELETE FROM ml.weekly_at_risk WHERE score_week = %s", (week_of,))
        with conn.cursor().copy("COPY ml.weekly_at_risk (score_week, customer_id, risk, action, model_version, "
                                "pipeline_run) FROM STDIN") as cp:
            for r in listed.itertuples():
                cp.write_row((r.score_week, r.customer_id, float(r.risk), str(r.action), model_version, run_id))
    listed[["customer_id", "risk", "action"]].to_csv(weekly_list.path, index=False)
    weekly_list.metadata.update({"score_week": str(week_of), "model_version": model_version, "model_uri": model_uri,
                                 "rows": len(listed), "table": "ml.weekly_at_risk"})
    calls, emails = (df["action"] == "call").sum(), (df["action"] == "email").sum()
    for k, v in (("customers_scored", len(df)), ("call", int(calls)), ("email", int(emails)),
                 ("average_risk", round(float(df["risk"].mean()), 4))):
        metrics.log_metric(k, v)
    summary = (f"week {week_of}: {len(df)} customers scored by {model_version}; call {calls} (average risk "
               f"{df.loc[df.action == 'call', 'risk'].mean():.3f}), email {emails} (average risk "
               f"{df.loc[df.action == 'email', 'risk'].mean():.3f}); {len(listed)} rows in ml.weekly_at_risk")
    print(summary)
    return summary


@dsl.pipeline(name="gift-weekly-at-risk", description="Score this week's customers with the champion")
def scoring_pipeline(db_host: str = "gift-postgres", registry: str = REGISTRY_HOST, week: str = "",
                     call_from: float = 0.7, email_from: float = 0.4):
    champ = find_champion(registry=registry, model_name="gift-lapse-risk").set_display_name("find the champion")
    champ.set_caching_options(False)  # the champion can change between runs: always ask the registry again
    s = score(host=db_host, sql=WEEK_SQL, week=week, kfp_ui=KFP_UI, model_uri=champ.outputs["uri"],
              model_version=champ.outputs["version"], columns=champ.outputs["columns"],
              run_id=dsl.PIPELINE_JOB_ID_PLACEHOLDER, call_from=call_from, email_from=email_from)
    s.set_display_name("score and write the list").set_memory_request("1G").set_memory_limit("2G")
    s.set_caching_options(False)
    kubernetes.use_secret_as_env(s, secret_name="gift-postgres", secret_key_to_env={"password": "PGPASSWORD"})


def main(a) -> int:
    out = Path(__file__).with_suffix(".yaml")
    compiler.Compiler().compile(scoring_pipeline, str(out))
    print("compiled", out.name)
    if not a.run:
        return 0
    client = Client(host=a.host)
    run = client.create_run_from_pipeline_package(str(out), run_name="gift-weekly-at-risk",
                                                  experiment_name="gift-lapse-risk", arguments={"week": a.week})
    print("run", run.run_id)
    if a.wait:
        done = wait_for(client, run.run_id)  # keeps waiting if the KFP API restarts
        print("state:", done.state)
        if done.state != "SUCCEEDED":
            return 1
        report(run.run_id)
    return 0


def report(run_id: str) -> None:
    """What the run wrote, read back from PostgreSQL (from your laptop, not from the cluster)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools.stack import connect
    with connect() as conn:
        rows = conn.execute("""SELECT score_week, model_version, action, count(*), round(avg(risk)::numeric, 3)
            FROM ml.weekly_at_risk WHERE pipeline_run = %s GROUP BY 1, 2, 3 ORDER BY 3""", (run_id,)).fetchall()
    for week, version, action, n, risk in rows:
        print(f"ml.weekly_at_risk, week {week}, scored by {version}: {action} {n} (average risk {risk})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="http://127.0.0.1:8080")
    ap.add_argument("--week", default="", help="a feature week (YYYY-MM-DD); empty means the newest week")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    sys.exit(main(ap.parse_args()))
