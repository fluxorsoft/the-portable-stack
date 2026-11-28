#!/usr/bin/env bash
# Starts (or stops) the three kubectl port-forwards in the background, so you do not need three terminals:
#
#   scripts/forward.sh           (make forward)     KFP UI, Model Registry, and the model once it is served
#   scripts/forward.sh --stop    (make unforward)
#
# Ports: KFP_UI_PORT (8080), REGISTRY_PORT (8081), MODEL_PORT (8082). Logs are in .run/forward/.
# A port-forward stops when its pod restarts; run this again to start the missing ones.
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"

dir="$RUN_DIR/forward"
mkdir -p "$dir"

stop_all() {
  for f in "$dir"/*.pid; do
    [ -e "$f" ] || continue
    kill "$(cat "$f")" 2>/dev/null && note "stopped $(basename "$f" .pid)"
    rm -f "$f"
  done
}

start() {  # start <name> <namespace> <service> <local port> <service port>
  local name=$1 ns=$2 svc=$3 port=$4 target=$5
  if [ -e "$dir/$name.pid" ] && kill -0 "$(cat "$dir/$name.pid")" 2>/dev/null; then
    note "$name: already running on http://localhost:$port"
    return
  fi
  if ! kc -n "$ns" get service "$svc" >/dev/null 2>&1; then
    note "$name: service $ns/$svc is not there yet (skipped)"
    return
  fi
  nohup kubectl --context "kind-$CLUSTER_NAME" -n "$ns" port-forward "svc/$svc" "$port:$target" \
    >"$dir/$name.log" 2>&1 &
  echo $! >"$dir/$name.pid"
  note "$name: http://localhost:$port  (log: $dir/$name.log)"
}

if [ "${1:-}" = "--stop" ]; then
  stop_all
  exit 0
fi
if [ "$TARGET" = "k3s" ]; then
  note "TARGET=k3s: no port-forward needed on the server; the NodePorts are on it, at 127.0.0.1:30080, 30081 and 30082"
  exit 0
fi
[ "$KUBECTL_VIA_NODE" = "1" ] && die "port-forward needs kubectl on your laptop; with KUBECTL_VIA_NODE=1 use ACCESS=nodeport"
say "Port-forwards to the cluster $CLUSTER_NAME"
start kfp-ui         kubeflow     ml-pipeline-ui            "$KFP_UI_PORT"   80
start model-registry kubeflow     model-registry-service    "$REGISTRY_PORT" 8080
start model          gift-serving gift-lapse-risk-predictor "$MODEL_PORT"    80
