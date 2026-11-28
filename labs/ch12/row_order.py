"""Chapter 12: is the training extract the same rows, in the same order, every time?

    python labs/ch12/row_order.py --kfp http://127.0.0.1:8080 RUN_ID RUN_ID ...   the extract files of KFP runs
    python labs/ch12/row_order.py --query 2                                       the training query, run twice now

For each KFP run it finds the extract step's file (its Dataset artifact in ML Metadata), reads it through the KFP UI's
artifact download, and prints two fingerprints: one of the rows as a set (sorted first, so order does not count) and
one of the rows in the order the file holds them. Two runs with the same set fingerprint read the same data; two runs
with the same order fingerprint also handed it to the model in the same order. With --query it runs the pipeline's
TRAINING_SQL against PostgreSQL itself, N times, and prints the same two fingerprints for each.
"""
import argparse
import hashlib
import io
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "pipelines")]
from lapse_pipeline import TRAINING_SQL  # noqa: E402  the pipeline's own SQL
from tools.stack import connect, model_file, query  # noqa: E402


def mlmd(sql: str) -> list[list[str]]:
    kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl"))
    out = subprocess.run([*kubectl, "-n", "kubeflow", "exec", "deploy/mysql", "--", "mysql", "-u", "root", "-N",
                          "-e", sql], check=True, capture_output=True, text=True).stdout
    return [line.split("\t") for line in out.splitlines() if line]


def extract_uri(run_id: str) -> str:
    if len(run_id) != 36 or any(ch not in "0123456789abcdef-" for ch in run_id):
        raise SystemExit(f"not a KFP run id: {run_id!r}")
    rows = mlmd(f"""SELECT a.uri FROM metadb.Context c JOIN metadb.Attribution at ON at.context_id = c.id
        JOIN metadb.Artifact a ON a.id = at.artifact_id JOIN metadb.Type t ON t.id = a.type_id
        WHERE c.name = '{run_id}' AND t.name = 'system.Dataset'""")
    if not rows:
        raise SystemExit(f"run {run_id}: no extract file in ML Metadata")
    return rows[0][0]


def fingerprints(df: pd.DataFrame) -> tuple[str, str]:
    df = df.copy()
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"]).dt.strftime("%Y-%m-%d")
    h = pd.util.hash_pandas_object(df.astype(str), index=False).to_numpy()
    as_set = hashlib.sha256(sorted(h.tolist()).__repr__().encode()).hexdigest()[:12]
    in_order = hashlib.sha256(h.tobytes()).hexdigest()[:12]
    return as_set, in_order


def show(name: str, df: pd.DataFrame, first: pd.DataFrame | None) -> pd.DataFrame:
    as_set, in_order = fingerprints(df)
    key = df["customer_id"].astype(str) + "/" + pd.to_datetime(df["snapshot_date"]).dt.strftime("%Y-%m-%d")
    line = f"{name}: {len(df)} rows; rows as a set {as_set}; rows in file order {in_order}; first row {key.iloc[0]}"
    if first is not None:
        same = (key.to_numpy() == first.to_numpy()).sum() if len(key) == len(first) else 0
        line += f"; {same} of {len(df)} rows at the same position as in the first"
    print(line)
    return key


ap = argparse.ArgumentParser()
ap.add_argument("--kfp", default="http://127.0.0.1:8080")
ap.add_argument("--query", type=int, default=0, help="run the training query N times instead")
ap.add_argument("--until", default="2026-08-10")
ap.add_argument("runs", nargs="*")
a = ap.parse_args()

first = None
if a.query:
    print("the training query's last lines:", " ".join(TRAINING_SQL.strip().splitlines()[-2:]))
    for i in range(a.query):
        t0 = time.perf_counter()
        with connect() as conn:
            df = query(conn, TRAINING_SQL, {"until": a.until})
        key = show(f"query {i + 1} ({time.perf_counter() - t0:.1f} s)", df, first)
        first = key if first is None else first
for run_id in a.runs:
    uri = extract_uri(run_id)
    df = pd.read_parquet(io.BytesIO(model_file(a.kfp, uri.rsplit("/", 1)[0], uri.rsplit("/", 1)[1])))
    key = show(f"run {run_id[:8]} extract", df, first)
    first = key if first is None else first
