#!/usr/bin/env bash
# Chapter 11: break the data contract on purpose, and put the data back exactly as it was.
#
#   bash labs/ch11/contract_break.sh status            the contract's fourth check now, and a fingerprint of the column
#   bash labs/ch11/contract_break.sh break training    days_since_last_order emptied for the weeks 2026-04-06 to
#                                                      2026-08-10 (inside the training window: the contract must stop)
#   bash labs/ch11/contract_break.sh break scoring     the same for the weeks after 2026-08-10 (outside the training
#                                                      window: the contract must not care)
#   bash labs/ch11/contract_break.sh restore           the saved values back, the copy dropped, the fingerprint again
#
# The break is what a faulty change to the orders model could do: recency, one of the model's strongest inputs,
# goes empty for some weeks. Before it changes anything, the script copies the values it will empty into
# lab_backup.order_features_recency; restore writes them back and compares the fingerprint with the one taken
# before. It uses psql with GIFT_PG_HOST, GIFT_PG_PORT and GIFT_PG_PASSWORD, like the other scripts.
set -euo pipefail

export PGHOST="${GIFT_PG_HOST:-localhost}" PGPORT="${GIFT_PG_PORT:-55432}" PGUSER=gift PGDATABASE=gift
export PGPASSWORD="${GIFT_PG_PASSWORD:-gift-dev-only}"
UNTIL=2026-08-10
psql_() { psql -X -v ON_ERROR_STOP=1 -q "$@"; }

status() {
  psql_ -tA -F ' ' -c "
    SELECT 'training rows (snapshot_date <= $UNTIL): ' || count(*)
           || '; days_since_last_order empty in ' || round(100.0 * avg((o.days_since_last_order IS NULL)::int), 1)
           || '% of them (the contract''s fourth check, limit 30%)'
    FROM gold.lapse_entities e LEFT JOIN gold.order_features o
      ON o.customer_id = e.customer_id AND o.feature_timestamp = e.snapshot_date::timestamptz
    WHERE e.snapshot_date <= '$UNTIL'"
  psql_ -tA -c "
    SELECT 'all of gold.order_features, every week: ' || count(*) || ' rows; empty in '
           || round(100.0 * avg((days_since_last_order IS NULL)::int), 1) || '% (what the check read before the fix)'
    FROM gold.order_features"
  psql_ -tA -c "
    SELECT 'fingerprint of days_since_last_order: ' || md5(string_agg(customer_id || '/' || feature_timestamp || '='
           || coalesce(days_since_last_order::text, '-'), ',' ORDER BY customer_id, feature_timestamp))
    FROM gold.order_features"
}

case "${1:-status}" in
  status)
    status ;;
  break)
    case "${2:-training}" in
      training) where="feature_timestamp >= '2026-04-06' AND feature_timestamp <= '$UNTIL'" ;;
      scoring)  where="feature_timestamp > '$UNTIL'" ;;
      *) echo "break training, or break scoring"; exit 2 ;;
    esac
    if [ "$(psql_ -tA -c "SELECT to_regclass('lab_backup.order_features_recency') IS NOT NULL")" = t ]; then
      echo "a break is already in place: run restore first"; exit 1
    fi
    echo "before:"; status | sed 's/^/  /'
    psql_ <<SQL
BEGIN;
CREATE SCHEMA IF NOT EXISTS lab_backup;
CREATE TABLE lab_backup.order_features_recency AS
  SELECT customer_id, feature_timestamp, days_since_last_order FROM gold.order_features WHERE $where;
UPDATE gold.order_features SET days_since_last_order = NULL WHERE $where;
COMMIT;
SQL
    echo "emptied days_since_last_order where $where:" \
         "$(psql_ -tA -c 'SELECT count(*) FROM lab_backup.order_features_recency') rows (saved in" \
         "lab_backup.order_features_recency)"
    echo "after:"; status | sed 's/^/  /' ;;
  restore)
    if [ "$(psql_ -tA -c "SELECT to_regclass('lab_backup.order_features_recency') IS NOT NULL")" != t ]; then
      echo "nothing to restore: no break in place"; exit 0
    fi
    psql_ <<SQL
BEGIN;
UPDATE gold.order_features o SET days_since_last_order = b.days_since_last_order
FROM lab_backup.order_features_recency b
WHERE o.customer_id = b.customer_id AND o.feature_timestamp = b.feature_timestamp;
DROP TABLE lab_backup.order_features_recency;
DROP SCHEMA lab_backup;
COMMIT;
SQL
    echo "restored from lab_backup.order_features_recency, and dropped the copy"
    status ;;
  *)
    echo "usage: $0 status | break training | break scoring | restore"; exit 2 ;;
esac
