#!/usr/bin/env bash
# Chapter 24: back up everything the stack cannot rebuild, then prove the backups work by restoring them.
#
#   bash labs/ch24/backup.sh          (make backup)
#
# What it backs up, into .run/backups/<date-time>/ (git-ignored):
#   - PostgreSQL: the database gift (bronze, silver, gold, ml: approvals, weekly lists, drift reports) and
#     model_registry (every version, its stage and properties). An mlflow database too, if you added one.
#     pg_dump runs inside the database container, so its version matches the server's (16).
#   - KFP's own MySQL: mlpipeline (runs, experiments, recurring runs), metadb (ML Metadata: artifacts, lineage) and
#     cachedb (the step cache), with mysqldump inside the mysql pod.
# What it does not back up: the files in SeaweedFS (model files, run files). On a cloud, they are in object storage
# with versioning; here, a model you need to keep is one you can train again from the same data and settings.
#
# Then the restore test, which is the only proof a backup works: each PostgreSQL dump goes into a new scratch
# database, and KFP's metadb into a scratch MySQL database, and the row counts are compared with the originals.
# The scratch databases are dropped at the end.
set -euo pipefail
cd "$(dirname "$0")/../.."
export MSYS_NO_PATHCONV=1
read -r -a KC <<< "${KUBECTL:-kubectl}"
PG=(docker exec gift-postgres)
MYSQL=("${KC[@]}" -n kubeflow exec deploy/mysql --)
OUT=".run/backups/$(date -u +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
say() { printf '\n==> %s\n' "$*"; }
secs() { echo $(( $(date +%s) - $1 )); }

say "Backing up PostgreSQL into $OUT"
dbs="gift model_registry"
if "${PG[@]}" psql -U gift -d postgres -tAc "select 1 from pg_database where datname = 'mlflow'" | grep -q 1; then
  dbs="$dbs mlflow"
else
  echo "    no mlflow database (this stack has no MLflow): nothing to back up there"
fi
for db in $dbs; do
  t=$(date +%s)
  "${PG[@]}" pg_dump -U gift -d "$db" --format=custom > "$OUT/$db.dump"
  printf '    %-15s %8s KiB in %s s\n' "$db" "$(( $(wc -c < "$OUT/$db.dump") / 1024 ))" "$(secs "$t")"
done

say "Backing up KFP's MySQL (mlpipeline, metadb, cachedb)"
t=$(date +%s)
"${MYSQL[@]}" mysqldump -u root --single-transaction --routines --databases mlpipeline metadb cachedb \
  > "$OUT/kfp-mysql.sql"
printf '    %-15s %8s KiB in %s s\n' "kfp-mysql.sql" "$(( $(wc -c < "$OUT/kfp-mysql.sql") / 1024 ))" "$(secs "$t")"
"${MYSQL[@]}" mysqldump -u root --single-transaction metadb > "$OUT/metadb-only.sql"   # for the restore test

say "Restore test: PostgreSQL"
count_pg() {  # count_pg <database>: the row count of every table, one "schema.table count" per line
  # Tables only, with their names quoted: the registry's tables have capitals in their names (Artifact, Context),
  # and its two materialized views (*_property_options) are left out, because pg_restore refreshes them, so a
  # restored copy has rows where the original, never refreshed, has none. They are derived, not data.
  "${PG[@]}" psql -U gift -d "$1" -tA -c "select quote_ident(n.nspname) || '.' || quote_ident(c.relname)
    from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind in ('r', 'p')
    and n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg_toast%' order by 1" \
    | while read -r tbl; do
      echo "$tbl $("${PG[@]}" psql -U gift -d "$1" -tAc "select count(*) from $tbl")"
    done
}
for db in $dbs; do
  scratch="restore_test_$db"
  t=$(date +%s)
  "${PG[@]}" dropdb -U gift --if-exists "$scratch" 2>/dev/null
  "${PG[@]}" createdb -U gift "$scratch"
  docker exec -i gift-postgres pg_restore -U gift -d "$scratch" --no-owner --exit-on-error < "$OUT/$db.dump"
  restore_s=$(secs "$t")
  count_pg "$db" > "$OUT/$db.counts"
  count_pg "$scratch" > "$OUT/$scratch.counts"
  tables=$(wc -l < "$OUT/$db.counts")
  rows=$(awk '{s += $2} END {print s}' "$OUT/$db.counts")
  if diff -q "$OUT/$db.counts" "$OUT/$scratch.counts" >/dev/null; then
    printf '    %-15s restored in %s s: %s tables, %s rows, every count the same\n' "$db" "$restore_s" "$tables" "$rows"
  else
    echo "    $db: RESTORE DIFFERS"; diff "$OUT/$db.counts" "$OUT/$scratch.counts" || true; exit 1
  fi
  "${PG[@]}" dropdb -U gift "$scratch"
done

say "Restore test: KFP's ML Metadata (metadb) into a scratch MySQL database"
count_my() {
  "${MYSQL[@]}" mysql -u root -N -e "select table_name from information_schema.tables where table_schema = '$1'
    and table_type = 'BASE TABLE' order by 1" | while read -r tbl; do
      echo "$tbl $("${MYSQL[@]}" mysql -u root -N -e "select count(*) from \`$1\`.\`$tbl\`")"
    done
}
t=$(date +%s)
"${MYSQL[@]}" mysql -u root -e "drop database if exists restore_test_metadb; create database restore_test_metadb"
"${KC[@]}" -n kubeflow exec -i deploy/mysql -- mysql -u root restore_test_metadb < "$OUT/metadb-only.sql"
restore_s=$(secs "$t")
count_my metadb > "$OUT/metadb.counts"
count_my restore_test_metadb > "$OUT/restore_test_metadb.counts"
if diff -q "$OUT/metadb.counts" "$OUT/restore_test_metadb.counts" >/dev/null; then
  printf '    %-15s restored in %s s: %s tables, %s rows, every count the same\n' metadb "$restore_s" \
    "$(wc -l < "$OUT/metadb.counts")" "$(awk '{s += $2} END {print s}' "$OUT/metadb.counts")"
else
  echo "    metadb: RESTORE DIFFERS"; diff "$OUT/metadb.counts" "$OUT/restore_test_metadb.counts" || true; exit 1
fi
"${MYSQL[@]}" mysql -u root -e "drop database restore_test_metadb"
rm -f "$OUT/metadb-only.sql" "$OUT"/*.counts

say "Done: $(du -sh "$OUT" | cut -f1) in $OUT"
for f in "$OUT"/*; do
  printf '    %-20s %12s bytes\n' "$(basename "$f")" "$(wc -c < "$f")"
done
