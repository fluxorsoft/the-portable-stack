#!/usr/bin/env bash
# Chapter 23: GitOps for the serving manifests. Installs Argo CD into the cluster, gives it read-only access to this
# repository on GitHub, and asks it to keep the cluster the same as k8s/serving on main.
#
#   scripts/gitops.sh          (make gitops)       REPO=owner/name, the GitHub repository (default below)
#   scripts/gitops.sh --remove (make gitops-down)  removes Argo CD; what it applied stays
#
# The access is a deploy key: an SSH key that can read this one repository and nothing else. The private half goes
# into a Kubernetes secret in namespace argocd (never into git); the public half is added to the repository with
# `gh repo deploy-key add` (read-only unless you ask for write). Without gh, add .run/gitops/id_ed25519.pub on GitHub
# by hand: Settings, Deploy keys, Add deploy key, and leave "Allow write access" off. If GitHub answers "Deploy keys
# are disabled for this repository", an owner of the organisation must allow them first (organisation Settings,
# Member privileges, Deploy keys): the live test met exactly that.
#
# Memory: Argo CD (six deployments and the application controller) used 349 MiB together in the live test, next
# to the whole stack; the application controller alone 224 MiB.
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"
REPO="${REPO:-fluxorsoft/the-portable-stack}"
KEY_DIR="$RUN_DIR/gitops"

if [ "${1:-}" = "--remove" ]; then
  say "Removing Argo CD (the manifests it applied stay in the cluster)"
  kc delete -n argocd applications.argoproj.io gift-serving --ignore-not-found
  curl -fsSL "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/install.yaml" \
    | kc delete -n argocd --ignore-not-found -f -
  kc delete namespace argocd --ignore-not-found
  exit 0
fi

say "1/4 Argo CD $ARGOCD_VERSION in namespace argocd"
kc create namespace argocd --dry-run=client -o yaml | apply
# server-side apply: Argo CD's CRDs are too big for the annotation that a client-side apply writes
curl -fsSL "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/install.yaml" \
  | kc apply -n argocd --server-side --force-conflicts -f - | tail -n 2 | sed 's/^/    /'
kc -n argocd rollout status deployment --timeout=10m | sed 's/^/    /'
kc -n argocd rollout status statefulset/argocd-application-controller --timeout=10m | sed 's/^/    /'

say "2/4 A read-only deploy key for github.com/$REPO"
mkdir -p "$KEY_DIR"
if [ ! -f "$KEY_DIR/id_ed25519" ]; then
  need ssh-keygen
  ssh-keygen -q -t ed25519 -N "" -C "argocd@$CLUSTER_NAME" -f "$KEY_DIR/id_ed25519"
  note "new key: $KEY_DIR/id_ed25519.pub"
fi
if command -v gh >/dev/null 2>&1; then
  if gh repo deploy-key list -R "$REPO" 2>/dev/null | grep -q "argocd $CLUSTER_NAME"; then
    note "deploy key 'argocd $CLUSTER_NAME' already on $REPO"
  else
    gh repo deploy-key add "$KEY_DIR/id_ed25519.pub" -R "$REPO" --title "argocd $CLUSTER_NAME" | sed 's/^/    /'
  fi
else
  note "no gh here: if you have not yet, add $KEY_DIR/id_ed25519.pub to $REPO as a read-only deploy key"
  note "(gh repo deploy-key add $KEY_DIR/id_ed25519.pub -R $REPO --title 'argocd $CLUSTER_NAME', from your laptop)"
fi

say "3/4 The repository, as an Argo CD repository secret"
kc -n argocd create secret generic repo-the-portable-stack \
  --from-literal=type=git --from-literal=url="git@github.com:$REPO.git" \
  --from-file=sshPrivateKey="$KEY_DIR/id_ed25519" --dry-run=client -o yaml \
  | kc label --local -f - argocd.argoproj.io/secret-type=repository -o yaml | apply

say "4/4 The Application: k8s/serving on main, kept in step"
# Always the full name, applications.argoproj.io: KFP installs another kind called Application (app.k8s.io), and a
# plain "kubectl get application" finds that one.
sed "s#git@github.com:fluxorsoft/the-portable-stack.git#git@github.com:$REPO.git#" k8s/gitops/application.yaml | apply
for _ in $(seq 1 60); do
  sync=$(kc -n argocd get applications.argoproj.io gift-serving -o jsonpath='{.status.sync.status} {.status.health.status} {.status.sync.revision}' 2>/dev/null || true)
  case "$sync" in Synced*) break ;; esac
  sleep 5
done
note "gift-serving: ${sync:-unknown} (sync status, health, commit)"
