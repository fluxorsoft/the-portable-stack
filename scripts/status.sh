#!/usr/bin/env bash
# Shows what is running: the database, the cluster, each part of the stack, the served model and the ports.
# It changes nothing.
#
#   scripts/status.sh          (make status)
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
set +e   # report everything, even when a part is missing

if [ "$TARGET" = "k3s" ]; then
  say "PostgreSQL on the server"
  systemctl is-active postgresql 2>&1 | sed 's/^/    postgresql: /'
  say "The k3s cluster"
  kc get nodes 2>&1 | sed 's/^/    /'
  for ns in kubeflow cert-manager kserve; do
    say "Deployments in $ns (READY shows ready/wanted)"
    kc -n "$ns" get deployments 2>&1 | sed 's/^/    /'
  done
  say "Served models (namespace gift-serving)"
  kc -n gift-serving get inferenceservices 2>&1 | sed 's/^/    /'
  say "Pods that are not running"
  kc get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded 2>&1 | sed 's/^/    /'
  exit 0
fi
say "PostgreSQL"
docker ps --filter name='^gift-postgres$' --format '    {{.Names}}  {{.Status}}  {{.Ports}}' | grep . \
  || note "gift-postgres is not running (scripts/up.sh starts it)"

say "The kind cluster $CLUSTER_NAME"
if ! cluster_exists; then
  note "not there (scripts/up.sh creates it)"
  exit 0
fi
docker ps --filter name="^$NODE\$" --format '    node {{.Names}}  {{.Status}}'
for ns in kubeflow cert-manager kserve; do
  say "Deployments in $ns (READY shows ready/wanted)"
  kc -n "$ns" get deployments 2>&1 | sed 's/^/    /'
done

say "Served models (namespace gift-serving)"
kc -n gift-serving get inferenceservices 2>&1 | sed 's/^/    /'

say "Pods that are not running"
kc get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded 2>&1 | sed 's/^/    /'

say "How your laptop reaches the UIs"
if docker port "$NODE" 30080/tcp >/dev/null 2>&1; then
  note "this cluster has port mappings (ACCESS=nodeport):"
  docker port "$NODE" | grep -E '^3008[0-2]' | sed 's/^/    /'
else
  note "port-forward (the default): scripts/forward.sh starts them"
fi
if [ -d "$RUN_DIR/forward" ]; then
  for f in "$RUN_DIR"/forward/*.pid; do
    [ -e "$f" ] || continue
    if kill -0 "$(cat "$f")" 2>/dev/null; then
      note "port-forward running: $(basename "$f" .pid)"
    fi
  done
fi
