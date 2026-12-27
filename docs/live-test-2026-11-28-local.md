# Live test, 28 November 2026: Chapters 11, 12, 13, 16 and 22 on the laptop

The labs that the book had described but not yet run live, run on the same laptop stack as
[the first live test](live-test-2026-11-27.md) and [the labs of Chapters 14 to 24](live-test-2026-11-28-labs.md):
kind cluster `gift-kfp`, PostgreSQL `gift-postgres`, KFP 2.18.2, Model Registry v0.3.18, KServe v0.21.0, v4 the
champion at the start. Every target ran from the runner container (`docker exec kfp-anywhere-runner make ...`),
because the laptop's antivirus breaks kubectl from Windows. Nothing ran in a cloud, and nothing cost money. Every
number below is what the commands printed; the full outputs are in `labs/chNN/*.out.txt`. Times are UTC.

## What changed in the repository

| Change | Where | Why |
|---|---|---|
| `until=latest`: a first step, `resolve the dates`, turns it into the newest complete week (the newest snapshot in `gold.lapse_entities`); never cached | `pipelines/training_pipeline.py` | The weekly retrain passed no date, so every run used the default 2026-08-10 for ever |
| The weekly retrain recurring run passes `until=latest`; `make train UNTIL=... MARGIN=... CACHE=1` | `training_pipeline.py --schedule`, `Makefile` | The same |
| The contract's fourth check reads only the training rows (a LEFT JOIN of `gold.order_features` to the training rows up to `until`), and the summary reports it | `check_contract` | It read every week of `gold.order_features`, scoring weeks included |
| `ORDER BY e.customer_id, e.snapshot_date` at the end of the training query | `pipelines/lapse_pipeline.py` | Row order changed on every run (below) |
| Caching off for the dates, the contract, the gate and register; `--cache` passes `enable_caching=None` | `training_pipeline.py` | Those steps ask the world a question; and `enable_caching=True` overwrote every step's setting (below) |
| `ml.model_approvals` append-only: a trigger refuses `UPDATE`, `DELETE`, `TRUNCATE`; applied by `make up` and by `promote.py` | `deploy/model_approvals.sql`, `scripts/up.sh`, `deploy/promote.py` | The table was append-only by convention only |
| Lineage uses the date the extract recorded, not the run's parameter | `labs/ch24/lineage.py` | A run with `until=latest` would have queried with the word "latest" |
| Labs: `labs/ch11/contract_break.sh` (break and restore, with a fingerprint), `labs/ch12/row_order.py`, `labs/ch12/run_steps.py` (step states, with `CACHED` from ML Metadata) | `labs/` | To run the chapters' claims |
| No Argo CD or GitOps left: README lab table, `k8s/serving/*.yaml` comments (the InferenceService there is an example, no longer in the kustomization), `scripts/up.sh`, `deploy/promote.py`'s docstring (a person runs `make promote`, then `make serve`; nothing deploys on its own) | | The book has no GitOps tool |

`make up` ran again first (1 minute 16 seconds on the running stack), and printed
`table ml.model_approvals: there, append-only (deploy/model_approvals.sql)`.

## Chapter 11: the contract, broken on purpose

**The fourth check, before and after** (`labs/ch11/fourth_check_window.out.txt`; the step's own function, run
against PostgreSQL). On healthy data the old check (all of `gold.order_features`, 607,078 rows) read **9.1%** empty,
mostly customers with no order, who are never training rows; the 433,274 training rows are **0.0%** empty.
`contract_break.sh break scoring` emptied recency for the 120,030 rows after 2026-08-10: the old figure rose to
**28.0%**, the new one stayed 0.0% and the contract passed (2.3 s). Restored; fingerprint
`5aa19cbbdfc97f49e89f630be0399909` before and after.

**Broken data** (`contract_break_run.out.txt`): `break training` emptied recency for 2026-04-06 to 2026-08-10,
167,545 rows, 35.4% of the training rows. `make train`: run `534ab3b4` **FAILED** in 3.6 minutes, `make train` exit
code non-zero; resolve-dates 31 s, check-contract FAILED after 157 s, extract, train, evaluate and gate not started.
Log: `RuntimeError: DATA CONTRACT BROKEN: days_since_last_order is empty in 35.4% of the training rows (limit 30%)`.
Registry unchanged (v1 to v6). Restored: the same fingerprint as before.

**Too little data** (`contract_early_until.out.txt`): `make train UNTIL=2025-03-03` (9,746 rows): run `3010652c`
**FAILED** in 5.1 minutes at the contract: `DATA CONTRACT BROKEN: only 9746 training rows (expected at least 100000)`.

## Chapter 22: the weekly retrain, with `until=latest`, fired by the schedule itself

(`labs/ch22/recurring_latest.out.txt`.) The old recurring run (cron `0 0 5 * * 1`, parameters without `until`) was
deleted. The same recurring run was created with a cron for 04:25 (daily), enabled at 04:22:12, and paused again as
soon as it had started run `1b435b53` at 04:25:10. That run **SUCCEEDED** in **16.4 minutes** (resolve-dates 31 s,
contract 194 s, extract 212 s, train 171 s, evaluate 200 s, gate 34 s, register 31 s):

- `until=latest: the newest complete week in gold.lapse_entities is 2026-08-10`: the newest order is 2026-11-14
  23:58 UTC, and 90 days earlier is 2026-08-16, so 10 August is the newest Monday with a closed label window. The
  date is the old default because the data has not moved, not because the parameter was ignored.
- Contract: `433274 rows up to 2026-08-10, lapse rate 0.224, days_since_last_order empty in 0.0%`.
- `GATE PASSED: AUC 0.9105, champion v4 0.9098`; registered **v7**.

The temporary schedule was deleted and `make retrain-schedule` created the weekly one again: `gift-lapse-risk-weekly-retrain
DISABLED cron '0 0 5 * * 1' max_concurrency 1 parameters {..., 'until': 'latest'}`. `make review CANDIDATE=v7`
(`review_v7.out.txt`): test AUC +0.0007, gold +0.0006, silver +0.0011, bronze +0.0017, precision -0.0042, recall
+0.0059, 110 trees against 153. Not promoted.

## Chapter 13: the gate refusing a weak model

(`labs/ch13/gate_refusal.out.txt`.) `make train MARGIN=0 MAX_DEPTH=1 LEARNING_RATE=0.02`: run `c9ff576f`
**SUCCEEDED** in 16.2 minutes. The model used all 500 trees; test AUC **0.9085** (gold 0.9173, silver 0.8615, bronze
0.8747). `GATE FAILED: AUC 0.9085 is worse than champion v4's 0.9098`. KFP: `condition-1: SKIPPED`, no register task.
Registry still ended at v7; `ml.model_approvals` 4 rows. (With the default margin the floor would have been 0.9048,
so the same model would have passed; that was not run.)

## Chapter 12: row order, and caching timed

**Row order without `ORDER BY`** (`labs/ch12/row_order_before.out.txt`): the extract files of v4, v6 and v5 hold the
same 433,274 rows (set fingerprint `787c14111f8b`) in three different orders, **0 of 433,274 rows** at the same
position. The query run three times against unchanged tables: three orders again (0 and 6 rows in place). The plan:
`Gather`, `Workers Planned: 2`, `Parallel Hash Join`. So the order changed on every run, not only after the
full refresh the chapter had blamed.

**With `ORDER BY`** (`row_order_after.out.txt`): two queries and two pipeline extracts (v7 `1b435b53`, v8
`d9ebf8d1`): order fingerprint `4bf0c5bb10fa` every time, 433,274 of 433,274 rows in place. v7 and v8, two uncached
runs: every metric equal (test AUC 0.9105, evaluation AUC 0.9113, 110 trees) and `serve/model.bst` byte-identical
(540,264 bytes, md5 `fac043397c31ecb5321cf7dec1ab419f`); v4 and v6 differ (716,198 and 791,974 bytes). The unsorted
query took 23.6 to 28.8 s; the sorted one 49.7 and 28.4 s, both while a training run shared the laptop.

**Caching** (`caching.out.txt`, `cache_run_a.out.txt`, `cache_run_b.out.txt`): `make train CACHE=1` twice.

| Step | Run A `d9ebf8d1` | Run B `7fcdda95` |
|---|---|---|
| resolve-dates | 31 s, COMPLETE | 31 s, COMPLETE |
| check-contract | 275 s, COMPLETE | 175 s, COMPLETE |
| extract | 248 s, COMPLETE | 0 s, **CACHED** |
| train | 236 s, COMPLETE | 0 s, **CACHED** |
| evaluate | 171 s, COMPLETE | 0 s, **CACHED** |
| gate | 33 s, COMPLETE | 43 s, COMPLETE |
| register | 34 s, COMPLETE (v8) | 34 s, COMPLETE (v9, run A's files) |
| The run | **19.0 minutes** (`make train` 19m13.7s) | **6.6 minutes** (6m40.1s) |

KFP's API says SUCCEEDED for a cached step; `CACHED` comes from the step's execution in ML Metadata, which
`run_steps.py` now reads.

## What failed, and how it was fixed

1. **`enable_caching=True` overwrote the per-step settings.** KFP's client writes the run-level value over every
   top-level task (`_override_caching_options` in `kfp/client/client.py`). Run A was submitted that way: its stored
   spec has caching on for check-contract, gate and resolve-dates. Nothing was wrongly reused in run A, because no
   earlier run had cached them. Fix: `--cache` passes `enable_caching=None`; run B's spec shows them off, and they
   ran.
2. **Python on Windows wrote CRLF** into four edited files (`Path.write_text`); converted back to LF before any run.
   `versions.env` had CRLF in the working copy (not in git), which broke `make check` in the runner; converted to LF.
3. **psql in the runner needs `PGPASSWORD`**: the first count for the early-`until` test failed with
   `fe_sendauth: no password supplied`; it was run again in the database container (9,746) and the output file
   corrected.
4. **Small script errors while capturing outputs** (nested f-string quotes on Python 3.11, a step-list printer that
   could not print a step that never started): fixed, and the commands run again; each output file says what it
   holds. `docker exec` merges stdout and stderr out of order, so in `labs/ch16/rollback_v5_v4.out.txt` the `time`
   lines are placed after the next echo; the file says which belongs to which.

## Chapter 16: append-only approvals, and a rollback

**Append-only** (`labs/ch16/append_only.out.txt`), as `gift`, the superuser and owner: `UPDATE`, `DELETE` and
`TRUNCATE` each refused with `model_approvals is append-only: ... is refused (correct a mistake with a new row)`; 4
rows before and after, none edited. `REVOKE` was not used: it does not bind an owner or a superuser, and the scripts
use `gift`.

**A promotion and its rollback** (`labs/ch16/rollback_v5_v4.out.txt`), between two versions whose files exist:
`make promote VERSION=v5` (v5 0.9102 against v4 0.9098; `registry: v5 is champion, v4 retired`; approval recorded),
`make serve`, `make call`: `champion v5: 200 calls; latency median 5.2 ms, 95th percentile 7.7 ms`. Then the rollback,
`make promote VERSION=v4 REASON="rollback: ..."` (`registry: v4 is champion, v5 retired`), `make serve`, `make call`:
`champion v4: 200 calls; latency median 4.3 ms, 95th percentile 7.4 ms`. Promotions 1.9 s and 1.5 s; serve 12.7 s
and 6.2 s. The inserts went through the trigger, as designed: `ml.model_approvals` now has **6 rows**, the last two
05:27:19 (v5 replacing v4) and 05:27:43 (v4 replacing v5). `make lineage` afterwards follows v4 to the rollback row.

## Left at the end

- v4 champion and served on 100%; v5 retired; v6, v7, v8, v9 candidates.
- `ml.model_approvals`: 6 rows, with the append-only trigger.
- Both recurring runs paused; the retrain one with `until=latest`.
- gold exactly as before both breaks (fingerprint checked); `lab_backup` schema dropped.
- `make status`: every pod running. `make lint`, `make check` and all four pipelines compiling: passed.
