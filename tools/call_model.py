"""Chapter 10: scores live customers with the model KServe is serving, and times each call.

    kubectl -n gift-serving port-forward svc/gift-lapse-risk-predictor 8082:80     # in another terminal
    python tools/call_model.py --customers 200

Reads this week's customers from PostgreSQL, builds each one's list of inputs in the order the registry records for
the champion, and sends them to the model one at a time, as a website would.
"""
import argparse
import json
import os
import time
import urllib.request

import pandas as pd
import psycopg
from model_registry import ModelRegistry

SQL = """
SELECT o.customer_id, p.country, p.loyalty_tier, p.email_opt_in, p.tenure_days,
  o.orders_30d, o.orders_90d, o.orders_lifetime, o.spend_90d_gbp, o.avg_order_value_90d_gbp,
  o.days_since_last_order, o.return_rate_180d, o.distinct_categories_90d,
  g.sessions_7d, g.sessions_30d, g.active_days_30d, g.product_views_30d, g.add_to_cart_30d, g.searches_30d,
  g.days_since_last_visit,
  s.tickets_90d, s.complaints_90d, s.open_tickets, s.avg_resolution_hours_90d, s.days_since_last_ticket
FROM gold.order_features o
JOIN gold.customer_profile_features p USING (customer_id, feature_timestamp)
JOIN gold.engagement_features g USING (customer_id, feature_timestamp)
JOIN gold.support_features s USING (customer_id, feature_timestamp)
WHERE o.feature_timestamp = (SELECT max(feature_timestamp) FROM gold.order_features)
  AND o.days_since_last_order <= 365
ORDER BY md5(o.customer_id) LIMIT %(n)s
"""

ap = argparse.ArgumentParser()
ap.add_argument("--customers", type=int, default=200)
ap.add_argument("--model", default="http://localhost:8082")
ap.add_argument("--registry", default="http://localhost:8081")
ap.add_argument("--db-host", default=os.environ.get("GIFT_PG_HOST", "localhost"))  # the toolbox: gift-postgres
ap.add_argument("--db-port", type=int, default=int(os.environ.get("GIFT_PG_PORT", "55432")))
a = ap.parse_args()

host, port = a.registry.rsplit(":", 1)
mr = ModelRegistry(server_address=host, port=int(port), author="call", is_secure=False)
champion = next(v for v in mr.get_model_versions("gift-lapse-risk") if v.custom_properties.get("stage") == "champion")
cols = json.loads(champion.custom_properties["columns"])
with psycopg.connect(host=a.db_host, port=a.db_port, dbname="gift", user="gift",
                     password=os.environ.get("GIFT_PG_PASSWORD", "gift-dev-only")) as conn:
    cur = conn.execute(SQL, {"n": a.customers})
    df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
for c in df.columns:  # PostgreSQL's exact numbers arrive as Decimal; the model wants plain floats
    if df[c].dtype == object and c not in ("customer_id", "country", "loyalty_tier"):
        df[c] = pd.to_numeric(df[c])
x = pd.get_dummies(df.drop(columns=["customer_id"]), columns=["country", "loyalty_tier"], dtype=float) \
    .reindex(columns=cols, fill_value=0.0).astype(float)
times, risks = [], []
for inst in x.to_numpy().tolist():
    body = json.dumps({"instances": [[None if v != v else v for v in inst]]}).encode()  # NaN (missing) as null
    req = urllib.request.Request(f"{a.model}/v1/models/gift-lapse-risk:predict", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    risks.append(json.load(urllib.request.urlopen(req))["predictions"][0])
    times.append((time.perf_counter() - t0) * 1000)
times.sort()
print(f"champion {champion.name}: {len(risks)} calls; latency median {times[len(times) // 2]:.1f} ms, "
      f"95th percentile {times[int(len(times) * 0.95)]:.1f} ms")
print(f"average risk {sum(risks) / len(risks):.3f}; {sum(r >= 0.7 for r in risks)} to call, "
      f"{sum(0.4 <= r < 0.7 for r in risks)} to email")
