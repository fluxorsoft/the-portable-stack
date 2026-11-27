# Shared by the scripts in this folder: the versions, the settings you can change, and a few small helpers.
# Not run on its own: the other scripts load it with ". scripts/lib.sh".
# shellcheck shell=bash disable=SC2034   # the variables here are used by the scripts that load this file

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Git Bash on Windows rewrites arguments that look like Unix paths (/etc/...); kubectl and docker need them as is.
export MSYS_NO_PATHCONV=1

# Every version, from one file.
set -a
# shellcheck source=../versions.env
. "$ROOT/versions.env"
set +a

# The settings you can change. Set them before you run a script, for example: ACCESS=nodeport KFP_UI_PORT=9080
CLUSTER_NAME="${CLUSTER_NAME:-gift-kfp}"              # the kind cluster
ACCESS="${ACCESS:-port-forward}"                      # port-forward (the default) or nodeport
KFP_UI_PORT="${KFP_UI_PORT:-8080}"                    # the KFP UI on your laptop
REGISTRY_PORT="${REGISTRY_PORT:-8081}"                # the Model Registry on your laptop
MODEL_PORT="${MODEL_PORT:-8082}"                      # the served model on your laptop
GIFT_PG_PASSWORD="${GIFT_PG_PASSWORD:-gift-dev-only}" # the database password (a dev default; never use it for real)
KUBECTL_VIA_NODE="${KUBECTL_VIA_NODE:-0}"             # 1: run kubectl inside the kind node (see Troubleshooting)
export GIFT_PG_PASSWORD

NODE="${CLUSTER_NAME}-control-plane"                  # the Docker container that is the kind node
# Paths given to kubectl and kind stay relative to the repository: on Windows they are not Git Bash programs,
# and would not understand a path like /c/Users/... .
RUN_DIR=".run"                                        # git-ignored: rendered configs, port-forward logs

say()  { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is not installed: see Prerequisites in the README"; }

# kubectl, always against this cluster and never the one your kubeconfig happens to point at. With
# KUBECTL_VIA_NODE=1 it runs inside the kind node instead, which avoids TLS from your laptop altogether.
kc() {
  if [ "$KUBECTL_VIA_NODE" = "1" ]; then
    docker exec -i "$NODE" kubectl --kubeconfig /etc/kubernetes/admin.conf "$@"
  else
    kubectl --context "kind-$CLUSTER_NAME" "$@"
  fi
}

# Applies what is on standard input. Manifests are built on your laptop (kubectl kustomize, curl) and sent in,
# so the same commands work with KUBECTL_VIA_NODE=1.
apply() { kc apply "$@" -f -; }

# Builds a kustomization (a folder here, or a GitHub URL) and applies it.
apply_kustomize() { kubectl kustomize "$1" | apply; }

# Downloads a release file and applies it. Extra arguments go to kubectl apply.
apply_url() { local url=$1; shift; curl -fsSL "$url" | apply "$@"; }

# Tries a command up to N times, 10 seconds apart: webhooks take a moment to start answering.
retry() {
  local n=$1 i; shift
  for i in $(seq 1 "$n"); do
    "$@" && return 0
    [ "$i" -lt "$n" ] && { note "not ready yet, trying again in 10 seconds ($i of $n)"; sleep 10; }
  done
  return 1
}

# Quotes a value for YAML, so a password with any characters in it stays one string.
yq_str() { local s=${1//\'/\'\'}; printf "'%s'" "$s"; }

# Turns text into a JSON string, quotes and line breaks included, for kubectl patch.
json_str() {
  local s=$1
  s=${s//\\/\\\\}; s=${s//\"/\\\"}; s=${s//$'\t'/\\t}; s=${s//$'\r'/}; s=${s//$'\n'/\\n}
  printf '"%s"' "$s"
}

cluster_exists() { kind get clusters 2>/dev/null | tr -d '\r' | grep -qx "$CLUSTER_NAME"; }
