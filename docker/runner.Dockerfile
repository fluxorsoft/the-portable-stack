# The runner: the toolbox (Python, dbt, psql, git) plus everything scripts/up.sh and make need (bash, make, curl,
# the docker CLI with Compose, kind and kubectl), so the whole stack can be built and driven from inside Docker.
#
# You do not need it on most laptops. It is for one case: an antivirus that inspects TLS on your laptop and breaks
# kubectl's connection to kind at 127.0.0.1 (see "Windows and antivirus" in the README). The runner sits on the
# kind Docker network and talks to the cluster by the node's name, a path the antivirus never sees.
#
#   docker compose --profile tools build toolbox                       the toolbox first (make toolbox)
#   docker build -f docker/runner.Dockerfile -t the-portable-stack-runner:1 .
#
# The versions are the ones in versions.env; scripts/check-pins.sh checks that they agree.
ARG TOOLBOX_IMAGE=the-portable-stack-toolbox:1
FROM docker:29.9.3-cli AS docker
FROM registry.k8s.io/kubectl:v1.36.1 AS kubectl

FROM ${TOOLBOX_IMAGE}
ARG KIND_VERSION=v0.27.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends make curl ca-certificates openssh-client \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSLo /usr/local/bin/kind "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-amd64" \
 && chmod +x /usr/local/bin/kind
COPY --from=docker /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY --from=kubectl /bin/kubectl /usr/local/bin/kubectl

# Inside the runner, the scripts use a kubeconfig that reaches the API server as gift-kfp-control-plane:6443 (the
# node's name on the kind network), kept in .run/ in your copy of the repository. The database is gift-postgres:5432.
# The KFP and Argo manifests that up.sh fetches go in the container's own disk: git is slow on a folder shared
# from Windows.
ENV KIND_INTERNAL=1 KUBECONFIG=/work/.run/kubeconfig GIFT_PG_HOST=gift-postgres GIFT_PG_PORT=5432 \
    MANIFESTS_DIR=/var/cache/kfp-anywhere/manifests
WORKDIR /work
CMD ["bash"]
