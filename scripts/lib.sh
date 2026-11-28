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
TARGET="${TARGET:-kind}"                              # kind (your laptop) or k3s (a Linux server: Chapter 25)
CLUSTER_NAME="${CLUSTER_NAME:-gift-kfp}"              # the kind cluster
ACCESS="${ACCESS:-port-forward}"                      # port-forward (the default) or nodeport
KFP_UI_PORT="${KFP_UI_PORT:-8080}"                    # the KFP UI on your laptop
REGISTRY_PORT="${REGISTRY_PORT:-8081}"                # the Model Registry on your laptop
MODEL_PORT="${MODEL_PORT:-8082}"                      # the served model on your laptop
GIFT_PG_PASSWORD="${GIFT_PG_PASSWORD:-gift-dev-only}" # the database password (a dev default; never use it for real)
KUBECTL_VIA_NODE="${KUBECTL_VIA_NODE:-0}"             # 1: run kubectl inside the kind node (see Troubleshooting)
KIND_INTERNAL="${KIND_INTERNAL:-0}"                   # 1: in the runner container, on the kind network (README)
# TARGET=k3s only: the kubeconfig of the k3s server, and where PostgreSQL runs on it (installed with apt, outside
# Kubernetes). Pods reach it through the Service gift-postgres in namespace kubeflow, which points at GIFT_PG_NODE_IP
# (default: the node's own address, so pods reach the server they run on).
K3S_KUBECONFIG="${K3S_KUBECONFIG:-$HOME/.kube/config}"
GIFT_PG_HOST="${GIFT_PG_HOST:-127.0.0.1}"             # the database, as the scripts on the server reach it
GIFT_PG_PORT="${GIFT_PG_PORT:-5432}"
GIFT_PG_NODE_IP="${GIFT_PG_NODE_IP:-}"                # the database, as pods reach it (empty: the node's address)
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
case "$TARGET" in kind|k3s) ;; *) die "TARGET must be kind or k3s, not '$TARGET'" ;; esac
# k3s's kubectl reads /etc/rancher/k3s/k3s.yaml (root only) unless KUBECONFIG says otherwise, even for kustomize
if [ "$TARGET" = "k3s" ]; then export KUBECONFIG="$K3S_KUBECONFIG"; fi

# kubectl, always against this cluster and never the one your kubeconfig happens to point at. With
# KUBECTL_VIA_NODE=1 it runs inside the kind node instead, which avoids TLS from your laptop altogether.
kc() {
  if [ "$TARGET" = "k3s" ]; then
    kubectl --kubeconfig "$K3S_KUBECONFIG" "$@"
  elif [ "$KUBECTL_VIA_NODE" = "1" ]; then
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

# Fetches one folder of a GitHub repository at a tag into .run/manifests (a shallow, sparse clone: only that
# folder's files), once, and prints where it is. kubectl kustomize can fetch a github.com URL itself, but it clones
# the whole repository into a temporary folder each time, and gives git 27 seconds to check it out. The KFP
# repository, and the Argo Workflows repository that KFP's manifests name, are big enough to miss that
# ("hit 27s timeout running git checkout FETCH_HEAD"), and then nothing is applied.
#
# MANIFESTS_DIR sets where the copies go (default .run/manifests). The runner container sets it to a folder inside
# the container, because git is slow on a folder shared from Windows.
MANIFESTS_DIR="${MANIFESTS_DIR:-$RUN_DIR/manifests}"
fetch_manifests() {  # fetch_manifests <owner/repo> <tag or commit> <folder in the repository>
  local repo=$1 ref=$2 path=$3 dir
  dir="$MANIFESTS_DIR/${repo//\//_}-$ref"
  if [ ! -e "$dir/.fetched" ]; then
    rm -rf "$dir"
    mkdir -p "$dir"
    # init and fetch, rather than clone --branch, so that a commit works as well as a tag
    git -C "$dir" init --quiet </dev/null >&2
    git -C "$dir" remote add origin "https://github.com/$repo.git" </dev/null >&2
    git -C "$dir" config core.autocrlf false   # the files exactly as upstream wrote them, even on Windows
    git -C "$dir" sparse-checkout set --cone "$path" </dev/null >&2
    git -C "$dir" fetch --quiet --depth 1 --filter=blob:none origin "$ref" </dev/null >&2 \
      || { rm -rf "$dir"; die "could not fetch github.com/$repo at $ref"; }
    git -C "$dir" -c advice.detachedHead=false checkout --quiet FETCH_HEAD </dev/null >&2 \
      || die "could not check out github.com/$repo at $ref"
    touch "$dir/.fetched"
  elif [ ! -d "$dir/$path" ]; then
    git -C "$dir" sparse-checkout add "$path" </dev/null >&2
  fi
  [ -d "$dir/$path" ] || die "github.com/$repo at $ref has no folder $path"
  localize_github_bases "$dir/$path" || die "could not fetch the GitHub folders that $repo/$path names"
  printf '%s/%s' "$dir" "$path"
}

# The folder may name other GitHub folders as kustomize bases ("- https://github.com/<owner>/<repo>/<folder>?ref=
# <tag>"; KFP names Argo Workflows' manifests that way). Each is fetched the same way, and the line is changed to the
# local copy, so kubectl kustomize never clones anything itself. This changes only the copies, never this repository.
localize_github_bases() {  # localize_github_bases <folder>
  local f url rest owner repo folder ref copy target
  { grep -rlE --include=kustomization.yaml '^[[:space:]]*-[[:space:]]*https://github\.com/' "$1" || true; } \
    | while read -r f; do
        sed -nE 's/^[[:space:]]*-[[:space:]]*(https:\/\/github\.com\/[^[:space:]]+).*/\1/p' "$f" | while read -r url; do
          rest=${url#https://github.com/}
          owner=${rest%%/*}; rest=${rest#*/}
          repo=${rest%%/*}; rest=${rest#*/}
          folder=${rest%%\?*}
          ref=${rest#*ref=}; ref=${ref%%&*}
          copy=$(fetch_manifests "$owner/$repo" "$ref" "$folder") || exit 1
          # kustomize wants a relative path: up from the kustomization's folder to MANIFESTS_DIR, then down
          target=$(dirname "${f#"$MANIFESTS_DIR"/}" | sed -E 's|[^/]+|..|g')/${copy#"$MANIFESTS_DIR"/}
          sed -i.bak "s|$url|$target|" "$f"
          rm -f "$f.bak"
        done
      done
}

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

cluster_exists() {
  if [ "$TARGET" = "k3s" ]; then kc get --raw /readyz >/dev/null 2>&1; return; fi
  kind get clusters 2>/dev/null | tr -d '\r' | grep -qx "$CLUSTER_NAME"
}

# In the runner container (KIND_INTERNAL=1, see "Windows and antivirus" in the README), 127.0.0.1 is the runner
# itself, so kubectl reaches the API server by the node's name on the kind network: kind writes that kubeconfig
# with --internal. Run on every script start, and by up.sh once it has made the cluster.
internal_kubeconfig() {
  [ "$KIND_INTERNAL" = "1" ] || return 0
  cluster_exists || return 0
  mkdir -p "$(dirname "${KUBECONFIG:-$HOME/.kube/config}")"
  kind export kubeconfig --name "$CLUSTER_NAME" --internal >/dev/null 2>&1 \
    || warn "could not write the kubeconfig for $CLUSTER_NAME (kind export kubeconfig --internal): is its node running?"
}
internal_kubeconfig
