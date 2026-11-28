# Live test, 27 and 28 November 2026: the labs of Chapters 14 to 24

The labs after serving, built and run live on the same laptop stack as [the first live test](live-test-2026-11-27.md):
kind cluster `gift-kfp`, PostgreSQL `gift-postgres`, KFP 2.18.2, Model Registry v0.3.18, cert-manager v1.21.3,
KServe v0.21.0, with v4 the champion. Every target ran from the runner container (`docker exec kfp-anywhere-runner
make ...`), because the laptop's antivirus breaks kubectl from Windows. Every number below is what the commands
printed; the full outputs are in `labs/chNN/*.out.txt`.

## The lab folders now follow the book's chapters

The book's outline was renumbered. The two lab folders moved with `git mv`: `labs/ch09` (promotion) is now
[`labs/ch16`](../labs/ch16), and `labs/ch10` (serving) is now [`labs/ch19`](../labs/ch19). The chapter numbers in the
scripts' headers, the README's lab table, the data-flow diagram (re-exported from draw.io) and the comments in
`k8s/` changed to match. `labs/chNN` is chapter NN.

## The laptop

| | |
|---|---|
| Docker | Docker Desktop, 7,745 MiB of memory, 12 CPUs (the same as the first live test) |
| Other containers | CVAT and Nuclio were running throughout, about 300 MiB; they were not touched |
| New Python packages | `xgboost-cpu==2.1.4` and `scikit-learn==1.6.1` (with scipy 1.17.1, joblib 1.6.0, threadpoolctl 3.8.0), for the explain lab; pinned in `requirements.txt` and `constraints.txt` |

## Chapter 14: explaining the champion (`make explain`)

[`labs/ch14/explain.py`](../labs/ch14/explain.py) asks the registry for the champion and where its files are, reads
`model.bst` and `columns.json` through the KFP UI's artifact download (`/artifacts/get?source=minio&...`), reads the
test weeks from PostgreSQL with the pipeline's own SQL, and computes TreeSHAP values with XGBoost
(`pred_contribs=True`).

- v4, 90,733 test rows, test AUC **0.9098** (the same as the registry says); reading and explaining took 236.5 s,
  nearly all of it reading 433,274 rows from PostgreSQL.
- The SHAP values add up to the model's log-odds for every row (largest difference 6.2e-06): the explanation is
  exact, not an estimate.
- Drivers: `sessions_30d` 0.964, `days_since_last_order` 0.394, `email_opt_in` 0.312, `orders_lifetime` 0.240,
  `days_since_last_visit` 0.234. Book 2's champion had the same top three (1.000, 0.395, 0.307).
- One customer, risk 0.98 on 2026-08-10: `days_since_last_order` +1.10 (323 days), `tenure_days` +0.89,
  `sessions_30d` +0.86 (no sessions); lapsed: yes.
- AUC by country: Netherlands is the weakest slice, **0.8829** (2,855 rows), against 0.9098 for the UK; Book 2 found
  the same slice weakest (0.8790). By tier: gold 0.9193, bronze 0.8727, silver 0.8592.

## Chapter 17: batch scoring (`make score`)

[`pipelines/scoring_pipeline.py`](../pipelines/scoring_pipeline.py): find the champion in the registry, then one step
reads its model file and this week's active customers from PostgreSQL, scores them and writes
`ml.weekly_at_risk` (call at 0.7 or more, email from 0.4 to 0.7), with the model version and the run id on every row.

- Week 2026-11-09, 8,400 active customers, scored by v4: **call 1,795** (average risk 0.823), **email 922** (average
  risk 0.559). Book 2's list for the same week: call 1,798, email 928.
- The run took 7 minutes 34 seconds; the second run, 9 minutes 7 seconds (most of it each step installing its
  packages). The second run replaced the first run's rows: one run id, 2,717 rows, no customer twice.

Fixes on the way (both are now in the pipeline's docstring):

1. **A KFP importer cannot take its address from another step.** The first design imported the champion's model
   with `dsl.importer(artifact_uri=<the find step's output>)`, so the run's lineage would show the model as an
   input. KFP 2.18 failed: `failed to create MLMD artifact from ImporterSpec: error resolving artifact URI: parent
   DAG does not have input parameter`.
2. **Nor from inside a nested pipeline.** The importer moved into a small inner pipeline, with the address as that
   pipeline's input. The importer then ran, but the next step failed: `failed to resolve input artifact model ...
   cannot find producer task "importer_14"`. So the scoring step reads the model file itself, through the KFP UI's
   artifact service inside the cluster, and records the model version and address on its output and on every row.

## Chapter 20: a canary, 500 calls and a written rule

The challenger: `make train MAX_DEPTH=4 LEARNING_RATE=0.2` registered **v5** (test AUC 0.9102, 86 trees) in 32 minutes
21 seconds (it shared the laptop with the explain lab). `make review` against v4: gold -0.0005, silver +0.0018,
bronze +0.0043 ([`labs/ch20/review_challenger.out.txt`](../labs/ch20/review_challenger.out.txt)).

**1. KServe's `canaryTrafficPercent` in Standard mode sends everything to the challenger.** `make serve CANARY=v5
PERCENT=10`, as `deploy/serve.py` then wrote it, set `canaryTrafficPercent: 10` on the one InferenceService. KServe
rolled the predictor's Deployment over to v5 and stopped the v4 pod; the status recorded no traffic split. Of 500
calls, **500 were answered by v5** (median 6.2 ms), as the pod's request log confirmed
([`canary_in_standard_mode.out.txt`](../labs/ch20/canary_in_standard_mode.out.txt)). KServe splits traffic only in
Serverless mode (Knative) or, from v0.21, through Gateway API routes; this stack has neither.

**Fix: a split router.** [`deploy/serve.py`](../deploy/serve.py) `--canary` now leaves the champion's
InferenceService as it is, and adds a second InferenceService (`gift-lapse-risk-canary`) and a small nginx router
(`nginx:1.27.4-alpine`, 16 MiB request) that sends 10% of calls, chosen at random by request id, to the challenger,
and names the version in a response header, `X-Model-Version`. All of it is labelled `gift/part=canary`; `make serve`
without `CANARY` deletes it, which is the rollback. The router answers on NodePort 30083.

**2. The first router run: 43 failed calls, and the rule said ROLL BACK.** KServe names a model after its
InferenceService, so the challenger answers at `/v1/models/gift-lapse-risk-canary:predict`; the router sent the
champion's path, and all 43 challenger calls got 404 ([`canary_report_404.out.txt`](../labs/ch20/canary_report_404.out.txt)).
The decision rule failed the split check (0.0%, 43 failed calls) and said ROLL BACK, which is what it is for. The
router now renames the path for the challenger.

**3. The run that counts** (`make canary-report`, [`canary_report.out.txt`](../labs/ch20/canary_report.out.txt)), with
three witnesses that agree on every call:

| | v4 (champion) | v5 (challenger) |
|---|---|---|
| Calls, by the `X-Model-Version` header | 451 | 49 |
| Calls, by matching each score to the two models' own scores | 451 (90.2%) | 49 (9.8%) |
| Requests in each predictor pod's log | 451 | 49 |
| Latency median, 95th percentile | 5.7 ms, 8.2 ms | 6.0 ms, 9.4 ms |
| Average risk of the customers it answered | 0.272 | 0.270 |

Failed calls 0, unmatched answers 0; header and score name the same version for 500 of 500 calls.

The rule, written in the script before the test: (1) challenger share 5% to 15% and no failed call: **9.8%, PASS**;
(2) median latency at most 20% (or 2 ms) above the champion's: **6.0 ms against a limit of 7.7 ms, PASS**; (3) test
AUC not below the champion's by more than 0.005: **0.9102 against 0.9098, PASS**; (4) on the same customers, the
action (call, email, none) changes for at most 10%: **6.8%, PASS**. Decision: **PROMOTE v5 (a person runs make
promote)**.

The promotion is a person's decision, so the test ended with the rollback instead: `make serve` (6.4 seconds) deleted
the challenger, the router and their services, and `make call` then gave v4 on 100%: 200 calls, median 7.3 ms, 44 to
call, 19 to email ([`rollback.out.txt`](../labs/ch20/rollback.out.txt)). v4 stays the champion.

## Chapter 21: drift (`make drift`, `make drift-broken`, `make drift-schedule`)

[`pipelines/drift_pipeline.py`](../pipelines/drift_pipeline.py) compares this week's active customers with the
training weeks (before 2026-04-06), input by input, in SQL: Jensen-Shannon divergence (base 2) over ten equal-width
buckets of the training range for numbers, L-infinity for categories, the measures Vertex AI Model Monitoring uses.
Scores go to `ml.drift_reports`; anything above 0.1 raises one row in `ml.drift_alerts`.

Week 2026-11-09, 8,400 customers against 279,898 training rows (run in 2 minutes 17 seconds):

| Input | Here | Book 2 (Vertex AI) |
|---|---|---|
| `tenure_days` | **0.387** | 0.387 |
| `loyalty_tier` | **0.256** | 0.256 |
| `open_tickets` | 0.000 | 0.310 |
| `email_opt_in` | 0.081 | below 0.1 |
| everything else | 0.073 or less | below 0.1 |

Two of Book 2's three drifted inputs match to three decimals. `open_tickets` does not: here 1.24% of training rows
and 1.51% of this week's have an open ticket (0, 1 or 2 tickets in all), so no histogram can make that 0.31. Vertex
AI's figure for it could not be reproduced from the data; the difference stays as measured. One alert row: 2 inputs,
worst `tenure_days` 0.387.

**Broken tracking** (the six web inputs zeroed this week): 7 inputs above 0.1, alert raised: `active_days_30d` 0.247,
`sessions_30d` 0.177, `add_to_cart_30d` 0.171, `product_views_30d` 0.154, `searches_30d` 0.112; `sessions_7d` 0.086
stayed below the threshold, because many training weeks already have no session in 7 days. Vertex AI gave 1.000 for
all six; how it buckets an input that is all zeros is not documented, and the SQL here keeps one documented method.

Fix on the way: **the first broken-tracking run found no web drift at all.** It zeroed the web inputs on the training
rows as well as this week's, so both sides matched. The zeroing now applies to this week only; the faulty run's 22
report rows and its alert row were deleted from the tables
([`broken_tracking_first_try.out.txt`](../labs/ch21/broken_tracking_first_try.out.txt) keeps what it printed).

The weekly schedule: a KFP recurring run `gift-weekly-drift`, cron `0 0 6 * * 1` (06:00 UTC on Mondays; KFP's cron
has seconds first), max concurrency 1, created and paused at once: status `DISABLED`. (The first one was created from
the pipeline compiled before the fix, so it was deleted and created again.)

## Chapter 22: retraining with a person in the loop

- `make retrain-schedule`: recurring run `gift-lapse-risk-weekly-retrain`, cron `0 0 5 * * 1`, max concurrency 1,
  status `DISABLED`. Both recurring runs are paused.
- One manual run of the same pipeline, `make train`: run `2beebe06-...` **SUCCEEDED** and registered **v6**
  (candidate, test AUC 0.9098), in 43 minutes 15 seconds (00:21:37 to 01:04:52 UTC). It was slow because the laptop
  was overloaded at the time (see below): the contract check took 12 minutes and the extract 20.
- `make train` itself stopped after 20 minutes with `Connection refused` on port 30080, while the run carried on in
  the cluster. Cause: the toolbox image was being rebuilt at the same time (`docker compose build`, 17 minutes 45
  seconds); the load average in the Docker VM reached 106 on 12 CPUs, probes timed out everywhere, and
  `ml-pipeline-ui` (which carries the KFP API on port 30080), `kube-controller-manager`,
  `ml-pipeline-scheduledworkflow` and `kserve-controller-manager` restarted. When the build ended, everything came
  back by itself except `ml-pipeline-ui`, left in back-off until its pod was deleted. Fixes: `pipelines/*.py --wait`
  now keeps waiting through such an outage (`wait_for` in `lapse_pipeline.py`), and the README's Troubleshooting says
  not to build images while a pipeline runs ([`manual_run.out.txt`](../labs/ch22/manual_run.out.txt),
  [`manual_run_result.out.txt`](../labs/ch22/manual_run_result.out.txt)).
- `make review` ([`deploy/review.py`](../deploy/review.py)) prints champion against candidate per tier, from the
  registry (versions, stage, the run id) and the run's own metrics in ML Metadata
  ([`review.out.txt`](../labs/ch22/review.out.txt)):

| | v4 (champion) | v6 (candidate) | change |
|---|---|---|---|
| test AUC | 0.9098 | 0.9098 | +0.0000 |
| gold | 0.9193 | 0.9192 | -0.0001 |
| silver | 0.8592 | 0.8597 | +0.0005 |
| bronze | 0.8727 | 0.8734 | +0.0007 |
| precision, recall | 0.7507, 0.7152 | 0.7465, 0.7139 | -0.0042, -0.0013 |
| trees (depth 6, learning rate 0.1) | 153 | 174 | |

  Same data, same settings, a few rows in another order: the same AUC to four places. Nothing to gain, so nothing
  was promoted; v4 stays the champion, and the review is the record of looking.

The run metrics come from KFP's ML Metadata store, which standalone KFP 2.18 exposes through no API that returns a v2
run's metrics, so `tools/stack.py` reads them from KFP's MySQL (`metadb`) through `kubectl exec`.

## Chapter 23: CI/CD and GitOps

> **Decision after this test (2026-11-28):** Argo CD was removed from the stack and the repository. Book 4 keeps CI in
> GitHub Actions and leaves deploying as a person's approved step (`make promote`, `make serve`); pull-based GitOps
> is explained in Chapter 23 as an option for larger teams, not built. The notes below record what was tried.

**The repository.** `gh repo create fluxorsoft/the-portable-stack --private`, then `git push`: the history went up as
it was. (On this laptop git needs Windows' certificate store, `http.sslBackend=schannel`, set for this repository
only, because the antivirus inspects TLS.)

**The checks** ([`.github/workflows/checks.yml`](../.github/workflows/checks.yml)): ruff, compile every pipeline, `dbt
parse`, shellcheck (0.11.0 on GitHub's runner) and `docker compose config`, on every pull request and push to main.

- On main: **passed in 40 seconds** ([`ci_main.out.txt`](../labs/ch23/ci_main.out.txt)).
- Pull request #1, a deliberate typo (`dsl.PIPELINE_JOB_ID_PLACEHOLDR` in the scoring pipeline): ruff passed (an
  attribute, not a name), and **the compile step failed in 23 seconds**: `AttributeError: module 'kfp.dsl' has no
  attribute 'PIPELINE_JOB_ID_PLACEHOLDR'. Did you mean: 'PIPELINE_JOB_ID_PLACEHOLDER'?`. The later steps were
  skipped. The pull request was closed, not merged, and its branch deleted
  ([`ci_pr_typo.out.txt`](../labs/ch23/ci_pr_typo.out.txt)).

**Argo CD** (`make gitops`, [`scripts/gitops.sh`](../scripts/gitops.sh), pinned as `ARGOCD_VERSION=v3.6.3` in
`versions.env`, the newest stable release). Memory allowed it: all seven Argo CD pods together used **349 MiB** (the
application controller 224 MiB), next to the whole stack, and nothing waited in Pending. The Application
[`k8s/gitops/application.yaml`](../k8s/gitops/application.yaml) points at `k8s/serving` on main over SSH, with
automated sync (no prune, no self-heal, server-side apply). `k8s/serving` now also holds the champion's
InferenceService, written by `deploy/serve.py`, so a merged pull request is what changes the served model.

**Not done: the sync itself.** The read-only deploy key could not be added:
`gh repo deploy-key add` answered `HTTP 422 ... Deploy keys are disabled for this repository`, because the
organisation fluxorsoft does not allow deploy keys (`deploy_keys_enabled_for_repositories: false`). Changing an
organisation-wide security setting is the owner's decision, so it was left as it is. Argo CD therefore shows
`Unknown` with `ssh: handshake failed: ssh: unable to authenticate` (it reached GitHub; it had no key GitHub would
accept) ([`gitops_status.out.txt`](../labs/ch23/gitops_status.out.txt)). To finish it: allow deploy keys for the
organisation (Settings, Member privileges), then `gh repo deploy-key add .run/gitops/id_ed25519.pub -R
fluxorsoft/the-portable-stack --title "argocd gift-kfp"`; the key pair and the repository secret are already in place,
and the Application syncs within its 3-minute poll. Then merge a change to `k8s/serving` (for example `maxReplicas: 3`)
and watch it arrive.

Fixes on the way: `kubectl get application` found KFP's own `applications.app.k8s.io`, not Argo CD's, so the script
waited 5 minutes for nothing; it now names `applications.argoproj.io`. `scripts/up.sh` now applies only
`k8s/serving/namespace.yaml`, so a new cluster does not try to serve a model before there is one. The runner image
gains `openssh-client` (for `ssh-keygen`).

## Chapter 24: running it yourself

**Lineage** (`make lineage`, [`labs/ch24/lineage.py`](../labs/ch24/lineage.py)), seven links, each from a record the
stack kept itself: champion v4 (registry id 5) and its files; the approval row in `ml.model_approvals`; KFP run
`3b11d58d-...`, 22:24 to 22:41 UTC, with every setting (3 given, 6 defaults); its extract artifact in ML Metadata,
433,274 rows up to 2026-08-10, and its file; the exact SQL from the run's own pipeline spec, reading five gold
tables; the same query today: **433,274 rows, the same**; and forward, the weekly list it scored (2,717 customers,
run `a64711cc-...`). Fix on the way: a run whose pipeline uses Kubernetes settings returns its spec wrapped as
`{"pipeline_spec": ..., "platform_spec": ...}`.

**Backups and a restore test** (`make backup`, [`labs/ch24/backup.sh`](../labs/ch24/backup.sh)), 2 minutes 42
seconds in all, into `.run/backups/<time>/` ([`backup.out.txt`](../labs/ch24/backup.out.txt)):

| What | Tool | Size | Time | Restore test |
|---|---|---|---|---|
| PostgreSQL `gift` | `pg_dump --format=custom`, run in the database container (version 16, the server's) | 166 MB | 44 s | restored into `restore_test_gift` in 54 s: 19 tables, 7,389,459 rows, every count the same |
| PostgreSQL `model_registry` | the same | 45 KiB | under 1 s | restored in 2 s: 16 tables, 184 rows, every count the same |
| `mlflow` | none: this stack has no MLflow | | | |
| KFP's MySQL: `mlpipeline`, `metadb`, `cachedb` | `mysqldump --single-transaction` in the mysql pod | 3.5 MB | 3 s | `metadb` restored into a scratch MySQL database in 3 s: 15 tables, 1,071 rows, every count the same |

The scratch databases are dropped afterwards. Not backed up: SeaweedFS, which holds the model files; a model you
must keep is one you can train again from the same data and settings (or, on a cloud, object storage with
versioning).

The first restore test reported `RESTORE DIFFERS` for `model_registry` ([`backup_first_try.out.txt`](../labs/ch24/backup_first_try.out.txt)),
for two reasons in the test, not in the backup: the registry's tables have capitals in their names (`Artifact`,
`Context`), so the counting query needed `quote_ident`; and its two materialized views (`artifact_property_options`,
`context_property_options`) had 0 rows in the original, never refreshed, and 2 and 14 in the copy, because
`pg_restore` refreshes them. They are derived data, so the comparison now covers tables only.

**Upgrades** (`make upgrades`, [`labs/ch24/upgrades.sh`](../labs/ch24/upgrades.sh), which compares each pin with
GitHub's releases by version number, not by date). Nothing was upgraded.

| Part | Pinned | Newest stable | What an upgrade involves |
|---|---|---|---|
| KFP | 2.18.2 | 2.18.2 | Nothing newer. 2.18.2's notes: the next 2.18 release removes the legacy visualization service; the KFP 3.0 development branch removes the shared ML Metadata service, which `make review` and `make lineage` read here, so those two scripts will need KFP's new task and artifact APIs. Back up the MySQL database first (it holds runs, recurring runs and ML Metadata). |
| Model Registry | v0.3.18 | v0.3.18 | Nothing newer. The project's repository is now `kubeflow/hub`. Alpha: read each release's notes for schema changes; its records are in our PostgreSQL (`model_registry`), so back that up first. |
| KServe | v0.21.0 | v0.21.0 | Nothing newer. v0.21.0 added canary splitting for Standard mode through Gateway API routes, the route to drop the nginx router later. CRDs first (`kserve-crds.yaml`, server-side), then the controller; InferenceServices stay. |
| cert-manager | v1.21.3 | v1.21.3 | Only a pre-release, v1.22.0-alpha.0. |
| kind | v0.27.0 | **v0.33.0** | Six releases behind. A new kind means a new node image and a new cluster (`make down`, `make up`); the data survives in PostgreSQL, KFP's runs and model files do not. |
| Argo CD | v3.6.3 | v3.6.3 | Installed in this test. |

**What the laptop stack costs** (`make cost`, [`labs/ch24/cost.py`](../labs/ch24/cost.py)): no money, but memory, CPU
and disk ([`cost.out.txt`](../labs/ch24/cost.out.txt) idle,
[`cost_while_training.out.txt`](../labs/ch24/cost_while_training.out.txt) during a training step).

| | Idle (v4 served, Argo CD installed) | During a training step |
|---|---|---|
| The kind node (the whole cluster) | 4,175 MiB (4.175 GiB), CPU 45% of one core | 4,513 MiB, CPU 738% |
| PostgreSQL | 149 MiB | 185 MiB |
| All three stack containers (with the runner) | 4,442 MiB, 57% of Docker's 7,745 MiB | 5,021 MiB, 65% |
| Inside the node: kube-system / kubeflow / argocd / gift-serving | 1,853 / 1,069 / 291 / 171 MiB | 1,889 / 1,257 / 277 / 173 MiB |
| Memory the pods asked for (requests) | 4,420 MiB of 7,745 MiB (57%) | 4,676 MiB (60%) |
| Disk | images on the node 20.8 GiB; the database volume 2.59 GB; one backup 166 MB | |

What decides whether a pipeline step starts is the requests column, not what is in use: with 57% asked for, a step
asking for 1 GiB starts, and two at once still fit. The cost in money is zero; the cost in laptop is about 4.4 GB of
memory all the time, and a 12-CPU laptop that is busy while a pipeline runs.

## Kept running at the end

- The champion **v4 is served on 100%** (`gift-lapse-risk`, Ready; no canary objects left; `make call` after the
  rollback: 200 calls, median 7.3 ms).
- The registry: v1 to v3 retired, v4 champion, v5 and v6 candidates.
- Two KFP recurring runs, both paused: `gift-weekly-drift` and `gift-lapse-risk-weekly-retrain`.
- Argo CD v3.6.3 installed with the Application `gift-serving`, waiting for a deploy key (see Chapter 23).
- The runner container recreated from the rebuilt image (`the-portable-stack-runner:1`, now with xgboost-cpu,
  scikit-learn and openssh-client); the toolbox image rebuilt from the new `requirements.txt` and `constraints.txt`.
- `make status`: every pod running.
