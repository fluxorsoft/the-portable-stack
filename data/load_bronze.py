"""Loads data/out/*.parquet into the bronze schema in PostgreSQL, replacing what is there.

    python data/load_bronze.py

It connects to the lab database from compose.yaml. To use another one, set GIFT_PG_HOST, GIFT_PG_PORT,
GIFT_PG_DB, GIFT_PG_USER and GIFT_PG_PASSWORD.

Bronze is append-only: every change as it arrived, the source you can always replay. The tables have the same
columns as in the BigQuery books. JSON payloads are stored as jsonb, PostgreSQL's JSON type.
"""

from __future__ import annotations

import io
import json
import os
import time
from pathlib import Path

import psycopg
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

OUT = Path(__file__).resolve().parent / "out"

# Each table: its columns as PostgreSQL types, and a one-line description.
# "partition" and "offset" are in quotes because they are SQL keywords.
TABLES = {
    "cdc_customers": (
        """customer_id text, country text, loyalty_tier text, email_opt_in boolean, signup_date date,
           datastream_metadata jsonb, ingested_at timestamptz""",
        "Datastream (append-only) from the customers table in Cloud SQL: one row per change"),
    "events_web": (
        """subscription_name text, message_id text, publish_time timestamptz, data jsonb, attributes jsonb""",
        "Pub/Sub subscription on the web-events topic: one row per message"),
    "kafka_orders": (
        """topic text, "partition" bigint, "offset" bigint, kafka_timestamp timestamptz, key text, value jsonb""",
        "Kafka Connect sink on topic retail.orders: one row per record"),
    "api_support_tickets": (
        """ticket_id text, customer_id text, ticket_type text, status text, opened_at timestamptz,
           updated_at timestamptz, resolved_at timestamptz, _dlt_load_id text, _dlt_id text""",
        "dlt from the helpdesk API: one row per ticket version per load"),
}


def connect() -> psycopg.Connection:
    return psycopg.connect(
        host=os.environ.get("GIFT_PG_HOST", "localhost"),
        port=int(os.environ.get("GIFT_PG_PORT", "55432")),
        dbname=os.environ.get("GIFT_PG_DB", "gift"),
        user=os.environ.get("GIFT_PG_USER", "gift"),
        password=os.environ.get("GIFT_PG_PASSWORD", "gift-dev-only"),
    )


def as_csv(table: pa.Table) -> bytes:
    """The table as CSV text, ready for COPY. A struct column becomes one JSON string."""
    for i, field in enumerate(table.schema):
        if pa.types.is_struct(field.type):
            text = [None if v is None else json.dumps(v) for v in table.column(i).to_pylist()]
            table = table.set_column(i, field.name, pa.array(text, pa.string()))
    buf = io.BytesIO()
    pacsv.write_csv(table, buf, pacsv.WriteOptions(include_header=False))
    return buf.getvalue()


def main() -> None:
    with connect() as conn:
        conn.execute("create schema if not exists bronze")
        for name, (columns, description) in TABLES.items():
            start = time.time()
            table = pq.read_table(OUT / f"{name}.parquet")
            conn.execute(f"drop table if exists bronze.{name} cascade")
            conn.execute(f"create table bronze.{name} ({columns})")
            conn.execute(f"comment on table bronze.{name} is '{description}'")
            # COPY is PostgreSQL's fast bulk load: one stream instead of one INSERT per row.
            with conn.cursor().copy(f"copy bronze.{name} from stdin (format csv)") as copy:
                copy.write(as_csv(table))
            conn.execute(f"analyze bronze.{name}")
            rows = conn.execute(f"select count(*) from bronze.{name}").fetchone()[0]
            print(f"bronze.{name}: {rows:,} rows in {time.time() - start:.1f}s")


if __name__ == "__main__":
    main()
