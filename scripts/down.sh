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

if [ "$TARGET" = "k3s" ]; then
  # The server, k3s and PostgreSQL are the company's: this removes only what scripts/up.sh added to the cluster.
  # The data stays in PostgreSQL either way (--purge does not drop it on a server: a person does that, on purpose).
  # The order matters: deleting the namespaces alone left two of them stuck in Terminating (Chapter 25's live test).
  say "The stack on k3s (namespaces gift-serving, kserve, cert-manager, kubeflow)"
  # 1. The served models, while KServe's controller is still there to remove their finalizers.
  if kc get crd inferenceservices.serving.kserve.io >/dev/null 2>&1; then
    kc delete inferenceservices.serving.kserve.io --all --all-namespaces --ignore-not-found --timeout=5m
  fi
  # 2. The webhooks KServe, cert-manager and KFP registered for the whole cluster. Once their services are gone they
  #    refuse every change they guard; and KServe's own webhook refuses to delete its "well-known" LLM configs.
  for kind in validatingwebhookconfiguration mutatingwebhookconfiguration; do
    kc get "$kind" -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.webhooks[0].clientConfig.service.namespace}{"\n"}{end}' \
      | awk '$2 ~ /^(kserve|cert-manager|kubeflow)$/ {print $1}' | while read -r name; do kc delete "$kind" "$name"; done
  done
  # 3. The LLM configs that kserve-cluster-resources.yaml puts in the kserve namespace (12 in v0.21.0). The labs never
  #    use them, but each has a finalizer for KServe's LLM controller: give the controller a minute, then remove any
  #    finalizer still there, or the namespace never finishes deleting.
  if kc get crd llminferenceserviceconfigs.serving.kserve.io >/dev/null 2>&1; then
    kc delete llminferenceserviceconfigs.serving.kserve.io --all --all-namespaces --ignore-not-found --wait=false
    kc wait --for=delete llminferenceserviceconfigs.serving.kserve.io --all --all-namespaces --timeout=60s \
      >/dev/null 2>&1 || true
    kc get llminferenceserviceconfigs.serving.kserve.io --all-namespaces \
      -o jsonpath='{range .items[*]}{.metadata.namespace}{" "}{.metadata.name}{"\n"}{end}' | while read -r ns name; do
        kc -n "$ns" patch llminferenceserviceconfig "$name" --type merge -p '{"metadata": {"finalizers": null}}'
      done
  fi
  # 4. The namespaces, waiting until they are gone.
  kc delete namespace gift-serving kserve cert-manager kubeflow --ignore-not-found --timeout=10m
  note "k3s and PostgreSQL are left as they are, and so are the stack's CRDs and cluster roles (make up reuses them)"
  exit 0
fi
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
