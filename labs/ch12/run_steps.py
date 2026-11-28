"""Chapter 12: the steps of KFP runs, side by side: each step's state, whether KFP reused it from its cache, and how
long it took.

    python labs/ch12/run_steps.py --kfp http://127.0.0.1:8080 RUN_ID [RUN_ID ...]

It reads the run from KFP's API (/apis/v2beta1/runs/<id>) and keeps one line per pipeline step. KFP lists each step
several times (its driver, its executor, and a copy for the loop it may be in); this keeps the step itself. The API
says SUCCEEDED for a step it took from the cache, so the last column comes from ML Metadata (Chapter 12): the
step's execution there is COMPLETE when it ran and CACHED when it was reused. That needs kubectl (KUBECTL sets the
command); without it the column is left out.
"""
import argparse
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import urllib.request

SKIP = ("driver", "executor", "root", "condition-")
ORDER = ["resolve-dates", "check-contract", "extract", "train", "evaluate", "gate", "register"]
MLMD_STATE = {"1": "NEW", "2": "RUNNING", "3": "COMPLETE", "4": "FAILED", "5": "CACHED", "6": "CANCELED"}


def when(s: str | None) -> dt.datetime | None:
    t = dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    return t if t and t.year > 2000 else None  # a step that has not ended has an end time of 1970 or year 1


def mlmd_states(run_id: str) -> dict:
    """task name -> COMPLETE or CACHED (and so on), from ML Metadata's MySQL, through kubectl exec."""
    if not re.fullmatch(r"[0-9a-f-]{36}", run_id):
        return {}
    sql = ("SELECT ep.string_value, e.last_known_state FROM metadb.Context c "
           "JOIN metadb.Association a ON a.context_id = c.id JOIN metadb.Execution e ON e.id = a.execution_id "
           "JOIN metadb.ExecutionProperty ep ON ep.execution_id = e.id AND ep.name = 'task_name' "
           f"WHERE c.name = '{run_id}'")
    kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl"))
    try:
        out = subprocess.run([*kubectl, "-n", "kubeflow", "exec", "deploy/mysql", "--", "mysql", "-u", "root", "-N",
                              "-e", sql], check=True, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {name: MLMD_STATE.get(state, state) for name, state in (line.split("\t") for line in out.splitlines()
                                                                    if line.count("\t") == 1)}


def steps(kfp: str, run_id: str) -> tuple[dict, list]:
    with urllib.request.urlopen(f"{kfp}/apis/v2beta1/runs/{run_id}", timeout=60) as r:
        run = json.load(r)
    seen, out = set(), []
    for t in sorted(run["run_details"]["task_details"], key=lambda t: t.get("start_time") or ""):
        name = t.get("display_name") or ""
        if not name or name.endswith("(0)") or name.startswith(SKIP) or "-driver" in name or name in seen:
            continue
        if name.startswith(run.get("display_name", "?")[:10]):  # the run's own node
            continue
        seen.add(name)
        start, end = when(t.get("start_time")), when(t.get("end_time"))
        out.append((name, t.get("state"), (end - start).total_seconds() if start and end else None))
    return run, sorted(out, key=lambda r: ORDER.index(r[0]) if r[0] in ORDER else len(ORDER))


ap = argparse.ArgumentParser()
ap.add_argument("--kfp", default="http://127.0.0.1:8080")
ap.add_argument("runs", nargs="+")
a = ap.parse_args()
for run_id in a.runs:
    run, rows = steps(a.kfp, run_id)
    states = mlmd_states(run_id)
    start, end = when(run.get("created_at")), when(run.get("finished_at"))
    took = f"{(end - start).total_seconds() / 60:.1f} minutes" if start and end else "still running"
    print(f"run {run_id}  '{run['display_name']}'  {run['state']}  {took}"
          + (f"  (created {start:%Y-%m-%d %H:%M:%S}, finished {end:%H:%M:%S} UTC)" if end else ""))
    for name, state, secs in rows:
        took = f"{secs:6.0f} s" if state and secs is not None else "        "
        print(f"  {name:<14} {state or 'not started':<11} {took}   {states.get(name, '')}".rstrip())
