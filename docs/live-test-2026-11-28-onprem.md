# Live test, 28 November 2026: from the laptop to an on-premises server (Chapter 25)

The same repository, moved from the laptop (kind and Docker Compose) to one plain Linux server: k3s, PostgreSQL 16
installed with apt outside Kubernetes, and no managed cloud services. A small cloud VM stood in for the company
server, approved by the author for this test, with nothing reachable from the internet. The reader's path ran
twice: **run 1** while the `TARGET=k3s` support was written, and **run 2** on a server reset to plain Ubuntu, with
the README's commands extracted from the README and run exactly as written, by a new user. Every number below is
what a command printed or a clock measured; the outputs are in [`labs/ch25`](../labs/ch25).

## The server

| | |
|---|---|
| Stand-in for | one company server in a data centre: no managed Kubernetes, no managed database, no load balancer |
| Machine | Compute Engine `e2-standard-8` (8 vCPUs, 32 GB), 60 GB `pd-balanced` disk, zone europe-west2-a, label `purpose=book4-ch25` |
| OS | Ubuntu 24.04.5 LTS, kernel 7.0.0-1018-gcp, Python 3.12.3 |
| Kubernetes | k3s **v1.37.2+k3s1** (the stable channel that day), containerd 2.3.7-k3s1, kubectl v1.37.2 with Kustomize v5.8.1 |
| Database | PostgreSQL **16.15** (Ubuntu 16.15-0ubuntu0.24.04.1), from apt, as a system service |
| Network | its own VPC `onprem-lab-vpc`, one subnet `10.60.0.0/24`, one firewall rule: TCP 22 from Google's IAP range `35.235.240.0/20` only. No other inbound rule. An ephemeral external IP for outbound image pulls only |
| How people got in | SSH through Identity-Aware Proxy (`gcloud compute start-iap-tunnel`, then `ssh` and `scp` on the tunnel), from a container on the laptop, because the laptop's antivirus breaks gcloud's TLS on Windows |
| The server's own firewall | ufw: deny incoming, allow 22/tcp, allow from the pod network `10.42.0.0/16` and the service network `10.43.0.0/16` |
| The repository | no GitHub credentials on the server (the organisation disables deploy keys): a `git archive` tarball, 4.7 MB, copied with `scp` over the IAP tunnel in 2.7 seconds (run 1) and 3 seconds (run 2), checksums equal at both ends |

## Timings

The laptop column is the laptop's live test of 27 November ([`live-test-2026-11-27.md`](live-test-2026-11-27.md)):
Docker Desktop with 7,745 MiB and 12 CPUs, through the runner container.

| Step | Laptop (kind) | Server, run 1 | Server, run 2 (README as written) |
|---|---|---|---|
| Packages (`apt-get install postgresql-16 python3-venv make git ufw`) | | 37 s | 33 s (with k3s) |
| k3s installed, node Ready | | 15 s | (in the line above) |
| The database (role, database, listen address, pg_hba) and ufw | | 4 s | 4 s |
| Repository copied (scp over IAP) | | 2.7 s | 3 s |
| `make venv` (all pinned packages, Python 3.12) | | 78 s | 2 min 6 s |
| **`make up`**, all of it | **21 min 50 s** | **4 min 38 s** | **4 min 12 s** |
| 1. the cluster | 1 min 23 s (kind create) | 0 s (check only) | 0 s |
| 2. PostgreSQL | 10 s (Compose) | 1 s (check, database, Service) | 1 s |
| 3. KFP 2.18.2 | 15 min 55 s | 2 min 19 s | 2 min 13 s |
| 4. Model Registry v0.3.18 | 52 s | 24 s | 18 s |
| 5. cert-manager v1.21.3 | 39 s | 13 s | 11 s |
| 6. KServe v0.21.0 | 2 min 49 s | 1 min 40 s | 1 min 28 s |
| 7 and 8. namespace, secrets, NodePorts | 2 s | 1 s | 1 s |
| `make up` again, on the running stack | 1 min 38 s | 66 s | |
| **`make data`** (generate, load, `dbt build`) | 7 min 48 s | **5 min 22 s** | **5 min 10 s** |
| generate | about 6 min | 3 min 28 s | 3 min 16 s |
| load bronze | 1 min 21 s | 27 s | 25 s |
| `dbt build` | 29 s (incremental) | 1 min 27 s (first build, full) | 1 min 29 s (first build, full) |
| **`make train`** | 16 min 45 s | **8 min 25 s** | **8 min 25 s** |
| `make train` again (images cached) | | 8 min 14 s | |
| `make promote` | 2 s | 2 s | 1 s |
| `make serve` | 2 min 53 s | 47 s | 50 s |
| `make call` (200 calls) | 6 s | 4 s | 4 s |

The dbt build on the server was a first build into an empty database, so every model was a full `SELECT`; on the
laptop that day it was incremental (the data was kept). The laptop's full refresh took 2 minutes 30 seconds, against
1 minute 27 seconds here.

Why `make up` was five times quicker: the images. On the laptop, KFP's 15 minutes 55 seconds were almost all image
downloads through Docker Desktop. On the server, the kubelet pulled them straight into containerd over a data-centre
network. Measured from the `Pulled` events: `kfp-visualization-server:2.18.2` (907 MB) in 1 minute 13 seconds,
`kfp-frontend` (188 MB) in 27 seconds, `seaweedfs` (283 MB) in 18 seconds, `mysql:8.4.13` (238 MB) in 24 seconds,
most others in 2 to 10 seconds. A company server behind a proxy, or one that may only pull from an internal mirror
(Harbor, Artifactory, Nexus), will be slower, and needs the mirror set in `/etc/rancher/k3s/registries.yaml`.

`make train` took half as long, and nearly the same the second time (8 minutes 25 seconds, then 8 minutes 14
seconds): its time is the steps installing their Python packages (`packages_to_install`), on every run, not images.

## The results

**The data, the same as the laptop.**

```text
10000 customers, 225,532 order records, 1,636,970 events
bronze.events_web: 1,636,970 rows in 18.5s
24 of 37 OK created sql incremental model gold.lapse_entities .................. [SELECT 433274 in 9.51s]
Done. PASS=37 WARN=0 ERROR=0 SKIP=0 NO-OP=0 REUSED=0 TOTAL=37
select count(*), round(avg(lapsed), 4) from gold.lapse_entities;   -- 433274 | 0.2242
```

**Training, the gate and the registry** (run 1, a new registry, so the first model is v1):

```text
check the data contract:   433274 rows up to 2026-08-10, lapse rate 0.224
compare with the champion: GATE PASSED: AUC 0.9114, no champion yet
register:                  registered gift-lapse-risk v1: minio://mlpipeline/v2/artifacts/gift-lapse-risk-full/5134633d-.../model
candidate gift-lapse-risk v1: test AUC 0.9114
registry: v1 is champion
approval recorded in ml.model_approvals
```

The second training run registered v2 at 0.9093, a candidate: 0.0021 below v1, inside the gate's margin. Run 2, on a new
registry again, registered v1 at 0.9115, and the same steps followed: `GATE PASSED`, champion, served.

**Calling the served model, on the server** (`make call`, through the NodePort on 127.0.0.1:30082):

| | Calls | Median | 95th percentile |
|---|---|---|---|
| Server, run 1, first | 200 | **2.7 ms** | **3.1 ms** |
| Server, run 1, again | 200 | 2.6 ms | 3.2 ms |
| Server, run 1 | 1,000 | 2.8 ms | 3.5 ms |
| Server, run 2, first call after `make serve` | 200 | 5.0 ms | 7.7 ms |
| Server, run 2, five more runs | 200 each | 3.0 to 3.3 ms | 3.7 to 4.0 ms |
| Server, run 2 | 1,000 | 2.9 ms | 3.4 ms |
| Laptop, 27 November (runner container, NodePort on the kind network) | 200 | 5.2 ms | 7.5 ms |

The call is local on both: the caller and the model are on one machine. The likely reason the server is quicker is
that less sits between them: no Docker Desktop VM and no Docker network, only the node's own kube-proxy rules. The
first call after `make serve` in run 2 was the slowest measured (5.0 ms median); every later run was 2.6 to 3.6 ms.

**Reaching the UIs.** On the server the NodePorts are on the server itself, so no port-forward is needed:
`http://127.0.0.1:30080` answered 200 in 1.4 ms. From a desk, an SSH tunnel (`ssh -L 9080:127.0.0.1:30080 -L
9081:127.0.0.1:30081`, here over the IAP tunnel): the KFP UI answered 200 in 28 to 31 ms, and the registry listed
`gift-lapse-risk` in 35 ms ([`desk-tunnel.out.txt`](../labs/ch25/desk-tunnel.out.txt)). And through Traefik, which k3s
ships: [`k8s/onprem/kfp-ui-ingress.yaml`](../k8s/onprem/kfp-ui-ingress.yaml) gave `200` and the title "Kubeflow
Pipelines" for the host name `kfp.lab.internal` in 2.5 to 5.1 ms, and `404` without it
([`ingress.out.txt`](../labs/ch25/ingress.out.txt)).

## What had to change from the laptop

| What | Why | The file or setting |
|---|---|---|
| A way to say "this is a server" | The scripts made a kind cluster and a Compose database; a server has both already, run by someone else | `TARGET=k3s` (default `kind`, which is unchanged): [`scripts/lib.sh`](../scripts/lib.sh), [`scripts/up.sh`](../scripts/up.sh), [`Makefile`](../Makefile) |
| The cluster | No kind to create. `make up` checks that k3s answers (`/readyz`) and shows the node and storage class | `scripts/up.sh` step 1; `K3S_KUBECONFIG`, default `~/.kube/config` |
| The kubeconfig | k3s writes `/etc/rancher/k3s/k3s.yaml`, readable by root only. The lab user gets a copy, mode 600. k3s's own kubectl reads that root-only file unless `KUBECONFIG` is set, even for `kubectl kustomize`, which printed "Unable to read /etc/rancher/k3s/k3s.yaml" four times in run 1's first `make up` | README step 1 (`sudo install -o "$USER" -m 600 ...`); `scripts/lib.sh` exports `KUBECONFIG` for k3s; the Makefile passes `--kubeconfig` |
| TLS to the API server | Nothing to change. The laptop's antivirus re-signs TLS and breaks kubectl from Windows (hence the runner container there); the server has no antivirus in the path, so kubectl talks to k3s directly | none |
| Where the database runs | PostgreSQL 16 from apt, a system service outside Kubernetes, as a company database would be, instead of a Compose container | README step 2; `postgresql-16` |
| How pods reach the database | On the laptop, pods resolve `gift-postgres` through the Docker network. On the server, `make up` makes a Service `gift-postgres` with no selector, and an EndpointSlice pointing at the node's address (10.60.0.2:5432). Pods still use `gift-postgres:5432`, so **no pipeline, step, dbt or registry setting changed** | `scripts/up.sh` step 2; `GIFT_PG_NODE_IP` to point elsewhere (a database on another server) |
| PostgreSQL listening and allowing pods | It listens on localhost only by default. It now listens on the node address too, and `pg_hba.conf` allows the user `gift` from the pod network 10.42.0.0/16 to the two lab databases, with a password (scram-sha-256) | `/etc/postgresql/16/main/conf.d/gift.conf`, `pg_hba.conf` |
| The time zone | Compose started PostgreSQL with `-c timezone=UTC` (dates cut at midnight UTC, as in BigQuery). The server sets it in its configuration | `timezone = 'UTC'` in `conf.d/gift.conf` |
| The password | A real one, generated on the server (`openssl rand`), in a file only the lab user can read; never the laptop's `gift-dev-only`. The scripts read it from `GIFT_PG_PASSWORD` as before | `~/.gift.env`, mode 600 |
| The role's rights | In Compose, `gift` is the database superuser. On the server it is an ordinary role with `CREATEDB` (so `make up` can make `model_registry`) and owns the database `gift` | README step 2 |
| The scripts' database address | `localhost:55432` (Compose's port) on the laptop; `127.0.0.1:5432` on the server | `GIFT_PG_HOST`, `GIFT_PG_PORT`, set by the Makefile for `TARGET=k3s` |
| The server's firewall | ufw denies inbound. With routed traffic denied (ufw's default), pods still worked once the pod and service networks were allowed: DNS, image pulls, the API server and the database were all tested from a pod before the stack went on | README step 3 |
| The network firewall | The real protection: the VPC allows TCP 22 from IAP only. A NodePort or Traefik's ports 80 and 443 are served by kube-proxy and k3s's ServiceLB rules, which are worth treating as open to the server's network whatever ufw says; this test did not try them from another machine, because nothing else was allowed in | the VPC firewall rule (a company firewall on a real server) |
| Storage class | **None needed.** kind's default class is `standard` (local-path); k3s's is `local-path`. Both are the default class, and KFP's two volumes (`mysql-pv-claim`, `seaweedfs-pvc`, 20 Gi each) name none, so they bound to `local-path` as they were | none; volumes under `/var/lib/rancher/k3s/storage` |
| Reaching the UIs | Port-forward on the laptop. On the server the NodePorts (30080, 30081, 30082) are on the server itself; from a desk, an SSH tunnel; for a team, Traefik | Makefile `KFP_HOST`, `REGISTRY`, `MODEL`, `SPLIT` for `TARGET=k3s`; `make forward` says it is not needed |
| Ingress | kind has no ingress controller. k3s ships Traefik (v3.7.15) and ServiceLB, so an Ingress works at once. KFP standalone has no login: add TLS and a login before anyone else uses it | [`k8s/onprem/kfp-ui-ingress.yaml`](../k8s/onprem/kfp-ui-ingress.yaml) (optional) |
| KServe's ingress setting | Unchanged: `disableIngressCreation: true` still holds, because the model is reached through its Service, not a host name | none |
| Image pulls | Docker Desktop's VM on the laptop; straight into k3s's containerd on the server, much quicker (above). An air-gapped server needs a mirror | `/etc/rancher/k3s/registries.yaml` (not needed here) |
| Python | The server has Python 3.12.3; the labs were pinned on 3.11. Every pin in `requirements.txt` and `constraints.txt` installed on 3.12 (`pip check`: no broken requirements), and the pipelines' steps run their own Python 3.11 images anyway | `make venv PYTHON=python3` (new `PYTHON` setting in the Makefile; Ubuntu has no `python` command) |
| Memory | 8 GB is the laptop's minimum. Here 32 GB: the whole stack idled at about 4.6 GB used, `kubectl top node` showed 4.1 to 4.8 GiB through a training run, and no pod waited in `Pending` for memory. See the next section for one spike | none; a 16 GB server is plenty |
| Disk | After two training runs: 37 GB of the 58 GB root used; k3s 30 GB (containerd's images were 11 GB after `make up`; the rest is the steps' writable layers and the volumes), PostgreSQL 2.5 GB. The laptop's README asks for about 15 GB free | give a server at least 60 GB; clean old step pods (KFP's run garbage collection) |
| `make down` | On the laptop it deletes the cluster and stops the database. On a server both belong to the company, so it removes only the stack: KServe's own objects first, then the stack's cluster-wide webhooks, then its four namespaces. k3s, PostgreSQL and the data stay (see the problems below) | `scripts/down.sh` |
| `make status` | Showed Docker containers; on the server it shows the PostgreSQL service and the k3s node | `scripts/status.sh` |
| The k3s version pin | One more pin, checked like the others | `K3S_VERSION` in [`versions.env`](../versions.env); `make check` checks the README's install line |

What did **not** change: `pipelines/*.py`, `dbt/`, `data/`, `deploy/*.py`, `tools/`, `k8s/serving`,
`k8s/model-registry` (it still names `POSTGRES_HOST=gift-postgres`), `k8s/access`, and the KFP, registry,
cert-manager and KServe manifests and versions.

## Problems found, and fixed

| Problem | Seen in | Fix |
|---|---|---|
| `kubectl kustomize` printed `Unable to read /etc/rancher/k3s/k3s.yaml, please start server with --write-kubeconfig-mode` four times in the first `make up`. k3s's kubectl falls back to its root-only file when `KUBECONFIG` is not set, even for a command that needs no cluster | run 1 | `scripts/lib.sh` exports `KUBECONFIG` for `TARGET=k3s`; gone in `make up` again and in run 2 |
| `make lint` failed on the server: ruff checked `.run/manifests/.../sync.py`, KFP's upstream code that `make up` fetches. `.run/` is in `.gitignore`, but a copy made with `git archive` has no `.git` folder, and ruff then does not read `.gitignore` | run 2 | `extend-exclude = [".run"]` in [`ruff.toml`](../ruff.toml); the retest's `make lint` printed `All checks passed!` |
| `make down TARGET=k3s` (namespaces only) left `gift-serving` and `kserve` stuck in `Terminating`. The InferenceService's finalizer and the 12 `LLMInferenceServiceConfig` objects' finalizers need KServe's controllers, which went with their namespace; and KServe's cluster-wide webhooks then refused to delete anything they guard (`failed calling webhook "llminferenceserviceconfig.kserve-webhook-server.v1alpha2.validator": ... service "llmisvc-webhook-server-service" not found`). KFP's `cache-webhook-kubeflow` was left behind too | run 2 | `scripts/down.sh` now goes in four steps: the InferenceServices (while KServe's controller can remove their finalizer); every webhook configuration whose service is in `kserve`, `cert-manager` or `kubeflow`; the LLM configs (a first try deleted them before the webhooks, and KServe's own webhook refused: `well-known config kserve/kserve-config-llm-decode-template cannot be deleted`); then the namespaces, waiting. On a whole stack with a served model: 55 seconds, all four namespaces gone, no webhook configuration left, 433,274 rows and both approvals still in PostgreSQL. Run again on nothing: 4 seconds, exit 0 ([`retest-down.out.txt`](../labs/ch25/retest-down.out.txt)) |
| One `make status` showed the InferenceService `READY False` at 03:12, two minutes after it was served, while calls 20 seconds earlier had all answered | run 2 | Not seen again. In the retest the InferenceService was watched every 10 seconds for 3 minutes after `make serve`, with 50 calls each time: `IngressReady`, `PredictorReady` and `Ready` were `True` all 18 times, and every call answered (median 3.0 to 3.6 ms). The one `False` was not reproduced, and nothing failed while it showed |

## Memory while training

A sampler logged the server's memory every 10 seconds through run 1's second training run
([`run1-train-resources.out.txt`](../labs/ch25/run1-train-resources.out.txt)). `kubectl top node` stayed between 4.1
and 4.8 GiB, and the node's CPU peaked at 2.7 cores (33%). But `free -m` showed "used" climbing from 4.7 GB to
15.9 GB for about 40 seconds, during the extract step (02:39:35 to 02:41:14), and back to 5.1 GB ten seconds later.
No process was that big. Run 2 logged `/proc/meminfo` every 5 seconds to see what it was
([`run2-memory.out.txt`](../labs/ch25/run2-memory.out.txt)). The same climb came at the start of training, from
4.4 GB to 18.3 GB "used" over 50 seconds (03:01:52 to 03:02:41), about 1.3 GB every 5 seconds, then straight back to
4.4 GB. At its top, every process together held 3,096 MiB (`AnonPages`), and everything the kernel accounts for
(processes, slab, page tables, kernel stacks, shared memory) 3,512 MiB. **The other 14.7 GB belonged to no process
and to no cache.** PostgreSQL's processes stayed at 291 MB, k3s at 1.7 GB, MySQL at 487 MB. The VM has the
`virtio_balloon` driver with free page hinting (feature bit 3), which takes free pages for a moment to report them to
the hypervisor; that is the likely cause, and a physical server has no balloon. The real figures for sizing are the
others: processes peaked at 4,610 MiB (during data generation), and no pod waited in `Pending` for memory in either
run. A 16 GB server leaves room; the laptop's 8 GB is the floor.

## Deploying with a self-hosted runner: the concept, not built

In this test, and in the book, deploying stays a person's approved step: someone who can log in to the server runs
`make promote` and then `make serve`. Here that person came in over SSH through IAP. Some teams want CI to do the
`make serve` part after the approval. GitHub's hosted runners cannot do it, because they are on the internet and the
server is not. The usual answer is a **self-hosted runner inside the company network**. This test did not register
one, and nothing here builds one. This is how it would work.

**How the runner talks to GitHub.** The runner is a small agent (`actions/runner`) that you install on the server, or
better on a separate build machine in the same network. It opens an **outbound** HTTPS connection to GitHub (port 443)
and long-polls for jobs. GitHub never connects in. So no firewall rule changes: on this server the VPC firewall
still allows only IAP SSH, and ufw still allows only SSH and the pod networks. The runner needs outbound access to
`github.com`, `api.github.com`, `*.actions.githubusercontent.com` and the package hosts the job downloads from. A
company proxy can carry that.

**What a deploy job would look like** (an example for the book; it is not in `.github/workflows/`, so it never runs):

```yaml
# .github/workflows/deploy-onprem.yml  (example only)
name: deploy to the on-premises server
on:
  workflow_dispatch:
    inputs:
      version: {description: "the registry version to serve, for example v3", required: true}
jobs:
  serve:
    runs-on: [self-hosted, linux, onprem]   # only the runner with the label onprem picks this up
    environment: onprem                     # required reviewers: the job waits until a named person approves it
    concurrency: onprem-serving             # one deploy at a time
    steps:
      - uses: actions/checkout@v7           # uses the job's own short-lived GITHUB_TOKEN: no deploy key needed
      - run: make serve TARGET=k3s
      - run: make call TARGET=k3s CUSTOMERS=50
```

The approval moves from "a person runs the command" to "a person approves the job in GitHub". The promotion itself
(`make promote`, which writes `ml.model_approvals`) stays a person's step either way.

**What to lock down before you register one:**

- **Private repositories only.** A self-hosted runner on a public repository runs code from anyone's pull request
  from a fork. Keep it on this private repository, and allow fork pull requests to run nothing.
- **Its own user and its own Kubernetes identity.** Run the runner as a dedicated unprivileged user (say
  `gh-runner`), never root, with no sudo. Give it a kubeconfig for a ServiceAccount that can only change the
  serving objects in `gift-serving` (InferenceServices, Deployments, Services, ConfigMaps), with no rights in
  `kubeflow`, `kube-system` or cluster-wide. The admin kubeconfig from k3s (`/etc/rancher/k3s/k3s.yaml`) stays out
  of its reach.
- **Ephemeral runners.** Register with `--ephemeral`, so each runner takes one job and is then removed. A job cannot
  leave something behind for the next one.
- **The environment gate.** The `onprem` environment with required reviewers is where the person's approval lives,
  and only the `main` branch may deploy to it.
- **Secrets.** The job needs no database password: `make serve` only reads the registry. Keep it that way; if a job
  ever needs a secret, put it in the `onprem` environment's secrets, not in the repository.
- **Registration.** The runner is registered once with a short-lived registration token, by an organisation or
  repository admin. That is separate from deploy keys, which this organisation disables and the runner does not use.

**The other route, with no runner at all:** a person with SSH access runs the two commands, as in this test. For one
server and a few deploys a month, that is simpler and leaves nothing running.

## Cost

From the Cloud Billing Catalog API, list prices in US dollars for europe-west2 (London):

| Item | List price | Per hour |
|---|---|---|
| E2 vCPU, 8 of them | $0.0281037 per vCPU hour | $0.2248 |
| E2 memory, 32 GiB | $0.00376602 per GiB hour | $0.1205 |
| Balanced persistent disk, 60 GiB | $0.12 per GiB month (730 hours) | $0.0099 |
| Ephemeral external IP on a standard VM | $0.005 per hour | $0.0050 |
| IAP TCP forwarding | no charge | 0 |
| Image pulls, the archive and the outputs | inbound traffic is free; outbound was a few MB | about 0 |
| **The server** | | **$0.3602** |

The VM ran from 02:03:22 to 03:40:50 UTC (the API's insert and delete operations): **1 hour 37 minutes 28 seconds**,
1.624 hours. At $0.3602 an hour that is **about $0.59**: $0.561 for the vCPUs and memory, $0.016 for the disk and
$0.008 for the address. The VPC, the subnet and the firewall rule cost nothing. That covers both runs, the retest and
the waits between them; the reader's path alone (run 2, from plain Ubuntu to a served model) took 21 minutes 25
seconds, about $0.13 of server time.

On a real company server the comparison is the server you already have: at its busiest this stack used 2.7 of the 8
vCPUs (`kubectl top node`, while a step ran), and its processes under 5 GB of memory.

## Teardown

Deleted from the tools container, in order, between 03:39:51 and 03:41:36 UTC: the VM `onprem-server` (its disk went
with it: auto-delete), the firewall rule `onprem-lab-allow-iap-ssh`, the subnet `onprem-lab-subnet` and the VPC
`onprem-lab-vpc` ([`teardown.out.txt`](../labs/ch25/teardown.out.txt)). Then, from the Compute Engine API:

```text
$ gcloud compute instances list --filter=labels.purpose=book4-ch25     Listed 0 items.
$ gcloud compute disks list --filter=labels.purpose=book4-ch25         Listed 0 items.
$ gcloud compute instances list                                        Listed 0 items.
$ gcloud compute disks list                                            Listed 0 items.
$ gcloud compute firewall-rules list                                   (none)
$ gcloud compute networks subnets list                                 Listed 0 items.
$ gcloud compute networks list                                         Listed 0 items.
$ gcloud compute addresses list                                        Listed 0 items.
$ gcloud compute routers list                                          Listed 0 items.
```

Nothing labelled `purpose=book4-ch25` remains (only the VM and its disk could carry the label: Compute Engine networks,
subnets and firewall rules take no labels, so they were checked by name and by listing everything), and the project
is back to having **no VPC**. The project's SSH keys are as before the test: `gcloud compute ssh` first added the
lab's key to the project's metadata, and two minutes later it was moved to the instance (with
`block-project-ssh-keys`) and the project's metadata put back to its one original key. A search across all resource
types with Cloud Asset Inventory was not possible: that API is disabled in the project, and was left disabled.

On the laptop: the tools container was removed, and with it the SSH key it made; the local kind cluster, the
laptop's containers, CVAT and Nuclio were not touched.
