"""Chapter 21: monitoring drift. Compares this week's customers with the training weeks, input by input, in SQL, and
raises an alert when an input has moved too far.

    python pipelines/drift_pipeline.py --run --wait              # this week, as it really is      (make drift)
    python pipelines/drift_pipeline.py --run --wait --broken     # this week, with web tracking broken
    python pipelines/drift_pipeline.py --schedule                # a weekly recurring run, created, then paused

The measures are the ones Vertex AI Model Monitoring uses (Book 2), so the numbers can be compared:
  - numbers: Jensen-Shannon divergence (base 2, so 0 means the same and 1 means nothing in common), over ten buckets
    of equal width across the training weeks' range, with one more bucket each side for values outside it;
  - categories: L-infinity distance, the largest change in any one category's share.
Every input's score goes to ml.drift_reports; if any is above the threshold (0.1, as in Book 2), one row goes to
ml.drift_alerts, naming the inputs. The alert is a row, not an email: whatever watches the table (a dashboard, a
small job that posts to chat) decides who hears about it.
"""
import argparse
import sys
from pathlib import Path

from kfp import Client, compiler, dsl, kubernetes
from kfp.dsl import Metrics, Output

sys.path.insert(0, str(Path(__file__).parent))
from lapse_pipeline import wait_for  # noqa: E402  waits for a run, even through a KFP API restart

BASE = "python:3.11-slim"
PACKAGES = ["psycopg[binary]==3.2.3"]

WEB = ["sessions_7d", "sessions_30d", "active_days_30d", "product_views_30d", "add_to_cart_30d", "searches_30d"]
NUMERIC = ["tenure_days", "orders_30d", "orders_90d", "orders_lifetime", "spend_90d_gbp", "avg_order_value_90d_gbp",
           "days_since_last_order", "return_rate_180d", "distinct_categories_90d", *WEB,
           "tickets_90d", "complaints_90d", "open_tickets", "avg_resolution_hours_90d"]
CATEGORICAL = ["country", "loyalty_tier", "email_opt_in"]


@dsl.component(base_image=BASE, packages_to_install=PACKAGES)
def compare(host: str, training_until: str, week: str, broken: bool, threshold: float, numeric: list,
            categorical: list, web: list, run_id: str, metrics: Output[Metrics]) -> str:
    """Scores every input, writes ml.drift_reports, and an ml.drift_alerts row if any input passed the threshold."""
    import os

    import psycopg
    with psycopg.connect(host=host, port=5432, dbname="gift", user="gift", password=os.environ["PGPASSWORD"]) as conn:
        target = conn.execute("SELECT COALESCE(%s::date, (SELECT max(feature_timestamp)::date "
                              "FROM gold.order_features))", (week or None,)).fetchone()[0]
        # One temporary table: the training weeks ("t") and this week ("w"), active customers only, as scored.
        # With broken=True, the six web inputs are zero this week, as if the site's tracking had stopped.
        # (Only this week's rows: the first live run zeroed the training weeks too, and saw no drift at all.)
        week_only = "CASE WHEN o.feature_timestamp < %(until)s::timestamptz THEN {c}::float8 ELSE 0 END AS {c}"
        cols = ", ".join(week_only.format(c=c) if broken and c in web else f"{c}::float8 AS {c}" for c in numeric)
        conn.execute(f"""CREATE TEMP TABLE rows AS
            SELECT CASE WHEN o.feature_timestamp < %(until)s::timestamptz THEN 't' ELSE 'w' END AS side,
                   p.country, p.loyalty_tier, p.email_opt_in::text AS email_opt_in, {cols}
            FROM gold.order_features o
            JOIN gold.customer_profile_features p USING (customer_id, feature_timestamp)
            JOIN gold.engagement_features g USING (customer_id, feature_timestamp)
            JOIN gold.support_features s USING (customer_id, feature_timestamp)
            WHERE o.days_since_last_order <= 365
              AND (o.feature_timestamp < %(until)s::timestamptz OR o.feature_timestamp = %(week)s::timestamptz)""",
                     {"until": training_until, "week": target})
        n_t, n_w = conn.execute("SELECT count(*) FILTER (WHERE side = 't'), count(*) FILTER (WHERE side = 'w') "
                                "FROM rows").fetchone()
        scores = []
        for c in numeric:
            # ten equal buckets over the training range; width_bucket puts values below it in 0 and above it in 11
            js = conn.execute(f"""
                WITH r AS (SELECT min({c}) lo, max({c}) hi FROM rows WHERE side = 't'),
                b AS (SELECT side, CASE WHEN {c} IS NULL THEN -1 ELSE width_bucket({c}, lo, hi + 1e-9, 10) END k
                      FROM rows, r),
                h AS (SELECT k, count(*) FILTER (WHERE side = 't')::float8 / %(nt)s p,
                                count(*) FILTER (WHERE side = 'w')::float8 / %(nw)s q FROM b GROUP BY k)
                SELECT sum(CASE WHEN p > 0 THEN 0.5 * p * ln(p / ((p + q) / 2)) ELSE 0 END
                         + CASE WHEN q > 0 THEN 0.5 * q * ln(q / ((p + q) / 2)) ELSE 0 END) / ln(2) FROM h""",
                              {"nt": n_t, "nw": n_w}).fetchone()[0]
            scores.append((c, "jensen_shannon", float(js)))
        for c in categorical:
            linf = conn.execute(f"""
                WITH h AS (SELECT {c} v, count(*) FILTER (WHERE side = 't')::float8 / %(nt)s p,
                                         count(*) FILTER (WHERE side = 'w')::float8 / %(nw)s q FROM rows GROUP BY {c})
                SELECT max(abs(p - q)) FROM h""", {"nt": n_t, "nw": n_w}).fetchone()[0]
            scores.append((c, "l_infinity", float(linf)))
        conn.execute("CREATE SCHEMA IF NOT EXISTS ml")
        conn.execute("""CREATE TABLE IF NOT EXISTS ml.drift_reports (
            checked_at timestamptz DEFAULT now(), pipeline_run text, score_week date, variant text, feature text,
            metric text, value double precision, threshold double precision, drifted boolean,
            training_rows bigint, week_rows bigint)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS ml.drift_alerts (
            raised_at timestamptz DEFAULT now(), pipeline_run text, score_week date, variant text,
            drifted_features text[], worst_feature text, worst_value double precision, threshold double precision,
            acknowledged_by text)""")
        variant = "broken_tracking" if broken else "as_is"
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO ml.drift_reports (pipeline_run, score_week, variant, feature, metric, value, "
                            "threshold, drifted, training_rows, week_rows) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            [(run_id, target, variant, f, m, v, threshold, v > threshold, n_t, n_w)
                             for f, m, v in scores])
        drifted = sorted([s for s in scores if s[2] > threshold], key=lambda s: -s[2])
        if drifted:
            conn.execute("INSERT INTO ml.drift_alerts (pipeline_run, score_week, variant, drifted_features, "
                         "worst_feature, worst_value, threshold) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                         (run_id, target, variant, [d[0] for d in drifted], drifted[0][0], drifted[0][2], threshold))
    print(f"week {target} ({variant}): {n_w} customers against {n_t} training rows")
    for f, m, v in sorted(scores, key=lambda s: -s[2]):
        print(f"  {'DRIFT' if v > threshold else '     '} {f:<26} {v:.3f}  {m}")
        metrics.log_metric(f, round(v, 4))
    summary = (f"ALERT: {len(drifted)} inputs above {threshold}: " + ", ".join(d[0] for d in drifted)) if drifted \
        else f"no input above {threshold}"
    print(summary)
    return summary


@dsl.pipeline(name="gift-weekly-drift", description="This week's inputs against the training weeks, in SQL")
def drift_pipeline(db_host: str = "gift-postgres", training_until: str = "2026-04-06", week: str = "",
                   broken: bool = False, threshold: float = 0.1):
    c = compare(host=db_host, training_until=training_until, week=week, broken=broken, threshold=threshold,
                numeric=NUMERIC, categorical=CATEGORICAL, web=WEB, run_id=dsl.PIPELINE_JOB_ID_PLACEHOLDER)
    c.set_display_name("compare with the training weeks").set_caching_options(False)
    c.set_memory_request("256M").set_memory_limit("1G")
    kubernetes.use_secret_as_env(c, secret_name="gift-postgres", secret_key_to_env={"password": "PGPASSWORD"})


def main(a) -> int:
    out = Path(__file__).with_suffix(".yaml")
    compiler.Compiler().compile(drift_pipeline, str(out))
    print("compiled", out.name)
    if not (a.run or a.schedule):
        return 0
    client = Client(host=a.host)
    if a.schedule:
        exp = client.create_experiment("gift-lapse-risk")
        job = client.create_recurring_run(exp.experiment_id, job_name="gift-weekly-drift",
                                          pipeline_package_path=str(out),
                                          cron_expression=a.cron, max_concurrency=1, enable_caching=False)
        print(f"recurring run {job.recurring_run_id}: cron '{a.cron}' (seconds first; UTC)")
        client.disable_recurring_run(job.recurring_run_id)
        state = client.get_recurring_run(job.recurring_run_id).status
        print(f"paused: status {state}; resume it in the KFP UI (Recurring Runs) or with enable_recurring_run()")
        return 0
    run = client.create_run_from_pipeline_package(
        str(out), run_name="gift-weekly-drift" + ("-broken" if a.broken else ""), experiment_name="gift-lapse-risk",
        arguments={"broken": a.broken, "week": a.week}, enable_caching=False)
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
        rows = conn.execute("""SELECT score_week, variant, feature, metric, value, drifted, week_rows, training_rows
            FROM ml.drift_reports WHERE pipeline_run = %s ORDER BY value DESC""", (run_id,)).fetchall()
        alert = conn.execute("""SELECT raised_at, drifted_features, worst_feature, worst_value FROM ml.drift_alerts
            WHERE pipeline_run = %s""", (run_id,)).fetchone()
    week, variant, *_, n_w, n_t = rows[0]
    print(f"ml.drift_reports, week {week} ({variant}): {n_w} customers against {n_t} training rows")
    for _, _, feature, metric, value, drifted, *_ in rows:
        print(f"  {'DRIFT' if drifted else '     '} {feature:<26} {value:.3f}  {metric}")
    if alert:
        print(f"ml.drift_alerts: raised {alert[0]:%Y-%m-%d %H:%M} UTC, {len(alert[1])} inputs, worst {alert[2]} "
              f"{alert[3]:.3f}")
    else:
        print("ml.drift_alerts: no alert")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="http://127.0.0.1:8080")
    ap.add_argument("--week", default="", help="a feature week (YYYY-MM-DD); empty means the newest week")
    ap.add_argument("--broken", action="store_true", help="zero the six web inputs, as if tracking had broken")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--schedule", action="store_true", help="create the weekly recurring run, then pause it")
    ap.add_argument("--cron", default="0 0 6 * * 1", help="KFP cron, seconds first: 06:00 UTC every Monday")
    sys.exit(main(ap.parse_args()))
