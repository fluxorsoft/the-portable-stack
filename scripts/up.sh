#!/usr/bin/env bash
# Builds the whole lab stack on your laptop, from nothing, with the versions in versions.env:
#
#   scripts/up.sh                       (make up)
#
#   1. a kind cluster (Kubernetes in Docker), if there is none yet;
#   2. PostgreSQL in Docker Compose, on the same Docker network as the cluster;
#   3. Kubeflow Pipelines, with its own artifact store (SeaweedFS);
#   4. the Kubeflow Model Registry, keeping its records in our PostgreSQL;
#   5. cert-manager, then KServe in Standard mode;
#   6. the gift-serving namespace, with the keys KServe needs to read model files;
#   7. the secrets, from environment variables (or the dev defaults).
#
# Safe to run again: each step checks what is there and only adds what is missing. Settings (see scripts/lib.sh):
#   ACCESS=port-forward | nodeport   how your laptop reaches the UIs (default port-forward)
#   KFP_UI_PORT, REGISTRY_PORT, MODEL_PORT   the ports on your laptop (default 8080, 8081, 8082)
#   GIFT_PG_PASSWORD                 the database password (default gift-dev-only, for a laptop only)
#   KUBECTL_VIA_NODE=1               run kubectl inside the kind node (when antivirus breaks kubectl's TLS)
#   TARGET=k3s                       a Linux server with k3s and PostgreSQL already installed, instead of kind and
#                                    Docker (Chapter 25; README, "On a server: k3s")
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"

case "$ACCESS" in port-forward|nodeport) ;; *) die "ACCESS must be port-forward or nodeport, not '$ACCESS'" ;; esac

if [ "$TARGET" = "k3s" ]; then
  # Chapter 25: a Linux server where k3s and PostgreSQL (from apt) are already installed: see "On a server: k3s" in
  # the README. No kind and no Docker, so steps 1 and 2 check what is there and connect the two.
  say "Checking the server (TARGET=k3s)"
  "$ROOT/scripts/check-pins.sh" >/dev/null || "$ROOT/scripts/check-pins.sh"
  for tool in kubectl psql curl git; do need "$tool"; done
  mem=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo)
  note "the server has $mem MiB of memory (the labs need about 8 GB for Kubernetes and its pods)"
  [ "$mem" -ge 7600 ] || warn "less than 8 GB: pipeline steps will wait in Pending"

  say "1/8 The k3s cluster (kubeconfig $K3S_KUBECONFIG)"
  cluster_exists || die "k3s does not answer with $K3S_KUBECONFIG: install k3s first, and copy its kubeconfig there"
  kc get nodes -o wide | sed 's/^/    /'
  kc get storageclass | sed 's/^/    /'   # k3s ships local-path as the default class; KFP's volumes use it

  say "2/8 PostgreSQL on the server ($GIFT_PG_HOST:$GIFT_PG_PORT, outside Kubernetes)"
  pg() { PGPASSWORD="$GIFT_PG_PASSWORD" psql -h "$GIFT_PG_HOST" -p "$GIFT_PG_PORT" -U gift -d gift -tAX "$@"; }
  pg -c "select version()" | sed 's/^/    /' || die "cannot log in to PostgreSQL as gift: see the README, On a server"
  if pg -c "select 1 from pg_database where datname = 'model_registry'" | grep -q 1; then
    note "database model_registry: already there"
  else
    pg -c "create database model_registry"
    note "database model_registry: created (the Model Registry keeps its records in it)"
  fi
  pg -q -v ON_ERROR_STOP=1 -f deploy/model_approvals.sql
  note "table ml.model_approvals: there, append-only (deploy/model_approvals.sql)"
  # Pods find the database as gift-postgres:5432, the same name as on the laptop, so no pipeline, step or
  # registry setting changes: a Service with no selector, and an EndpointSlice that points it at the server.
  node_ip=${GIFT_PG_NODE_IP:-$(kc get nodes -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')}
  printf 'apiVersion: v1\nkind: Namespace\nmetadata: {name: kubeflow}\n' | apply
  cat <<YAML | apply
apiVersion: v1
kind: Service
metadata: {name: gift-postgres, namespace: kubeflow}
spec:
  ports: [{name: postgres, port: 5432, targetPort: $GIFT_PG_PORT}]
---
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: gift-postgres-1
  namespace: kubeflow
  labels: {kubernetes.io/service-name: gift-postgres}
addressType: IPv4
ports: [{name: postgres, port: $GIFT_PG_PORT, protocol: TCP}]
endpoints: [{addresses: ["$node_ip"]}]
YAML
  note "pods reach it as gift-postgres:5432 (kubeflow), which points at $node_ip:$GIFT_PG_PORT"
else
  say "Checking your laptop"
  "$ROOT/scripts/check-pins.sh" >/dev/null || "$ROOT/scripts/check-pins.sh"
  for tool in docker kind kubectl curl git; do need "$tool"; done
  docker info >/dev/null 2>&1 || die "Docker is not running: start Docker Desktop (or the Docker service) first"
  mem=$(docker info --format '{{.MemTotal}}')
  note "Docker has $((mem / 1024 / 1024)) MiB of memory (the labs need Docker set to 8 GB; that shows as about 7,600 MiB)"
  if [ "$mem" -lt $((7 * 1024 * 1024 * 1024)) ]; then
    warn "Docker has less than 7 GiB: pipeline steps will wait in Pending. Give Docker 8 GB (Settings, Resources)."
  fi
  kind_v=$(kind version | awk '{print $2}')
  [ "$kind_v" = "$KIND_VERSION" ] || warn "kind is $kind_v; the labs were tested with $KIND_VERSION"

  # --- 1. The kind cluster ----------------------------------------------------------------------------------------
  say "1/8 The kind cluster $CLUSTER_NAME"
  if cluster_exists; then
    note "already there: kept as it is"
    if [ "$ACCESS" = "nodeport" ] && ! docker port "$NODE" 30080/tcp >/dev/null 2>&1; then
      warn "ACCESS=nodeport, but this cluster was made without port mappings. Use port-forward, or run"
      warn "scripts/down.sh and then ACCESS=nodeport scripts/up.sh (your data stays in PostgreSQL)."
    fi
  else
    config="kind/cluster.yaml"
    if [ "$ACCESS" = "nodeport" ]; then
      mkdir -p "$RUN_DIR"
      config="$RUN_DIR/kind-cluster.yaml"
      sed -e "s|\${KIND_NODE_IMAGE}|$KIND_NODE_IMAGE|" -e "s|\${KFP_UI_PORT}|$KFP_UI_PORT|" \
          -e "s|\${REGISTRY_PORT}|$REGISTRY_PORT|" -e "s|\${MODEL_PORT}|$MODEL_PORT|" \
          kind/cluster-nodeports.yaml.tmpl > "$config"
      note "with ports $KFP_UI_PORT (KFP UI), $REGISTRY_PORT (registry) and $MODEL_PORT (model) on 127.0.0.1"
    fi
    kind create cluster --name "$CLUSTER_NAME" --config "$config" --image "$KIND_NODE_IMAGE" --wait 180s
    internal_kubeconfig
  fi
  # kind made the Docker network "kind"; the database joins it next, so pods reach it as gift-postgres:5432.

  # --- 2. PostgreSQL ----------------------------------------------------------------------------------------------
  say "2/8 PostgreSQL (Docker Compose, container gift-postgres)"
  docker compose up -d --wait postgres
  if docker exec gift-postgres psql -U gift -d gift -tAc "select 1 from pg_database where datname = 'model_registry'" \
     | grep -q 1; then
    note "database model_registry: already there"
  else
    docker exec gift-postgres createdb -U gift model_registry
    note "database model_registry: created (the Model Registry keeps its records in it)"
  fi
  docker exec -i gift-postgres psql -U gift -d gift -q -v ON_ERROR_STOP=1 < deploy/model_approvals.sql
  note "table ml.model_approvals: there, append-only (deploy/model_approvals.sql)"
fi

# --- 3. Kubeflow Pipelines --------------------------------------------------------------------------------------
say "3/8 Kubeflow Pipelines $KFP_VERSION (standalone, with SeaweedFS as its artifact store)"
kfp=$(fetch_manifests kubeflow/pipelines "$KFP_VERSION" manifests/kustomize)
note "manifests: github.com/kubeflow/pipelines at $KFP_VERSION, in $kfp"
apply_kustomize "$kfp/cluster-scoped-resources"
kc wait --for condition=established --timeout=120s crd/applications.app.k8s.io
apply_kustomize "$kfp/env/platform-agnostic"

# The database password for pipeline steps: they read it from this secret, never from code.
cat <<EOF | apply
apiVersion: v1
kind: Secret
metadata: {name: gift-postgres, namespace: kubeflow}
stringData:
  password: $(yq_str "$GIFT_PG_PASSWORD")
EOF
note "waiting for KFP to start (10 to 15 minutes the first time, while the images download)"
# KFP's UI needs a signing key, which a one-off Job makes, and KFP gives that Job 5 minutes (activeDeadlineSeconds).
# On a first install, with a dozen images downloading at once, it can run out of time before its own image has
# arrived, and then the UI never starts ("couldn't find key signing-secret in Secret
# kubeflow/ml-pipeline-ui-tensorboard-proxy"). So a failed Job is deleted and made again: its image is there by then.
deadline=$(( $(date +%s) + 30 * 60 ))
until kc -n kubeflow wait --for=condition=Available deployment --all --timeout=20s >/dev/null 2>&1; do
  for job in $(kc -n kubeflow get jobs -o name | grep signing-key-init); do
    if [ "$(kc -n kubeflow get "$job" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}')" = True ]; then
      note "$job ran out of time while the images downloaded: making it again"
      kc -n kubeflow delete "$job" --wait
      apply_kustomize "$kfp/env/platform-agnostic" >/dev/null
    fi
  done
  [ "$(date +%s)" -lt "$deadline" ] || die "KFP did not start in 30 minutes: see make status, and its pods"
done
kc -n kubeflow get deployments --no-headers | awk '{printf "    %-40s %s\n", $1, $2}'

# --- 4. The Kubeflow Model Registry -----------------------------------------------------------------------------
say "4/8 The Kubeflow Model Registry $MODEL_REGISTRY_VERSION (records in PostgreSQL, database model_registry)"
cat <<EOF | apply
apiVersion: v1
kind: Secret
metadata: {name: model-registry-db-secrets, namespace: kubeflow}
stringData:
  POSTGRES_USER: gift
  POSTGRES_PASSWORD: $(yq_str "$GIFT_PG_PASSWORD")
EOF
apply_kustomize "k8s/model-registry"
kc -n kubeflow rollout status deployment/model-registry-deployment --timeout=10m

# --- 5. cert-manager, then KServe -------------------------------------------------------------------------------
say "5/8 cert-manager $CERT_MANAGER_VERSION"
apply_url "https://github.com/cert-manager/cert-manager/releases/download/$CERT_MANAGER_VERSION/cert-manager.yaml"
kc -n cert-manager wait --for=condition=Available deployment --all --timeout=10m

say "6/8 KServe $KSERVE_VERSION in Standard mode (plain Kubernetes deployments: no Knative, no Istio)"
printf 'apiVersion: v1\nkind: Namespace\nmetadata: {name: kserve}\n' | apply   # kserve.yaml expects it to exist
kserve="https://github.com/kserve/kserve/releases/download/$KSERVE_VERSION"
apply_url "$kserve/kserve-crds.yaml" --server-side --force-conflicts
apply_url "$kserve/kserve.yaml" --server-side --force-conflicts
kc -n kserve wait --for=condition=Available deployment --all --timeout=10m
# The model servers (ClusterServingRuntimes) and the LLM configs. KServe's webhook must be answering first, so try
# a few times. One document is left out: in v0.21.0 the LLM config kserve-config-sglang-template uses a field
# (.Spec.TrustRemoteCode) that v0.21.0's own webhook does not know, so the webhook refuses it ("can't evaluate field
# TrustRemoteCode") and the whole apply fails. It is for serving LLMs with SGLang, which these labs never do.
mkdir -p "$RUN_DIR"
curl -fsSL "$kserve/kserve-cluster-resources.yaml" | awk -v skip=kserve-config-sglang-template '
  function flush() { if (doc != "" && doc !~ ("\n  name: " skip "\n")) printf "%s", doc; doc = "" }
  /^---$/ { flush(); doc = $0 "\n"; next }
  { doc = doc $0 "\n" }
  END { flush() }' > "$RUN_DIR/kserve-cluster-resources.yaml"
grep -q "name: kserve-xgbserver" "$RUN_DIR/kserve-cluster-resources.yaml" || die "the KServe file looks wrong"
apply_file() { local f=$1; shift; apply "$@" < "$f"; }   # reads the file again on each try
retry 12 apply_file "$RUN_DIR/kserve-cluster-resources.yaml" --server-side --force-conflicts

# Standard mode, and no Ingress objects (there is no ingress controller on a laptop: we use a port instead).
# Only the two settings change, in the "deploy" and "ingress" entries of the ConfigMap; kserve.yaml puts the
# defaults back each time it is applied, so this runs every time, and restarts the controller only on a change.
deploy=$(kc -n kserve get configmap inferenceservice-config -o jsonpath='{.data.deploy}')
ingress=$(kc -n kserve get configmap inferenceservice-config -o jsonpath='{.data.ingress}')
new_deploy=$(printf '%s' "$deploy" | sed -E 's/("defaultDeploymentMode"[[:space:]]*:[[:space:]]*)"[A-Za-z]+"/\1"Standard"/')
new_ingress=$(printf '%s' "$ingress" | sed -E 's/("disableIngressCreation"[[:space:]]*:[[:space:]]*)false/\1true/')
if [ "$deploy" = "$new_deploy" ] && [ "$ingress" = "$new_ingress" ]; then
  note "inferenceservice-config: already Standard mode, no ingress"
else
  kc -n kserve patch configmap inferenceservice-config --type merge \
    -p "{\"data\": {\"deploy\": $(json_str "$new_deploy"), \"ingress\": $(json_str "$new_ingress")}}"
  kc -n kserve rollout restart deployment/kserve-controller-manager
  kc -n kserve rollout status deployment/kserve-controller-manager --timeout=5m
  note "inferenceservice-config: set to Standard mode, no ingress"
fi

# --- 6. Where served models live --------------------------------------------------------------------------------
say "7/8 The serving namespace gift-serving, and the keys to KFP's artifact store"
# only the namespace and its service account: the model itself comes later, when a person runs make serve
apply < k8s/serving/namespace.yaml
b64d() { base64 -d 2>/dev/null || base64 -D; }   # -D on older macOS
key=$(kc -n kubeflow get secret mlpipeline-minio-artifact -o jsonpath='{.data.accesskey}' | b64d)
secret=$(kc -n kubeflow get secret mlpipeline-minio-artifact -o jsonpath='{.data.secretkey}' | b64d)
cat <<EOF | apply
apiVersion: v1
kind: Secret
metadata:
  name: gift-model-store
  namespace: gift-serving
  annotations:
    serving.kserve.io/s3-endpoint: seaweedfs.kubeflow:8333
    serving.kserve.io/s3-usehttps: "0"
    serving.kserve.io/s3-region: us-east-1
    serving.kserve.io/s3-usevirtualbucket: "false"
stringData:
  AWS_ACCESS_KEY_ID: $(yq_str "$key")
  AWS_SECRET_ACCESS_KEY: $(yq_str "$secret")
EOF

# --- 7. Fixed ports on the node ---------------------------------------------------------------------------------
say "8/8 NodePort services (30080, 30081, 30082), for the toolbox and for ACCESS=nodeport"
apply_kustomize "k8s/access"

# --- How to reach it --------------------------------------------------------------------------------------------
say "Done. The stack is up."
if [ "$TARGET" = "k3s" ]; then
  # On the server the NodePorts are on the server itself: no port-forward. From your laptop, an SSH tunnel
  # (ssh -L 8080:127.0.0.1:30080 ...) or, for a team, an ingress with TLS and a login (README, On a server: k3s).
  cat <<EOF

  PostgreSQL         $GIFT_PG_HOST:$GIFT_PG_PORT on the server, database gift, user gift (from pods: gift-postgres:5432)
  KFP UI             http://127.0.0.1:30080 on the server
  Model Registry     http://127.0.0.1:30081/api/model_registry/v1alpha3/registered_models
  Served model       http://127.0.0.1:30082/v1/models/gift-lapse-risk   (after make serve)

  Next: make data TARGET=k3s, then make train TARGET=k3s (see the README, On a server: k3s).
EOF
  exit 0
fi
cat <<EOF

  PostgreSQL         localhost:55432, database gift, user gift (from pods and the toolbox: gift-postgres:5432)
EOF
if [ "$ACCESS" = "nodeport" ]; then
  cat <<EOF
  KFP UI             http://localhost:$KFP_UI_PORT
  Model Registry     http://localhost:$REGISTRY_PORT/api/model_registry/v1alpha3/registered_models
  Served model       http://localhost:$MODEL_PORT/v1/models/gift-lapse-risk   (after make serve)

EOF
else
  cat <<EOF

  Reach the UIs with kubectl port-forward. Start all three in the background with

      make forward               (or scripts/forward.sh)

  or one at a time, each in its own terminal:

      kubectl -n kubeflow port-forward svc/ml-pipeline-ui $KFP_UI_PORT:80
      kubectl -n kubeflow port-forward svc/model-registry-service $REGISTRY_PORT:8080
      kubectl -n gift-serving port-forward svc/gift-lapse-risk-predictor $MODEL_PORT:80   (after make serve)

  Then open http://localhost:$KFP_UI_PORT for the KFP UI.

EOF
fi
echo "  Next: make data, then make train (see the README)."
