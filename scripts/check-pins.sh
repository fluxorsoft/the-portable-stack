#!/usr/bin/env bash
# Checks that every file which names a version says the same as versions.env. It changes nothing.
#
#   scripts/check-pins.sh          (make check)
#
# A few files cannot read versions.env themselves (compose.yaml, the kind config, a kustomization), so they repeat
# a version; this keeps them honest. scripts/up.sh runs it first.
# shellcheck source=lib.sh
. "$(dirname "$0")/lib.sh"

bad=0
pin() {  # pin <file> <text that must be in it> <what it is>
  if grep -qF -- "$2" "$1"; then
    printf '  ok    %-40s %s\n' "$3" "$1"
  else
    printf '  WRONG %-40s %s does not have: %s\n' "$3" "$1" "$2"
    bad=1
  fi
}

echo "Checking the version pins against versions.env:"
pin compose.yaml                         "image: $POSTGRES_IMAGE"                      "PostgreSQL image"
pin compose.yaml                         "PYTHON_IMAGE: $PYTHON_IMAGE"                 "toolbox base image"
pin docker/toolbox.Dockerfile            "ARG PYTHON_IMAGE=$PYTHON_IMAGE"              "toolbox base image"
pin docker/runner.Dockerfile             "FROM docker:${DOCKER_VERSION}-cli"           "runner: docker CLI"
pin docker/runner.Dockerfile             "kubectl:$KUBECTL_VERSION"                    "runner: kubectl"
pin docker/runner.Dockerfile             "ARG KIND_VERSION=$KIND_VERSION"              "runner: kind"
pin kind/cluster.yaml                    "image: $KIND_NODE_IMAGE"                     "kind node image"
pin k8s/model-registry/kustomization.yaml "?ref=$MODEL_REGISTRY_VERSION"               "Model Registry manifests"
pin requirements.txt                     "kfp==$KFP_VERSION"                           "KFP client = KFP server"
pin requirements.txt                     "kfp-kubernetes==$KFP_VERSION"                "kfp-kubernetes"
pin requirements.txt                     "model-registry==${MODEL_REGISTRY_VERSION#v}" "registry client = server"
pin pipelines/training_pipeline.py      "model-registry==${MODEL_REGISTRY_VERSION#v}" "registry client in the pipeline"
pin README.md                            "INSTALL_K3S_VERSION=$K3S_VERSION"             "k3s (Chapter 25)"
[ "$bad" = 0 ] || die "a pin differs from versions.env: change the file (or versions.env) so they match"
echo "All pins match."
