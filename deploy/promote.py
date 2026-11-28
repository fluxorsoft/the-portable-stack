"""Chapter 16: promotes a model version to champion in the Kubeflow Model Registry, with a person's approval.

    python deploy/promote.py --version v1 --approved-by "Priya (retention lead)" --reason "reviewed the test results"

What it does, in order, stopping at the first failure:
  1. the gate again: the version must reach the floor and not be worse than today's champion by more than the
     tolerance (the pipeline checked this too, but promotion must never trust that it was run);
  2. marks the old champion "retired" and this version "champion", with who approved it and why;
  3. adds a row to ml.model_approvals in PostgreSQL, a table that is only ever added to: a trigger refuses UPDATE,
     DELETE and TRUNCATE (deploy/model_approvals.sql, which this script applies first, as scripts/up.sh does).
A person runs it, and nothing is deployed by it: KServe changes only when a person then runs make serve (Chapter 19).
In this book nothing deploys on its own, on the laptop or anywhere else; CI (Chapter 23) only checks the code.
--registry is the registry's address (kubectl -n kubeflow port-forward svc/model-registry-service 8081:8080).
"""
import argparse
import datetime as dt
import os
import sys
from pathlib import Path

import psycopg
from model_registry import ModelRegistry

MODEL = "gift-lapse-risk"
APPROVALS_SQL = Path(__file__).with_name("model_approvals.sql")
FLOOR, TOLERANCE = 0.85, 0.005


def main(a) -> int:
    host, port = a.registry.rsplit(":", 1)
    mr = ModelRegistry(server_address=host, port=int(port), author=a.approved_by, is_secure=False)
    versions = {v.name: v for v in mr.get_model_versions(MODEL)}
    if a.version not in versions:
        print(f"REFUSED: {MODEL} has no version {a.version} (it has: {', '.join(sorted(versions)) or 'none'})")
        return 1
    cand = versions[a.version]
    cand_auc = float(cand.custom_properties["test_roc_auc"])
    champ = next((v for v in versions.values() if v.custom_properties.get("stage") == "champion"), None)
    champ_auc = float(champ.custom_properties["test_roc_auc"]) if champ else None
    print(f"candidate {MODEL} {cand.name}: test AUC {cand_auc:.4f}")
    print("champion: " + (f"{champ.name}, test AUC {champ_auc:.4f}" if champ else "none yet"))
    if champ is not None and champ.name == cand.name:
        print("NOTHING TO DO: this version is already the champion")
        return 0
    if cand_auc < FLOOR:
        print(f"REFUSED: below the floor of {FLOOR}")
        return 1
    if champ_auc is not None and cand_auc + TOLERANCE < champ_auc:
        print(f"REFUSED: worse than the champion by more than {TOLERANCE}")
        return 1

    now = dt.datetime.now(dt.UTC)
    if champ is not None:
        champ.custom_properties["stage"] = "retired"
        champ.custom_properties["retired_at"] = now.isoformat(timespec="seconds")
        mr.update(champ)
    cand.custom_properties.update({"stage": "champion", "approved_by": a.approved_by, "reason": a.reason,
                                   "promoted_at": now.isoformat(timespec="seconds")})
    mr.update(cand)
    print(f"registry: {cand.name} is champion" + (f", {champ.name} retired" if champ else ""))

    with psycopg.connect(host=a.db_host, port=a.db_port, dbname="gift", user="gift",
                         password=os.environ.get("GIFT_PG_PASSWORD", "gift-dev-only")) as conn:
        conn.execute(APPROVALS_SQL.read_text())  # the table and its append-only trigger, if they are not there yet
        conn.execute("INSERT INTO ml.model_approvals VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                     (now, MODEL, cand.name, champ.name if champ else None, a.approved_by, a.reason, cand_auc, champ_auc))
    print("approval recorded in ml.model_approvals")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True)
    ap.add_argument("--approved-by", required=True)
    ap.add_argument("--reason", required=True)
    ap.add_argument("--registry", default="http://127.0.0.1:8081")
    ap.add_argument("--db-host", default=os.environ.get("GIFT_PG_HOST", "localhost"))  # the toolbox: gift-postgres
    ap.add_argument("--db-port", type=int, default=int(os.environ.get("GIFT_PG_PORT", "55432")))
    sys.exit(main(ap.parse_args()))
