"""Fake bronze data for the feature-tables tutorial: a UK online gift retailer, two years of history.

    python data/generate.py                 # writes data/out/*.parquet (git-ignored)
    python data/generate.py --customers 1000   # a smaller set for a quick try

Four bronze tables, each shaped like the tool that would load it (see the README):

  cdc_customers        Datastream, append-only: one row per change to the customers table in Cloud SQL
  events_web           a Pub/Sub BigQuery subscription: one row per message, the payload as JSON
  kafka_orders         Kafka Connect's BigQuery sink: one row per record, with topic, partition and offset
  api_support_tickets  dlt loading a helpdesk API: one row per ticket version per load

The data is invented (no real people: customers are IDs only) but behaves like real data where it matters for ML:
customers who are about to stop buying visit less, contact support more and opt out of email first. Delivery is
messy on purpose: about 1% of changes arrive twice, some arrive late, and orders come back as returns.
"""

from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timedelta, UTC
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

START, END = datetime(2024, 11, 1, tzinfo=UTC), datetime(2026, 11, 15, tzinfo=UTC)
COUNTRIES = (["United Kingdom"] * 80 + ["Ireland"] * 5 + ["Germany"] * 4 + ["France"] * 4 + ["Netherlands"] * 3
             + ["Spain"] * 2 + ["Belgium"] * 2)
CATEGORIES = {  # category: (share, price range in GBP)
    "home_decor": (0.30, (4, 45)), "kitchen": (0.20, (3, 35)), "stationery": (0.15, (1, 12)),
    "toys": (0.10, (3, 25)), "seasonal": (0.15, (2, 30)), "garden": (0.10, (5, 60)),
}
TICKET_TYPES = ["delivery_late", "item_damaged", "refund_request", "account", "product_question"]
OUT = Path(__file__).resolve().parent / "out"


def ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def season(t: datetime) -> float:
    """Gift retail: November and December sell about twice as much."""
    return {11: 1.8, 12: 2.2, 1: 0.7, 2: 0.8}.get(t.month, 1.0)


def main(n_customers: int, seed: int) -> None:
    rng = np.random.default_rng(seed)
    OUT.mkdir(exist_ok=True)
    days = (END - START).days
    cats, shares = list(CATEGORIES), np.array([v[0] for v in CATEGORIES.values()])

    cdc, events, orders, tickets = [], [], [], []
    offset = {p: 0 for p in range(6)}
    ids = {"order": 0, "ticket": 0}                 # sequential IDs: random ones collide at this volume

    def cdc_row(c, t, change_type, deleted=False):
        late = rng.random() < 0.03
        ingested = t + timedelta(seconds=int(rng.integers(5, 120))) + (
            timedelta(hours=int(rng.integers(2, 48))) if late else timedelta())
        row = {"customer_id": c["id"], "country": c["country"], "loyalty_tier": c["tier"],
               "email_opt_in": c["opt_in"], "signup_date": c["signup"].date(),
               "datastream_metadata": {"uuid": str(uuid.UUID(int=int(rng.integers(0, 2**63)) << 64
                                                            | int(rng.integers(0, 2**63)))),
                                       "source_timestamp": ms(t), "change_type": change_type,
                                       "is_deleted": deleted},
               "ingested_at": ingested}
        cdc.append(row)
        if rng.random() < 0.01:                          # delivered twice (at least once)
            cdc.append({**row, "ingested_at": ingested + timedelta(minutes=int(rng.integers(1, 30)))})

    for i in range(n_customers):
        signup = START + timedelta(days=float(rng.beta(1.2, 1.6) * days * 0.92), seconds=int(rng.integers(0, 86400)))
        c = {"id": f"C{100000 + i}", "country": COUNTRIES[int(rng.integers(len(COUNTRIES)))], "tier": "bronze",
             "opt_in": bool(rng.random() < 0.7), "signup": signup}
        cdc_row(c, signup, "INSERT")
        rate = float(rng.gamma(2.0, 0.9))                # orders a month while active
        visits = rate * float(rng.uniform(1.2, 2.5))       # sessions a month while active
        # about 45% stop buying at some point in the window; the rest stay active to the end
        lapse = signup + timedelta(days=float(rng.exponential(330))) if rng.random() < 0.6 else None
        if lapse and lapse >= END:
            lapse = None
        closed = lapse + timedelta(days=float(rng.uniform(30, 200))) if lapse and rng.random() < 0.25 else None
        if closed and closed >= END:
            closed = None
        spend, n_orders, opted_out_before = 0.0, 0, False
        t = signup
        while t < (closed or END):
            month = t.replace(day=1)
            nxt = (month + timedelta(days=32)).replace(day=1)
            span_end = min(nxt, closed or END)
            span = (span_end - t).total_seconds() / 86400
            fading = lapse is not None and t >= lapse - timedelta(days=60)
            after = lapse is not None and t >= lapse
            o_rate = rate * season(t) * (0.04 if after else 0.55 if fading else 1.0)
            v_rate = visits * (0.08 if after else 0.45 if fading else 1.0)
            # sessions and their events (Pub/Sub)
            for _ in range(int(rng.poisson(v_rate * span / 30))):
                s_time = t + timedelta(seconds=float(rng.uniform(0, span * 86400)))
                session = f"S{rng.integers(10**11, 10**12)}"
                n_ev = int(rng.integers(2, 8))
                for k in range(n_ev):
                    e_time = s_time + timedelta(seconds=int(k * rng.integers(10, 120)))
                    kind = "page_view" if k == 0 else rng.choice(
                        ["product_view", "product_view", "search", "add_to_cart", "page_view"])
                    data = {"customer_id": c["id"], "session_id": session, "event_type": str(kind),
                            "event_time": e_time.isoformat(timespec="seconds"),
                            "product_category": str(rng.choice(cats, p=shares)) if kind != "search" else None}
                    publish = e_time + timedelta(seconds=int(rng.integers(0, 4)))
                    row = {"subscription_name": "projects/example/subscriptions/web-events-bq",
                           "message_id": str(rng.integers(10**15, 10**16)), "publish_time": publish,
                           "data": json.dumps(data), "attributes": json.dumps({"source": "web"})}
                    events.append(row)
                    if rng.random() < 0.005:
                        events.append(row)                # redelivered
            # orders (Kafka)
            for _ in range(int(rng.poisson(o_rate * span / 30))):
                o_time = t + timedelta(seconds=float(rng.uniform(0, span * 86400)))
                lines = []
                for _ in range(int(rng.integers(1, 6))):
                    cat = str(rng.choice(cats, p=shares))
                    lo, hi = CATEGORIES[cat][1]
                    lines.append({"sku": f"{cat[:3].upper()}{rng.integers(1000, 9999)}", "category": cat,
                                  "quantity": int(rng.integers(1, 6)),
                                  "unit_price_gbp": round(float(rng.uniform(lo, hi)), 2)})
                total = round(sum(x["quantity"] * x["unit_price_gbp"] for x in lines), 2)
                ids["order"] += 1
                order_id = f"O{5000000 + ids['order']}"
                for kind, when in [("placed", o_time)] + (
                        [("returned", o_time + timedelta(days=float(rng.uniform(3, 25))))]
                        if rng.random() < (0.12 if fading else 0.05) else []):
                    if when >= END:
                        continue
                    p = int(rng.integers(0, 6))
                    offset[p] += 1
                    value = {"order_id": order_id, "customer_id": c["id"], "event_type": kind,
                             "event_time": when.isoformat(timespec="seconds"), "lines": lines, "total_gbp": total}
                    row = {"topic": "retail.orders", "partition": p, "offset": offset[p],
                           "kafka_timestamp": when + timedelta(milliseconds=int(rng.integers(5, 900))),
                           "key": order_id, "value": json.dumps(value)}
                    orders.append(row)
                    if rng.random() < 0.005:
                        orders.append(row)                # the sink wrote it twice
                if kind == "placed":
                    spend += total
                    n_orders += 1
            # support tickets (dlt): more of them as a customer is about to leave
            for _ in range(int(rng.poisson((0.35 if fading else 0.06 if not after else 0.02) * span / 30))):
                opened = t + timedelta(seconds=float(rng.uniform(0, span * 86400)))
                ids["ticket"] += 1
                ticket = f"T{700000 + ids['ticket']}"
                kind = str(rng.choice(TICKET_TYPES, p=[0.3, 0.2, 0.2, 0.1, 0.2]))
                resolve_h = float(rng.gamma(2.0, 20 if not fading else 45))
                versions = [("open", opened), ("in_progress", opened + timedelta(hours=resolve_h * 0.3)),
                            ("resolved", opened + timedelta(hours=resolve_h))]
                for status, when in versions:
                    if when >= END:
                        continue
                    load = when + timedelta(minutes=int(rng.integers(15, 90)))
                    tickets.append({"ticket_id": ticket, "customer_id": c["id"], "ticket_type": kind,
                                    "status": status, "opened_at": opened, "updated_at": when,
                                    "resolved_at": when if status == "resolved" else None,
                                    "_dlt_load_id": f"{load.timestamp():.6f}",
                                    "_dlt_id": f"{rng.integers(10**13, 10**14):x}"})
            # customer changes (Datastream): tier upgrades by spend, email opt-out before leaving
            new_tier = "gold" if spend >= 900 else "silver" if spend >= 300 else "bronze"
            if new_tier != c["tier"]:
                c["tier"] = new_tier
                cdc_row(c, span_end - timedelta(hours=float(rng.uniform(1, 20))), "UPDATE-INSERT")
            if fading and c["opt_in"] and not opted_out_before and rng.random() < 0.35:
                c["opt_in"], opted_out_before = False, True
                cdc_row(c, t + timedelta(days=float(rng.uniform(0, span))), "UPDATE-INSERT")
            if rng.random() < 0.004:                      # moved country
                c["country"] = COUNTRIES[int(rng.integers(len(COUNTRIES)))]
                cdc_row(c, t + timedelta(days=float(rng.uniform(0, span))), "UPDATE-INSERT")
            t = span_end
        if closed:
            cdc_row(c, closed, "DELETE", deleted=True)
        if (i + 1) % 2000 == 0:
            print(f"  {i + 1} customers, {len(orders):,} order records, {len(events):,} events")

    meta = pa.struct([("uuid", pa.string()), ("source_timestamp", pa.int64()), ("change_type", pa.string()),
                      ("is_deleted", pa.bool_())])
    ts = pa.timestamp("us", tz="UTC")
    schemas = {
        "cdc_customers": pa.schema([("customer_id", pa.string()), ("country", pa.string()),
                                    ("loyalty_tier", pa.string()), ("email_opt_in", pa.bool_()),
                                    ("signup_date", pa.date32()), ("datastream_metadata", meta),
                                    ("ingested_at", ts)]),
        "events_web": pa.schema([("subscription_name", pa.string()), ("message_id", pa.string()),
                                 ("publish_time", ts), ("data", pa.string()), ("attributes", pa.string())]),
        "kafka_orders": pa.schema([("topic", pa.string()), ("partition", pa.int64()), ("offset", pa.int64()),
                                   ("kafka_timestamp", ts), ("key", pa.string()), ("value", pa.string())]),
        "api_support_tickets": pa.schema([("ticket_id", pa.string()), ("customer_id", pa.string()),
                                          ("ticket_type", pa.string()), ("status", pa.string()),
                                          ("opened_at", ts), ("updated_at", ts), ("resolved_at", ts),
                                          ("_dlt_load_id", pa.string()), ("_dlt_id", pa.string())]),
    }
    for name, rows in (("cdc_customers", cdc), ("events_web", events), ("kafka_orders", orders),
                       ("api_support_tickets", tickets)):
        table = pa.Table.from_pylist(rows, schema=schemas[name])
        pq.write_table(table, OUT / f"{name}.parquet", compression="zstd")
        print(f"{name}: {table.num_rows:,} rows -> {OUT / (name + '.parquet')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--customers", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=20261120)
    a = ap.parse_args()
    main(a.customers, a.seed)
