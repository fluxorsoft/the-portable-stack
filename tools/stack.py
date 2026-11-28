"""Small helpers the lab scripts share: the registry, the champion, its files, and the database.

Not run on its own. The labs import it:

    from tools.stack import champion, connect, model_file, registry

The addresses come from the command line of each lab (the Makefile passes them), and the database from GIFT_PG_HOST,
GIFT_PG_PORT and GIFT_PG_PASSWORD, as for the other scripts.
"""
import logging
import os
import urllib.parse
import urllib.request
import warnings

import pandas as pd
import psycopg
from model_registry import ModelRegistry

# The registry client warns about a missing token and a port that is not 80 on every call; neither applies here
warnings.filterwarnings("ignore", message="User access token is missing")

MODEL = "gift-lapse-risk"
CATEGORICAL = ["country", "loyalty_tier"]


def registry(address: str, author: str = "labs") -> ModelRegistry:
    host, port = address.rsplit(":", 1)
    return ModelRegistry(server_address=host, port=int(port), author=author, is_secure=False,
                         log_level=logging.ERROR)


def versions(mr: ModelRegistry) -> dict:
    return {v.name: v for v in mr.get_model_versions(MODEL)}


def champion(mr: ModelRegistry):
    found = [v for v in mr.get_model_versions(MODEL) if v.custom_properties.get("stage") == "champion"]
    if not found:
        raise SystemExit("no champion in the registry: promote a version first (deploy/promote.py)")
    return found[0]


def model_file(kfp_host: str, uri: str, name: str) -> bytes:
    """One file of a model the registry points at (minio://mlpipeline/...), read through the KFP UI's artifact
    download (/artifacts/get), so a laptop needs no access to the store itself. On a shared cluster, put a login
    in front of the KFP UI: this download has none in standalone mode."""
    bucket, key = uri.split("://", 1)[1].split("/", 1)
    query = urllib.parse.urlencode({"source": "minio", "namespace": "kubeflow", "bucket": bucket,
                                    "key": key.rstrip("/") + "/" + name})
    with urllib.request.urlopen(f"{kfp_host}/artifacts/get?{query}", timeout=60) as r:
        return r.read()


def connect(dbname: str = "gift") -> psycopg.Connection:
    return psycopg.connect(host=os.environ.get("GIFT_PG_HOST", "localhost"),
                           port=int(os.environ.get("GIFT_PG_PORT", "55432")), dbname=dbname, user="gift",
                           password=os.environ.get("GIFT_PG_PASSWORD", "gift-dev-only"))


def query(conn: psycopg.Connection, sql: str, params: dict | None = None) -> pd.DataFrame:
    cur = conn.execute(sql, params or {})
    df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    for c in df.columns:  # PostgreSQL's exact numbers arrive as Decimal; the model wants plain floats
        if df[c].dtype == object and c not in ("customer_id", "country", "loyalty_tier", "snapshot_date", "score_week"):
            df[c] = pd.to_numeric(df[c])
    return df


def model_inputs(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """The model's inputs, in the order the champion was trained with (its columns.json, also in the registry)."""
    drop = [c for c in ("customer_id", "snapshot_date", "lapsed") if c in df.columns]
    return pd.get_dummies(df.drop(columns=drop), columns=CATEGORICAL, dtype=float) \
        .reindex(columns=columns, fill_value=0.0).astype(float)


def run_metrics(run_id: str) -> dict:
    """Every metric a KFP run logged (all its steps), from ML Metadata. KFP keeps ML Metadata in its own MySQL
    (database metadb); standalone KFP has no API that returns a v2 run's metrics, so this asks MySQL, through
    kubectl exec. KUBECTL can set the kubectl command (the Makefile passes its own)."""
    import re
    import shlex
    import subprocess
    if not re.fullmatch(r"[0-9a-f-]{36}", run_id):  # it goes into SQL: only a run id, nothing else
        raise ValueError(f"not a KFP run id: {run_id!r}")
    sql = ("SELECT ap.name, COALESCE(ap.double_value, ap.int_value) FROM metadb.Context c "
           "JOIN metadb.Attribution at ON at.context_id = c.id JOIN metadb.Artifact a ON a.id = at.artifact_id "
           "JOIN metadb.Type t ON t.id = a.type_id JOIN metadb.ArtifactProperty ap ON ap.artifact_id = a.id "
           f"WHERE c.name = '{run_id}' AND t.name = 'system.Metrics' "
           "AND COALESCE(ap.double_value, ap.int_value) IS NOT NULL")
    kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl"))
    out = subprocess.run([*kubectl, "-n", "kubeflow", "exec", "deploy/mysql", "--", "mysql", "-u", "root", "-N", "-e",
                          sql], check=True, capture_output=True, text=True).stdout
    return {name: float(value) for name, value in (line.split("\t") for line in out.splitlines() if line)}
