#!/usr/bin/env bash
# Takes the lab stack down:
#
#   scripts/down.sh            delete the kind cluster and stop PostgreSQL; the data stays in its Docker volume
#   scripts/down.sh --purge    the same, and delete the data volume too (you start again from make data)
#
# Everything in the cluster (KFP's run history, the registry's service, the served model) goes with the cluster.
# The data, the dbt tables and the registry's records are in PostgreSQL, so they stay unless you --purge.
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"

purge=0
case "${1:-}" in
  --purge) purge=1 ;;
  "") ;;
  *) die "unknown option '$1' (use --purge, or nothing)" ;;
esac

"$ROOT/scripts/forward.sh" --stop >/dev/null 2>&1 || true

say "The kind cluster $CLUSTER_NAME"
if cluster_exists; then
  kind delete cluster --name "$CLUSTER_NAME"
else
  note "not there: nothing to delete"
fi

say "PostgreSQL (Docker Compose project kfp-anywhere)"
if [ "$purge" = 1 ]; then
  docker compose --profile tools down -v
  note "stopped, and the data volume kfp-anywhere_gift-pgdata is deleted"
else
  docker compose --profile tools down
  note "stopped; the data is kept in the volume kfp-anywhere_gift-pgdata (scripts/down.sh --purge deletes it)"
fi
