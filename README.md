# kfp-anywhere

The labs for the local-first book: the whole MLOps stack on your laptop with Docker, kind (Kubernetes), Kubeflow
Pipelines, PostgreSQL and dbt. Nothing here needs a cloud account.

This first part is the data layer. It builds the same bronze, silver and gold tables as the BigQuery books, from
the same invented data, in a PostgreSQL database. The gold tables are the feature tables the models train from.

| Layer | Schema | What is in it |
|---|---|---|
| Bronze | `bronze` | The raw records as they arrived, loaded by `data/load_bronze.py` |
| Silver | `silver` | Clean, deduplicated tables, built by dbt |
| Gold | `gold` | Feature tables and the training label, built by dbt |

## What you need

- Docker (Docker Desktop on Windows and macOS).
- Python 3.11 or later.
- The kind cluster from the book (`gift-kfp`). The database joins the cluster's Docker network, `kind`, so pipelines
  can reach it later. No cluster yet? Run `docker network create kind` for now.

## Run it

Run these from the repository folder. On Windows, use Git Bash, or swap `.venv/bin/` for `.venv\Scripts\`.

```bash
# 1. Start PostgreSQL (container gift-postgres, port 55432 on your laptop)
docker compose up -d --wait

# 2. Install the tools into a virtual environment
python -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3. Make the fake data: four parquet files in data/out/
.venv/bin/python data/generate.py

# 4. Load them into the bronze schema
.venv/bin/python data/load_bronze.py

# 5. Build silver and gold, then run every test
cd dbt
../.venv/bin/dbt build --profiles-dir .
```

How long each step took on a laptop (Windows 11, Docker Desktop):

| Step | Time |
|---|---|
| 1. `docker compose up` | 7 seconds (plus the first image download) |
| 2. `pip install` | 4 to 5 minutes (dbt brings many packages) |
| 3. `generate.py` | 1 minute 50 seconds |
| 4. `load_bronze.py` | 1 minute 15 seconds |
| 5. `dbt build`, first run | 2 minutes 20 seconds (12 models, 25 tests) |
| 5. `dbt build`, run again | 25 seconds |

The second `dbt build` is quick because most models are incremental. Silver re-reads the last 3 days of bronze, so
late rows land. Gold only adds the weeks it does not have yet. After you load bronze again, use
`dbt build --full-refresh`.

## Look at the tables

```bash
docker exec -it gift-postgres psql -U gift -d gift
```

```sql
select count(*) from gold.lapse_entities;              -- 433,274
select round(avg(lapsed), 4) from gold.lapse_entities; -- 0.2242: about 1 in 5 customers lapse
```

Any SQL tool works too: host `localhost`, port `55432`, database `gift`, user `gift`, password `gift-dev-only`.
To use another password, set `GIFT_PG_PASSWORD` before `docker compose up` (and for the scripts and dbt).

## The same answers as BigQuery

The data is the same as in the BigQuery books (same generator, same seed), and so are the results. Every silver and
gold table has the same number of rows as in BigQuery, and the same totals in every column, with one exception:

- `support_features.avg_resolution_hours_90d`: on about 9,000 of 163,000 rows that end in exactly 5 (like 16.95),
  PostgreSQL rounds up (17.0) and BigQuery rounds down (16.9). PostgreSQL does the sum in exact decimals; BigQuery
  uses floating point, where 16.95 is stored as 16.94999... .

## From BigQuery SQL to PostgreSQL

The models are the same as in the BigQuery books, with the same names, columns and logic. Only the SQL dialect changes:

| BigQuery | PostgreSQL |
|---|---|
| `"placed"` (a string) | `'placed'` (in PostgreSQL, double quotes name a column) |
| `countif(x)` | `count(*) filter (where x)` |
| `if(x, a, b)` | `case when x then a else b end` |
| `safe_divide(a, b)` | `a / nullif(b, 0)`, and make a whole number numeric first, as `3 / 4` is 0 |
| `json_value(data, "$.event_type")` | `data ->> 'event_type'` (the bronze JSON is stored as `jsonb`) |
| `unnest(json_query_array(lines)) with offset` | `jsonb_array_elements(lines) with ordinality`, which counts from 1, not 0 |
| `qualify row_number() over (...) = 1` | the row number in an inner query, then `where copy_number = 1` outside it |
| `timestamp_sub(t, interval 90 day)` | `t - interval '90 days'` |
| `date_diff(date(a), date(b), day)` | `a::date - b::date` |
| `timestamp_millis(ms)` | `timestamptz '1970-01-01 00:00:00+00' + ms * interval '1 millisecond'` |
| `generate_date_array(...)` | `generate_series(...)` |
| `partition_by`, `cluster_by` | `indexes`, so the joins in gold stay fast |

The database runs in UTC (see `compose.yaml`), so a date always means a UTC date, as in BigQuery.

## Clean up

```bash
docker compose down      # stop the database; the data stays
docker compose down -v   # stop it and delete the data
```

## Licence

Apache License 2.0 (see [LICENSE](LICENSE)). The data is invented: no record describes a real person or business.
