# The Portable Stack: the labs

The lab repository for **The Portable Stack: Open-Source MLOps with Kubeflow, PostgreSQL and dbt, from a Laptop to
Any Kubernetes** (Governed MLOps, Book 4).

You build a whole, governed machine learning platform on your own laptop, from open-source parts only, with no cloud
account: data in PostgreSQL shaped by dbt, pipelines and tracking in Kubeflow Pipelines, a model registry with a
reviewed promotion step, and a model served by KServe. Then you move the same pieces to any Kubernetes: EKS, AKS,
GKE or your own servers.

Everything here is pinned to an exact version and starts from one set of commands:

```bash
make up                                          # the stack: kind, PostgreSQL, KFP, Model Registry, KServe
make data                                        # invented data into PostgreSQL; dbt builds silver and gold
make forward                                     # reach the UIs on localhost:8080, 8081 and 8082
make train                                       # train, evaluate, gate and register a model
make promote VERSION=v1 APPROVED_BY="Your Name"  # a person makes it the champion
make serve                                       # KServe serves the champion
make call                                        # 200 customers scored by the served model
```

![The lab stack on your laptop](docs/diagrams/laptop-architecture.png)

## Contents

1. [What is in the stack, and why](#what-is-in-the-stack-and-why)
2. [What you need](#what-you-need)
3. [Quick start](#quick-start)
4. [The labs, chapter by chapter](#the-labs-chapter-by-chapter)
5. [Step by step, without make](#step-by-step-without-make)
6. [How serving reaches the model file](#how-serving-reaches-the-model-file)
7. [Reaching the UIs: port-forward or fixed ports](#reaching-the-uis-port-forward-or-fixed-ports)
8. [Moving to EKS, AKS, GKE or on-premises](#moving-to-eks-aks-gke-or-on-premises)
9. [On a server: k3s (Chapter 25)](#on-a-server-k3s-chapter-25)
10. [Troubleshooting](#troubleshooting)
11. [Tear down](#tear-down)
12. [The data layer in detail](#the-data-layer-in-detail)
13. [What is in this repository](#what-is-in-this-repository)

## What is in the stack, and why

![From invented data to a served model](docs/diagrams/data-flow.png)

| Part | What it does here | Why this one |
|---|---|---|
| **Docker and Docker Compose** | Run everything on your laptop. Compose runs the database and the optional toolbox. | The one tool every laptop can have. |
| **kind** | A Kubernetes cluster inside one Docker container (`gift-kfp`). | Real Kubernetes, so what you learn moves to any cluster. |
| **PostgreSQL 16** | Holds all the data (bronze, silver, gold), the approval log, and the Model Registry's records. It runs *outside* the cluster, as a managed database would. | One well-known database for data and metadata; on a cloud you swap in its managed PostgreSQL. |
| **dbt** | Builds the clean silver tables and the gold feature tables from bronze, and tests them. | SQL that is versioned, tested and documented, the same pattern as the BigQuery books. |
| **Kubeflow Pipelines (KFP)** | Runs the training pipeline: contract check, extract, train, evaluate, gate, register. It also records every run's parameters, metrics, artifacts and lineage. | Pipelines and tracking in one open-source tool. KFP records experiments, metrics and lineage itself, so there is no MLflow in this stack. |
| **Kubeflow Model Registry** | Keeps each model version, its scores, where its files are, and its stage (candidate, champion, retired). | The registry from the Kubeflow project, on our own PostgreSQL. It is still alpha; MLflow's registry is the stable alternative if you need one today. |
| **KServe** (Standard mode) | Serves the champion as an HTTP endpoint, scaled by Kubernetes. | The open-source standard for serving on Kubernetes. Standard mode needs no Knative and no Istio. |
| **cert-manager** | Gives KServe's webhooks their certificates. | KServe needs it. |
| **SeaweedFS** | KFP's own artifact store, bundled with KFP 2.18. It keeps run files and model files, and speaks the S3 protocol. | It comes with KFP: you never install or manage it. **There is no MinIO in this stack**; the data lives in PostgreSQL. |

The data is invented: a UK online gift retailer, about 433,000 customer weeks, with the label "did this customer
stop buying in the next 90 days?" It is the same data, from the same generator and seed, as in the BigQuery books of
the series, so the numbers can be compared.

## What you need

| Tool | Version tested | Notes |
|---|---|---|
| Docker Engine | 29.9.3 | Docker Desktop on Windows and macOS. **Give Docker at least 8 GB of memory** (Settings, Resources). |
| Docker Compose | v5.7.1 | Comes with Docker Desktop. |
| kind | v0.27.0 | <https://kind.sigs.k8s.io/docs/user/quick-start/#installation> |
| kubectl | v1.36.1 | Docker Desktop ships one. |
| git and curl | any recent | `kubectl kustomize` fetches the KFP and registry manifests with git. |
| make | GNU make 4 | Optional: every target is a short command you can run yourself (see [Step by step](#step-by-step-without-make)). |
| Python | 3.11 | Only if you use a local venv. The toolbox container has its own. |
| Disk | about 15 GB free | For the images. |

All versions live in one file, [`versions.env`](versions.env). The Python packages are pinned in
[`requirements.txt`](requirements.txt) (what the labs use) and [`constraints.txt`](constraints.txt) (everything those
bring with them). `make check` confirms that every file which repeats a version agrees with `versions.env`.

**Memory.** The whole stack, with a pipeline running, fits in a Docker VM of 8 GB. Docker Desktop's "8 GB" shows as
about 7,600 MiB inside the VM, which is enough: the pipeline steps ask for 1 GiB each and may grow to 3 GiB. With less,
pods wait in `Pending` (see [Troubleshooting](#pods-stay-pending-insufficient-memory)).

**Windows.** Use Git Bash (from Git for Windows) for the scripts and `make`, or the PowerShell wrappers
(`scripts\up.ps1`, `scripts\down.ps1`, `scripts\status.ps1`, `scripts\forward.ps1`), which run the same bash scripts
through Git Bash. To get `make`: `winget install ezwinports.make`, or skip make and run the commands in
[Step by step](#step-by-step-without-make).

### Python: a local venv, or the toolbox container

You run the lab scripts with Python 3.11 and the pinned packages. Choose one of two routes; both install from the same
`requirements.txt` and `constraints.txt`, so they have exactly the same packages.

**A local virtual environment:**

```bash
make venv
# which is:
python -m venv .venv
.venv/bin/pip install -r requirements.txt -c constraints.txt      # Windows: .venv\Scripts\pip
```

**The toolbox container** (Python 3.11, every package, dbt, psql and git), if you would rather install nothing:

```bash
make toolbox                    # build it once: docker compose --profile tools build toolbox
make data TOOLBOX=1             # then add TOOLBOX=1 to any target that runs Python
docker compose --profile tools run --rm toolbox bash     # or open a shell in it
```

The toolbox is on the same Docker network as the database and the cluster, so it reaches PostgreSQL as
`gift-postgres:5432` and the cluster through fixed node ports (`gift-kfp-control-plane:30080`, `30081`, `30082`).
It needs no port-forward.

## Quick start

From the repository folder:

```bash
make up        # about 22 minutes on a new cluster (16 of them KFP images downloading); 2 minutes again
make data      # about 6 to 8 minutes: 433,274 customer weeks in gold
make forward   # port-forwards in the background: KFP UI on http://localhost:8080
make train     # waits for the run; the first run also downloads the images for the steps
```

Open <http://localhost:8080>, find the run in the experiment **gift-lapse-risk**, and look at each step, its logs and
its metrics. When it finishes, the model is in the registry as `v1`, stage `candidate`. Promote it, serve it and call
it:

(If you have run the labs before and kept your data with `make down`, the registry's records are kept too, in
PostgreSQL, so the new version is the next number, say `v5`. The register step's log in the KFP UI says
`registered gift-lapse-risk v5`, and `make promote` with a version it does not have lists the ones it has. Promote
the new one. The older versions' model files were in the old cluster's artifact store, so they can no longer be
served.)

```bash
make promote VERSION=v1 APPROVED_BY="Your Name" REASON="reviewed the test results"
make serve
make forward   # again, so the model's port-forward starts now that it exists
make call
```

What you should see (your latency will differ):

```text
candidate gift-lapse-risk v1: test AUC 0.9104
champion: none yet
registry: v1 is champion
approval recorded in ml.model_approvals
...
champion v1: 200 calls; latency median 13.6 ms, 95th percentile 18.0 ms
```

`make status` shows what is running at any time. `make help` lists every target.

### What `make up` does

[`scripts/up.sh`](scripts/up.sh) runs these steps, and is safe to run again: each step adds only what is missing.

1. Checks the version pins, the tools, and Docker's memory.
2. Creates the kind cluster `gift-kfp` from [`kind/cluster.yaml`](kind/cluster.yaml), if there is none.
3. Starts PostgreSQL with Docker Compose (container `gift-postgres`, on the Docker network `kind` that kind made), and
   creates the database `model_registry`.
4. Installs Kubeflow Pipelines 2.18.2 standalone: first the cluster-wide resources, then `env/platform-agnostic`. It
   fetches KFP's manifests (and the Argo Workflows manifests they name) once, with a shallow, sparse `git` fetch into
   `.run/manifests`, rather than letting `kubectl kustomize` clone them (see
   [Troubleshooting](#kubectl-kustomize-stops-with-hit-27s-timeout-running-git-checkout-fetch_head)). It creates the
   secret `gift-postgres` in `kubeflow`, which pipeline steps read the database password from, and waits until every
   KFP deployment is ready, running KFP's UI signing-key Job again if it ran out of time while the images downloaded
   (see [Troubleshooting](#kfps-ui-never-starts-couldnt-find-key-signing-secret)).
5. Installs the Kubeflow Model Registry v0.3.18 from [`k8s/model-registry`](k8s/model-registry), pointed at our
   PostgreSQL, with its secret `model-registry-db-secrets`.
6. Installs cert-manager v1.21.3, then KServe v0.21.0 (CRDs, controller, model servers), and sets KServe to Standard
   mode with no Ingress objects. It leaves out one LLM config of KServe's that v0.21.0's own webhook refuses (see
   [Troubleshooting](#kserve-kserve-config-sglang-template-cant-evaluate-field-trustremotecode)).
7. Creates the namespace `gift-serving` and the secret `gift-model-store` (see
   [How serving reaches the model file](#how-serving-reaches-the-model-file)).
8. Adds three NodePort services, for the toolbox and for the fixed-port option.

Settings, as environment variables (all optional):

| Variable | Default | What it sets |
|---|---|---|
| `GIFT_PG_PASSWORD` | `gift-dev-only` | The database password, used by Compose, the secrets and the scripts. A laptop default only. Set it before the very first `make up`: PostgreSQL takes it when it creates its data volume. |
| `ACCESS` | `port-forward` | `nodeport` to reach the UIs without port-forward (see [below](#reaching-the-uis-port-forward-or-fixed-ports)). |
| `KFP_UI_PORT`, `REGISTRY_PORT`, `MODEL_PORT` | `8080`, `8081`, `8082` | The ports on your laptop. |
| `CLUSTER_NAME` | `gift-kfp` | The kind cluster. |
| `KUBECTL_VIA_NODE` | `0` | `1` runs kubectl inside the kind node (see [Troubleshooting](#kubectl-fails-with-x509-certificate-signed-by-unknown-authority-on-windows)). |
| `KIND_INTERNAL` | `0` | `1` in the runner container: kubectl reaches the cluster by the node's name (see [Windows and antivirus](#windows-and-antivirus-run-the-scripts-from-the-runner-container)). |
| `MANIFESTS_DIR` | `.run/manifests` | Where `make up` keeps the KFP and Argo manifests it fetches. |

How long it took on a laptop (Windows 11, Docker Desktop with 7.5 GiB, 12 CPUs, a new cluster, no images cached; the
live test of 27 November 2026):

| Step | Time |
|---|---|
| 1. The kind cluster | 1 minute 23 seconds |
| 2. PostgreSQL | 10 seconds |
| 3. Kubeflow Pipelines (manifests 11 seconds, apply 13 seconds, then waiting for the images) | 15 minutes 55 seconds |
| 4. The Model Registry | 52 seconds |
| 5. cert-manager | 39 seconds |
| 6. KServe | 2 minutes 49 seconds |
| 7 and 8. The serving namespace, the secrets and the NodePort services | 2 seconds |
| **All of `make up`** | **21 minutes 50 seconds** |

## The labs, chapter by chapter

The book's chapters and what each uses here. The folder `labs/chNN` holds chapter NN's expected outputs (and its
script, when the lab has one of its own), to compare with yours. Everything up to Chapter 24 runs on your laptop,
with no cloud account.

| Chapter | Lab | In this repository |
|---|---|---|
| 1. Why open source, and what it costs you | Read the stack above | This README |
| 2. Machine learning from zero | Concepts | |
| 3. Governance: what it means for an organisation | Concepts | |
| 4. Containers and Kubernetes on your laptop | A cluster in one command | `make up` (the cluster step), [`kind/`](kind) |
| 5. Securing a Kubernetes MLOps estate | Namespaces, network policy, secrets, pins | [`k8s/serving/namespace.yaml`](k8s/serving/namespace.yaml), [`versions.env`](versions.env), `make check` |
| 6. Data and data quality | Concepts | |
| 7. Data into PostgreSQL, then dbt | Generate, load bronze, `dbt build` | `make data`, [`data/`](data), [`dbt/`](dbt), [`compose.yaml`](compose.yaml) |
| 8. Features without leakage | Point-in-time features | the gold models in [`dbt/`](dbt) |
| 9. Kubeflow Pipelines on your laptop | Install KFP, open the UI | `make up` (the KFP step), `make forward` |
| 10. Your first pipeline | Extract, train, evaluate | `python pipelines/lapse_pipeline.py --run --wait` |
| 11. Data contracts as a step | A step that stops a bad run; a break on purpose, and the restore | `check_contract` in [`pipelines/training_pipeline.py`](pipelines/training_pipeline.py), [`labs/ch11`](labs/ch11) |
| 12. Tracking and reproducibility with KFP | Experiments, metrics, lineage, caching timed, row order | `make train`, then the KFP UI; `make train CACHE=1` reuses unchanged steps; [`labs/ch12`](labs/ch12) |
| 13. Evaluation gates | A gate against the champion, and a refusal | `gate` in [`pipelines/training_pipeline.py`](pipelines/training_pipeline.py); `make train MARGIN=0 ...`; [`labs/ch13`](labs/ch13) |
| 14. Explaining a model | TreeSHAP drivers, one customer, AUC by country and tier | `make explain`, [`labs/ch14`](labs/ch14) |
| 15. The Kubeflow Model Registry | Versions and their stage | [`k8s/model-registry`](k8s/model-registry), the `register` step |
| 16. Promotion with an approval, and rollback | A person promotes; `ml.model_approvals`, append-only; a rollback | `make promote`, [`deploy/promote.py`](deploy/promote.py), [`deploy/model_approvals.sql`](deploy/model_approvals.sql), [`labs/ch16`](labs/ch16) |
| 17. Batch scoring | This week's list in `ml.weekly_at_risk` | `make score`, [`pipelines/scoring_pipeline.py`](pipelines/scoring_pipeline.py), [`labs/ch17`](labs/ch17) |
| 18. Serving layers and online features | Concepts | |
| 19. Serving with KServe | Serve the champion, call it | [`k8s/serving`](k8s/serving), `make serve`, `make call`, [`labs/ch19`](labs/ch19) |
| 20. Canaries and A/B tests | 10% to a challenger, 500 calls, a written rule, rollback | `make serve CANARY=v5 PERCENT=10`, `make canary-report`, `make serve`, [`labs/ch20`](labs/ch20) |
| 21. Monitoring drift | This week against the training weeks; broken tracking; a paused schedule | `make drift`, `make drift-broken`, `make drift-schedule`, [`pipelines/drift_pipeline.py`](pipelines/drift_pipeline.py), [`labs/ch21`](labs/ch21) |
| 22. Retraining with a person in the loop | A paused weekly retrain on the newest complete week (`until=latest`), one run, the review | `make retrain-schedule`, `make train`, `make review`, [`deploy/review.py`](deploy/review.py), [`labs/ch22`](labs/ch22) |
| 23. CI/CD | Checks on every pull request; deploying stays a person's step (`make promote`, `make serve`) | [`.github/workflows/checks.yml`](.github/workflows/checks.yml), [`labs/ch23`](labs/ch23) |
| 24. Running it yourself | Lineage, backup and a restore test, upgrades, cost | `make lineage`, `make backup`, `make upgrades`, `make cost`, [`labs/ch24`](labs/ch24) |
| 25. From laptop to an on-premises server | The same repository on k3s on one Linux server, PostgreSQL from apt | `make up TARGET=k3s` and the rest with `TARGET=k3s`, [On a server: k3s](#on-a-server-k3s-chapter-25), [`labs/ch25`](labs/ch25) |
| 26. Porting to AWS, Azure, GCP or anywhere | Concepts | [Moving to EKS, AKS, GKE or on-premises](#moving-to-eks-aks-gke-or-on-premises) |
| 27. End to end | | Added as the chapter is written |
| 28. Where a platform helps: Pipewright | Concepts | |

The measured results of these labs, and what had to be fixed to get them, are in
[`docs/live-test-2026-11-28-labs.md`](docs/live-test-2026-11-28-labs.md), and for Chapters 11, 12, 13, 16 and 22 in
[`docs/live-test-2026-11-28-local.md`](docs/live-test-2026-11-28-local.md).

## Step by step, without make

The same as `make up` and the labs, one command at a time, for when you want to see each piece arrive (or have no
make). Run from the repository folder, in Git Bash on Windows. Versions are those in `versions.env`.

```bash
set -a; . ./versions.env; set +a          # the versions, as variables

# 1. The cluster
kind create cluster --name gift-kfp --config kind/cluster.yaml --image "$KIND_NODE_IMAGE"

# 2. PostgreSQL, and a database for the registry
docker compose up -d --wait postgres
docker exec gift-postgres createdb -U gift model_registry

# 3. Kubeflow Pipelines
kubectl kustomize "github.com/kubeflow/pipelines/manifests/kustomize/cluster-scoped-resources?ref=$KFP_VERSION" \
  | kubectl apply -f -
kubectl wait --for condition=established --timeout=120s crd/applications.app.k8s.io
kubectl kustomize "github.com/kubeflow/pipelines/manifests/kustomize/env/platform-agnostic?ref=$KFP_VERSION" \
  | kubectl apply -f -
kubectl -n kubeflow create secret generic gift-postgres --from-literal=password=gift-dev-only
kubectl -n kubeflow wait --for=condition=Available deployment --all --timeout=30m

# 4. The Model Registry, on our PostgreSQL
kubectl -n kubeflow create secret generic model-registry-db-secrets \
  --from-literal=POSTGRES_USER=gift --from-literal=POSTGRES_PASSWORD=gift-dev-only
kubectl apply -k k8s/model-registry
kubectl -n kubeflow rollout status deployment/model-registry-deployment

# 5. cert-manager, then KServe
kubectl apply -f "https://github.com/cert-manager/cert-manager/releases/download/$CERT_MANAGER_VERSION/cert-manager.yaml"
kubectl -n cert-manager wait --for=condition=Available deployment --all --timeout=10m
kubectl create namespace kserve
KS="https://github.com/kserve/kserve/releases/download/$KSERVE_VERSION"
kubectl apply --server-side -f "$KS/kserve-crds.yaml"
kubectl apply --server-side -f "$KS/kserve.yaml"
kubectl -n kserve wait --for=condition=Available deployment --all --timeout=10m
kubectl apply --server-side -f "$KS/kserve-cluster-resources.yaml"   # if the webhook is not ready yet, run it again
kubectl -n kserve edit configmap inferenceservice-config
#   in "deploy":  "defaultDeploymentMode": "Standard"
#   in "ingress": "disableIngressCreation": true
kubectl -n kserve rollout restart deployment/kserve-controller-manager

# 6. Where served models live (the secret is explained in the next section)
kubectl apply -f k8s/serving/namespace.yaml
kubectl -n gift-serving create secret generic gift-model-store \
  --from-literal=AWS_ACCESS_KEY_ID="$(kubectl -n kubeflow get secret mlpipeline-minio-artifact -o jsonpath='{.data.accesskey}' | base64 -d)" \
  --from-literal=AWS_SECRET_ACCESS_KEY="$(kubectl -n kubeflow get secret mlpipeline-minio-artifact -o jsonpath='{.data.secretkey}' | base64 -d)"
kubectl -n gift-serving annotate secret gift-model-store \
  serving.kserve.io/s3-endpoint=seaweedfs.kubeflow:8333 serving.kserve.io/s3-usehttps=0 \
  serving.kserve.io/s3-region=us-east-1 serving.kserve.io/s3-usevirtualbucket=false

# 7. Reach the UIs (each in its own terminal)
kubectl -n kubeflow port-forward svc/ml-pipeline-ui 8080:80
kubectl -n kubeflow port-forward svc/model-registry-service 8081:8080
```

Then the labs, with the venv (`.venv/Scripts/` on Windows):

```bash
.venv/bin/python data/generate.py                    # four parquet files in data/out/
.venv/bin/python data/load_bronze.py                 # into the bronze schema
(cd dbt && ../.venv/bin/dbt build --profiles-dir .)  # silver and gold, and every test
.venv/bin/python pipelines/training_pipeline.py --run --wait
.venv/bin/python deploy/promote.py --version v1 --approved-by "Your Name" --reason "reviewed the test results"
.venv/bin/python deploy/serve.py | kubectl apply -f -
kubectl -n gift-serving wait inferenceservice/gift-lapse-risk --for=condition=Ready --timeout=10m
kubectl -n gift-serving port-forward svc/gift-lapse-risk-predictor 8082:80     # in another terminal
.venv/bin/python tools/call_model.py --customers 200
```

## How serving reaches the model file

![How KServe reaches the model file](docs/diagrams/serving-network-path.png)

The pipeline's `train` step saves the model in KFP's artifact store, SeaweedFS, under the bucket `mlpipeline`. The
registry records that place. `deploy/serve.py` asks the registry for the champion and writes an InferenceService whose
`storageUri` points there, as `s3://mlpipeline/v2/artifacts/.../model/serve`. Before the model server starts, KServe's
**storage-initializer** downloads the file. Three things must line up for that download to work.

**1. The network policy.** KFP 2.18 protects SeaweedFS with a NetworkPolicy named `seaweedfs` in `kubeflow`. It lets
in traffic on the S3 port, 8333, only from pods in `kubeflow` itself and from namespaces labelled
`app.kubernetes.io/part-of: kubeflow-profile` (the label Kubeflow gives each user's namespace). Any other namespace is
blocked: its download hangs and then fails. So [`k8s/serving/namespace.yaml`](k8s/serving/namespace.yaml) labels
`gift-serving` that way. That opens port 8333 for it, and nothing else.

**2. The keys.** SeaweedFS asks for an access key and a secret key. KFP keeps them in its secret
`mlpipeline-minio-artifact` (the name is from the days when KFP bundled MinIO). `up.sh` copies the two keys into the
secret `gift-model-store` in `gift-serving`, as `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. Nothing secret is in
git. The service account `gift-serving` lists that secret, and the InferenceService runs as that service account, so
KServe finds the keys.

**3. The S3 settings**, as annotations on the secret, which KServe reads:

| Annotation | Value | Why |
|---|---|---|
| `serving.kserve.io/s3-endpoint` | `seaweedfs.kubeflow:8333` | The SeaweedFS service in namespace `kubeflow`, on its S3 port. |
| `serving.kserve.io/s3-usehttps` | `0` | Plain HTTP; the traffic never leaves the cluster. |
| `serving.kserve.io/s3-region` | `us-east-1` | S3 clients need a region; SeaweedFS accepts any. |
| `serving.kserve.io/s3-usevirtualbucket` | `false` | The bucket goes in the path (`host/mlpipeline/...`), not in the host name, which SeaweedFS needs. |

Last, the XGBoost model server wants exactly one model file in its folder. The pipeline saves the model alone in
`model/serve/`, with `columns.json` (the order of the inputs) one level up; the registry keeps a copy of that order
too, so callers can build their inputs without the files.

## Reaching the UIs: port-forward or fixed ports

**Port-forward (the default).** `make forward` starts three `kubectl port-forward` processes in the background
(logs in `.run/forward/`), and `make unforward` stops them:

| What | Address | Service |
|---|---|---|
| KFP UI (and the API the scripts use) | <http://localhost:8080> | `kubeflow/ml-pipeline-ui`, port 80 |
| Model Registry (REST) | <http://localhost:8081> | `kubeflow/model-registry-service`, port 8080 |
| The served model | <http://localhost:8082> | `gift-serving/gift-lapse-risk-predictor`, port 80 |

A port-forward stops when the pod behind it restarts; run `make forward` again. To use other ports, set them, for
example `export KFP_UI_PORT=9080`, before `make forward` and the other targets.

**Fixed ports, no port-forward.** Create the cluster with port mappings instead:

```bash
ACCESS=nodeport KFP_UI_PORT=9080 REGISTRY_PORT=9081 MODEL_PORT=9082 make up
```

This builds the cluster from [`kind/cluster-nodeports.yaml.tmpl`](kind/cluster-nodeports.yaml.tmpl): each port on
your laptop (127.0.0.1 only) leads to a NodePort service on the kind node, from
[`k8s/access/nodeports.yaml`](k8s/access/nodeports.yaml): 30080 for the KFP UI, 30081 for the registry, 30082 for the
model. Port mappings are fixed when kind creates a cluster; to add or change them, `make down` and `make up` again.
Your data is safe: it is in PostgreSQL, outside the cluster. Use the same port variables with the other make targets.
They call `http://127.0.0.1:<port>`, not `localhost`: these ports listen on 127.0.0.1 only, and on Windows a
program asking for `localhost` tries `::1` first and waits about 2 seconds for the refusal (the live test measured
2.3 seconds a call). A browser does not have that problem.

The NodePort services are extra services beside the real ones, never edits to them, because KServe's controller owns
the model's own service and puts back any change you make to it.

## Moving to EKS, AKS, GKE or on-premises

![From your laptop to any Kubernetes](docs/diagrams/laptop-to-any-cloud.png)

The pipelines, the dbt project, `deploy/*.py`, `k8s/serving`, the registry and KServe move as they are. What changes
is what your laptop stands in for:

- **Kubernetes.** Any conformant cluster: EKS, AKS, GKE, or your own (kubeadm, RKE2, OpenShift). Install KFP, the
  registry, cert-manager and KServe from the same pinned manifests. Give the nodes enough memory for the pipeline
  steps (they ask for 1 GiB and may use 3 GiB), and use a real storage class for KFP's volumes.
- **PostgreSQL.** Use a managed PostgreSQL (Amazon RDS or Aurora, Azure Database for PostgreSQL, Cloud SQL) or one
  your team runs. Point dbt and the scripts at it with `GIFT_PG_HOST`, `GIFT_PG_PORT` and `GIFT_PG_PASSWORD`; the
  pipeline at it with its `db_host` parameter; and the registry at it with `POSTGRES_HOST` in
  [`k8s/model-registry/kustomization.yaml`](k8s/model-registry/kustomization.yaml). Keep it on a private network
  that the cluster can reach, require TLS (change `sslmode=disable` in the registry's connection string), and back
  it up.
- **Object storage.** On a laptop, KFP's bundled SeaweedFS is enough. On a shared cluster, point KFP's artifact store at
  your cloud's object storage (Amazon S3, Google Cloud Storage, or Azure Blob through an S3-compatible gateway), with
  workload identity instead of copied keys. Then give KServe the same store: the endpoint, region and HTTPS
  annotations on its secret, or a service account with read access to the bucket. The network-policy step goes away
  when the store is outside the cluster.
- **Access.** Replace port-forward with an ingress (or a Gateway) that has TLS and a login in front: KFP and the
  registry have no login of their own in standalone mode. Let KServe create its ingress again, or route to the
  model's service yourself, and keep the registry internal.
- **Secrets.** Replace the dev defaults with a secret manager (AWS Secrets Manager, Azure Key Vault, Google Secret
  Manager, or Vault), synced into Kubernetes by a tool such as the External Secrets Operator. Never put a password in
  git.

Chapter 25 runs the move for real, to one Linux server ([On a server: k3s](#on-a-server-k3s-chapter-25)); Chapter 26
compares the clouds; Chapter 24 covers lineage, backups, upgrades and cost once it is yours to run, and Chapter 5
security.

## On a server: k3s (Chapter 25)

The same repository on one Linux server instead of your laptop: [k3s](https://k3s.io) (a small, certified Kubernetes
in one binary) and PostgreSQL 16 from the server's own packages, outside Kubernetes, as a company database would be.
No Docker, no kind and no cloud services. Tested on Ubuntu 24.04 LTS with 8 vCPUs, 32 GB of memory and a 60 GB disk;
16 GB is enough (the stack used under 5 GB while training). The measured run is in
[`docs/live-test-2026-11-28-onprem.md`](docs/live-test-2026-11-28-onprem.md).

**1. The server** (as an administrator, once). k3s is pinned in [`versions.env`](versions.env) (`K3S_VERSION`):

```bash
sudo apt-get update && sudo apt-get install -y postgresql-16 python3-venv make git ufw
curl -sfL https://get.k3s.io | sudo INSTALL_K3S_VERSION=v1.37.2+k3s1 sh -
mkdir -p ~/.kube && sudo install -o "$USER" -m 600 /etc/rancher/k3s/k3s.yaml ~/.kube/config
```

**2. The company database.** A real password (never the laptop default), the role and database, and PostgreSQL
listening on the server's own address too, so pods can reach it. `10.42.0.0/16` is k3s's pod network:

```bash
GIFT_PG_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=')
echo "GIFT_PG_PASSWORD=$GIFT_PG_PASSWORD" > ~/.gift.env && chmod 600 ~/.gift.env
sudo -u postgres psql -c "create role gift login createdb password '$GIFT_PG_PASSWORD'" -c "create database gift owner gift"
NODE_IP=$(hostname -I | awk '{print $1}')
printf "listen_addresses = 'localhost,%s'\ntimezone = 'UTC'\n" "$NODE_IP" | sudo tee /etc/postgresql/16/main/conf.d/gift.conf
echo "host gift,model_registry gift 10.42.0.0/16 scram-sha-256" | sudo tee -a /etc/postgresql/16/main/pg_hba.conf
sudo systemctl restart postgresql
```

**3. The server's firewall.** SSH, and k3s's pod and service networks; nothing else comes in:

```bash
sudo ufw default deny incoming && sudo ufw allow 22/tcp
sudo ufw allow from 10.42.0.0/16 && sudo ufw allow from 10.43.0.0/16
sudo ufw --force enable
```

**4. The repository.** Clone it, or, where the server may not reach GitHub with your credentials, copy an archive
over SSH: on your laptop `git archive --prefix=the-portable-stack/ -o tps.tar.gz HEAD`, then
`scp tps.tar.gz server:` and `tar -xzf tps.tar.gz` on the server.

**5. The stack and the labs**, as yourself (not root), with `TARGET=k3s` on every target:

```bash
cd the-portable-stack
set -a; . ~/.gift.env; set +a              # the password, for the scripts and the cluster's secrets
make venv PYTHON=python3                   # Ubuntu 24.04 has Python 3.12; the pinned packages install on it
make up TARGET=k3s                         # 4 minutes 38 seconds on the test server; 66 seconds again
make data TARGET=k3s                       # 5 minutes 22 seconds: 433,274 customer weeks in gold, PASS=37
make train TARGET=k3s
make promote TARGET=k3s VERSION=v1 APPROVED_BY="Your Name"
make serve TARGET=k3s
make call TARGET=k3s                       # median 2.7 ms, 95th percentile 3.1 ms on the server
```

What `TARGET=k3s` changes, and nothing else:

| | On your laptop (kind, the default) | On a server (`TARGET=k3s`) |
|---|---|---|
| Kubernetes | `make up` creates a kind cluster | k3s is already there; `make up` checks it answers, with `~/.kube/config` (`K3S_KUBECONFIG`) |
| PostgreSQL | Docker Compose, container `gift-postgres` on the kind network | PostgreSQL 16 from apt, on the server; `make up` adds a Service `gift-postgres` (no selector) and an EndpointSlice to the server's address, so pods still use `gift-postgres:5432` and no pipeline or registry setting changes |
| The scripts' database | `localhost:55432` | `127.0.0.1:5432` (`GIFT_PG_HOST`, `GIFT_PG_PORT`) |
| Storage | kind's `standard` class (local-path) | k3s's `local-path` class; both are the cluster's default, so KFP's volumes need no change |
| Reaching the UIs | port-forward, or fixed ports | the NodePorts are on the server: `http://127.0.0.1:30080`, `30081`, `30082`; from your desk, `ssh -L 8080:127.0.0.1:30080 server` |
| Ingress | none | Traefik comes with k3s: [`k8s/onprem/kfp-ui-ingress.yaml`](k8s/onprem/kfp-ui-ingress.yaml) serves the KFP UI by host name. Add TLS and a login before anyone else uses it |
| `make down` | deletes the cluster, stops PostgreSQL | removes KServe's objects, the stack's cluster-wide webhooks, then its four namespaces; k3s, PostgreSQL and the data stay |

**Deploying from CI.** On a laptop and on this server, deploying stays a person's step (`make promote`, then
`make serve`). If a team wants CI to run `make serve TARGET=k3s` on the server, the usual way is a self-hosted GitHub
Actions runner inside the company network: it connects out to GitHub, so nothing on the server is opened to the
internet. How it would work, and what to lock down first, is in
[`docs/live-test-2026-11-28-onprem.md`](docs/live-test-2026-11-28-onprem.md#deploying-with-a-self-hosted-runner-the-concept-not-built).
It is described there, not built.

## Troubleshooting

The problems below all happened while building these labs.

### The KFP install fails to pull a MinIO image from gcr.io

Older KFP releases (2.4 and before) bundled MinIO from `gcr.io/ml-pipeline/minio`, an image that is no longer
there, so their pods stay in `ImagePullBackOff`. Use KFP 2.18.2, as pinned here: it bundles SeaweedFS instead. This
stack never needs MinIO.

### Pods stay Pending: Insufficient memory

`kubectl get pods -A` shows a pod `Pending`, and `kubectl describe pod` says `0/1 nodes are available: 1 Insufficient
memory`. A pipeline step asked for more memory than the Docker VM has left: a step that asked for 4 GiB never started
on a 7.5 GB VM. The steps here ask for 1 GiB and may use up to 3 GiB. Give Docker 8 GB of memory (Docker Desktop,
Settings, Resources), and stop other containers you do not need while you train.

### KServe: "more than one model file"

The model server stops with an error that it found more than one model file. The XGBoost server loads the one model
file in the folder it is given. The pipeline therefore saves the model alone in `model/serve/`, and `serve.py` points
KServe at that folder, not at `model/`, where `columns.json` also lives.

### KServe hangs downloading the model

The predictor pod stays in `Init`, and the `storage-initializer` log shows timeouts reaching `seaweedfs.kubeflow`.
KFP's network policy is blocking it. The namespace needs the label `app.kubernetes.io/part-of: kubeflow-profile`
(`kubectl get ns gift-serving --show-labels`), and the secret needs the endpoint `seaweedfs.kubeflow:8333`. The
SeaweedFS service also lists port 9000, but the policy only opens 8333. See
[How serving reaches the model file](#how-serving-reaches-the-model-file).

### My change to the model's service keeps disappearing

You edit `gift-lapse-risk-predictor` (to make it a NodePort, say), and moments later it is back as it was. KServe's
controller owns that service and puts it back to what the InferenceService says. Add your own service beside it
instead, as [`k8s/access/nodeports.yaml`](k8s/access/nodeports.yaml) does.

### kubectl fails with "x509: certificate signed by unknown authority" on Windows

Some antivirus products inspect TLS traffic on your laptop, and break kubectl's connection to kind (and `git` or
`kubectl kustomize` fetching from GitHub). Four ways round it:

- Run kubectl inside the kind node, which never crosses your laptop's network:
  `KUBECTL_VIA_NODE=1 make up`. For your own commands:
  `MSYS_NO_PATHCONV=1 docker exec gift-kfp-control-plane kubectl --kubeconfig /etc/kubernetes/admin.conf get pods -A`.
  For `make serve`, also set
  `KUBECTL="docker exec -i gift-kfp-control-plane kubectl --kubeconfig /etc/kubernetes/admin.conf"`.
- Port-forward needs kubectl on your laptop, so use fixed ports instead (`ACCESS=nodeport`), or the toolbox
  (`TOOLBOX=1`), which reaches the cluster inside Docker.
- For git, use Windows' own certificate store: `git config --global http.sslBackend schannel`.
- Or run everything from the **runner container**, below. This is the route the live test used on a laptop with
  such an antivirus.

Or ask whoever manages the antivirus to exclude `127.0.0.1`.

### Windows and antivirus: run the scripts from the runner container

Not the default path: use it only when an antivirus breaks kubectl on your laptop and the fixes above are not
enough. [`docker/runner.Dockerfile`](docker/runner.Dockerfile) is the toolbox plus bash, make, curl, the docker CLI
with Compose, kind and kubectl, at the versions in `versions.env`. It runs on the `kind` Docker network with the
Docker socket mounted, so `kind` and `docker compose` inside it drive Docker Desktop as usual, while kubectl reaches
the API server by the node's name (`gift-kfp-control-plane:6443`, from `kind export kubeconfig --internal`). That
traffic never leaves Docker, so the antivirus never sees it. From Git Bash, in the repository folder:

```bash
docker compose --profile tools build toolbox     # the toolbox first (make toolbox)
docker build -f docker/runner.Dockerfile -t the-portable-stack-runner:1 .
docker network create kind      # only if it is not there yet: kind uses it, and the runner joins it
MSYS_NO_PATHCONV=1 docker run -d --name kfp-anywhere-runner --network kind \
  -v //var/run/docker.sock:/var/run/docker.sock -v "$(pwd -W):/work" the-portable-stack-runner:1 sleep infinity
```

(In PowerShell, write `-v "${PWD}:/work"`. On Linux or macOS, `-v /var/run/docker.sock:/var/run/docker.sock` and
`-v "$PWD:/work"`.) Then run each target inside it, with fixed ports so your browser reaches the UIs without
port-forward:

```bash
docker exec -e ACCESS=nodeport -e KFP_UI_PORT=9080 -e REGISTRY_PORT=9081 -e MODEL_PORT=9082 kfp-anywhere-runner make up
docker exec kfp-anywhere-runner make data
docker exec kfp-anywhere-runner make train
docker exec kfp-anywhere-runner make promote VERSION=v1 APPROVED_BY="Your Name"
docker exec kfp-anywhere-runner make serve
docker exec kfp-anywhere-runner make call
docker exec kfp-anywhere-runner make status
```

Inside the runner, `KIND_INTERNAL=1` is set: the scripts keep the internal kubeconfig in `.run/kubeconfig`, and the
Makefile uses the runner's own Python and dbt, reaches the cluster through the NodePort services
(`gift-kfp-control-plane:30080`, `30081`, `30082`) and the database as `gift-postgres:5432`, as the toolbox does.
On your laptop, the KFP UI is at <http://localhost:9080>. `docker rm -f kfp-anywhere-runner` removes the runner; the
stack keeps running without it.

### kubectl kustomize stops with "hit 27s timeout running git checkout FETCH_HEAD"

`kubectl kustomize` can fetch a `github.com/...?ref=` folder itself, but it clones the whole repository and gives
git only 27 seconds. The KFP repository is big, and its manifests name Argo Workflows' manifests on GitHub the same
way, so on a slow disk or network the fetch misses that limit and nothing is applied. `make up` therefore fetches
KFP's `manifests/kustomize` folder with a shallow, sparse `git clone` into `.run/manifests` (once; later runs reuse
it), gives the fetches inside it 5 minutes (`&timeout=300s`, in that copy only), and builds from there. If you
follow [Step by step](#step-by-step-without-make) and see this error, run the same command again, or clone the
folder first as `make up` does.

### KFP's UI never starts: "couldn't find key signing-secret"

`ml-pipeline-ui` stays in `CreateContainerConfigError`, `kubectl -n kubeflow describe pod` says `couldn't find key
signing-secret in Secret kubeflow/ml-pipeline-ui-tensorboard-proxy`, and the Job `ml-pipeline-ui-signing-key-init-...`
is `Failed` with `DeadlineExceeded`. That Job makes the key, and KFP gives it 5 minutes. On a new cluster a dozen
images download at once, and the Job's own image (the 190 MB KFP frontend) can arrive too late. This happened on
both clean runs of the live test. `make up` deletes the failed Job and applies KFP's manifests again, which makes a
new one; by then the image is on the node, so it finishes in seconds. By hand: find the Job with
`kubectl -n kubeflow get jobs`, delete it with `kubectl -n kubeflow delete job <its name>`, and run `make up` again.

### KServe: "kserve-config-sglang-template": "can't evaluate field TrustRemoteCode"

Applying `kserve-cluster-resources.yaml` from KServe v0.21.0 ends with `admission webhook
"llminferenceserviceconfig.kserve-webhook-server.v1alpha2.validator" denied the request: ... can't evaluate field
TrustRemoteCode in type v1alpha2.LLMInferenceServiceSpec`. The release's LLM config `kserve-config-sglang-template`
uses a field that the same release's webhook does not know. It is only for serving large language models with
SGLang, which these labs never do, so `make up` applies the file without that one document (the copy it applies is
`.run/kserve-cluster-resources.yaml`). Everything else in the file, the XGBoost model server among it, goes in.

### Port 8080 is already in use

`make forward` (or a port-forward) says `unable to listen on port 8080`, or `make up` with `ACCESS=nodeport` fails
because the port is already allocated. Another program has the port; on Windows, `netstat -ano | findstr :8080`
names its process. Pick free ports and use them for every target:

```bash
export KFP_UI_PORT=9080 REGISTRY_PORT=9081 MODEL_PORT=9082
make forward
make train
```

### A canary with canaryTrafficPercent sends every call to the new version

You set `canaryTrafficPercent: 10` on the InferenceService, and all the calls go to the new version. KServe splits
traffic itself only in Serverless mode (Knative) or, from v0.21, through Gateway API routes. In Standard mode with
no ingress, as here, the field only rolls the one Deployment over to the new model: the live test measured 500 of
500 calls answered by the challenger. `make serve CANARY=v5 PERCENT=10` therefore runs the challenger as a second
InferenceService and puts a small nginx router in front of both (see [`deploy/serve.py`](deploy/serve.py)).

### The canary's calls fail with 404

KServe names each model after its InferenceService, so the challenger in `gift-lapse-risk-canary` answers at
`/v1/models/gift-lapse-risk-canary:predict`, not at the champion's path. The router renames the path for it. Before
that fix, the live test's 43 challenger calls all failed with 404, and the decision rule said ROLL BACK.



### Everything slows down, and the KFP UI restarts again and again

`ml-pipeline-ui` is in `CrashLoopBackOff` (`Container ml-pipeline-ui failed liveness probe`), `make train` stops with
`Connection refused` on port 30080, and `kube-controller-manager` restarts too. The Docker VM ran out of CPU and
memory: in the live test, building the toolbox image (`docker compose build`, 17 minutes 45 seconds) while a
training run was running pushed the load average to 106 on 12 CPUs, and every probe in the cluster timed out. Do
not build images, or run other heavy containers, while a pipeline runs. The run itself goes on inside the cluster;
the `--wait` of the pipeline scripts now keeps waiting while the API is away. If the UI stays in back-off after the
load has gone, `kubectl -n kubeflow delete pod -l app=ml-pipeline-ui` starts it at once.

### Something else

`make status` shows each part and any pod that is not running. Then `kubectl -n <namespace> describe pod <pod>` and
`kubectl -n <namespace> logs <pod>` (add `--all-containers` for KServe's init container). `make up` is safe to run
again after you fix a problem.

## Tear down

```bash
make unforward      # stop the port-forwards
make down           # delete the kind cluster and stop PostgreSQL; the data stays in its Docker volume
make purge          # the same, and delete the data volume too
```

`make down` keeps the volume `kfp-anywhere_gift-pgdata`, so the gold tables, the approval log and the registry's
records are there next time; `make up` then brings back the rest. KFP's run history and model files are inside the
cluster, so they go with it. The Compose project name is fixed as `kfp-anywhere` in `compose.yaml`, so the volume
keeps its name even if you rename this folder.

## The data layer in detail

The data layer builds the same bronze, silver and gold tables as the BigQuery books, from the same invented data, in
PostgreSQL. The gold tables are the feature tables the models train from.

| Layer | Schema | What is in it |
|---|---|---|
| Bronze | `bronze` | The raw records as they arrived, loaded by `data/load_bronze.py` |
| Silver | `silver` | Clean, deduplicated tables, built by dbt |
| Gold | `gold` | Feature tables and the training label, built by dbt |

How long each step took on a laptop (Windows 11, Docker Desktop):

| Step | Time |
|---|---|
| `pip install` | 4 to 5 minutes (dbt brings many packages) |
| `generate.py` | 1 minute 50 seconds |
| `load_bronze.py` | 1 minute 15 seconds |
| `dbt build`, first run | 2 minutes 20 seconds (12 models, 25 tests) |
| `dbt build`, run again | 25 seconds |

The second `dbt build` is quick because most models are incremental. Silver re-reads the last 3 days of bronze, so
late rows land. Gold only adds the weeks it does not have yet. After you load bronze again, use
`dbt build --full-refresh`.

### Look at the tables

```bash
docker exec -it gift-postgres psql -U gift -d gift
```

```sql
select count(*) from gold.lapse_entities;              -- 433,274
select round(avg(lapsed), 4) from gold.lapse_entities; -- 0.2242: about 1 in 5 customers lapse
select * from ml.model_approvals;                      -- every promotion: who, why, and the scores
```

Any SQL tool works too: host `localhost`, port `55432`, database `gift`, user `gift`, password `gift-dev-only`.

### The same answers as BigQuery

Every silver and gold table has the same number of rows as in BigQuery, and the same totals in every column, with one
exception:

- `support_features.avg_resolution_hours_90d`: on about 9,000 of 163,000 rows that end in exactly 5 (like 16.95),
  PostgreSQL rounds up (17.0) and BigQuery rounds down (16.9). PostgreSQL does the sum in exact decimals; BigQuery
  uses floating point, where 16.95 is stored as 16.94999... .

### From BigQuery SQL to PostgreSQL

The models are the same as in the BigQuery books, with the same names, columns and logic. Only the SQL dialect changes:

| BigQuery | PostgreSQL |
|---|---|
| `"placed"` (a string) | `'placed'` (in PostgreSQL, double quotes name a column) |
| `countif(x)` | `count(*) filter (where x)` |
| `if(x, a, b)` | `case when x then a else b end` |
| `safe_divide(a, b)` | `a / nullif(b, 0)`, and make a whole number numeric first, as `3 / 4` is 0 |
| `json_value(data, "$.event_type")` | `data ->> 'event_type'` (the bronze JSON is stored as `jsonb`) |
| `unnest(json_query_array(lines)) with offset` | `jsonb_array_elements(lines) with ordinality`, which counts from 1, not 0 |
| `qualify row_number() over (...) = 1` | the row number in an inner query, then `where copy_number = 1` outside it |
| `timestamp_sub(t, interval 90 day)` | `t - interval '90 days'` |
| `date_diff(date(a), date(b), day)` | `a::date - b::date` |
| `timestamp_millis(ms)` | `timestamptz '1970-01-01 00:00:00+00' + ms * interval '1 millisecond'` |
| `generate_date_array(...)` | `generate_series(...)` |
| `partition_by`, `cluster_by` | `indexes`, so the joins in gold stay fast |

The database runs in UTC (see `compose.yaml`), so a date always means a UTC date, as in BigQuery.

## What is in this repository

| Path | What it is |
|---|---|
| [`versions.env`](versions.env) | Every version, in one place |
| [`Makefile`](Makefile) | The short commands (`make help`) |
| [`compose.yaml`](compose.yaml) | PostgreSQL, and the optional toolbox (profile `tools`) |
| [`docker/toolbox.Dockerfile`](docker/toolbox.Dockerfile) | The toolbox image |
| [`docker/runner.Dockerfile`](docker/runner.Dockerfile) | The runner: the toolbox plus make, kind, kubectl and the docker CLI (Windows and antivirus) |
| [`requirements.txt`](requirements.txt), [`constraints.txt`](constraints.txt) | The Python packages, pinned |
| [`kind/`](kind) | The kind cluster, with and without fixed ports |
| [`scripts/`](scripts) | `up`, `down`, `status`, `forward`, `check-pins` (bash), and PowerShell wrappers |
| [`k8s/model-registry/`](k8s/model-registry) | The Model Registry on our PostgreSQL |
| [`k8s/serving/`](k8s/serving) | The serving namespace and its service account; an example of the InferenceService `make serve` writes |
| [`k8s/access/`](k8s/access) | NodePort services for the toolbox and fixed ports |
| [`k8s/onprem/`](k8s/onprem) | Chapter 25: the KFP UI through k3s's Traefik ingress (a server only) |
| [`data/`](data) | The data generator and the bronze loader |
| [`dbt/`](dbt) | The dbt project: silver and gold |
| [`pipelines/`](pipelines) | The KFP pipelines: training (Chapters 10 to 13, 22), scoring (17), drift (21) |
| [`deploy/`](deploy) | Promotion, serving, the canary router and the review (Chapters 16, 19, 20 and 22) |
| [`tools/`](tools) | Calling the served model, and helpers the labs share (`stack.py`) |
| [`labs/`](labs) | `labs/chNN` = chapter NN: the lab scripts that belong to one chapter, and expected outputs |
| [`.github/workflows/`](.github/workflows) | The checks on every pull request (Chapter 23) |
| [`docs/diagrams/`](docs/diagrams) | The diagrams in this README, as draw.io sources and PNGs |

## Licence

Apache License 2.0 (see [LICENSE](LICENSE)). The data is invented: no record describes a real person or business.
