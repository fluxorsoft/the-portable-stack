"""Chapter 24: follow the champion back to the data it learned from, one link at a time.

    python labs/ch24/lineage.py --registry http://127.0.0.1:8081 --kfp http://127.0.0.1:8080      (make lineage)

The chain an auditor asks for: which model is served, who approved it and why (ml.model_approvals), which pipeline
run trained it and with which settings (KFP), which training data that run read (the extract step's artifact in ML
Metadata), and the exact SQL behind that data, with the tables it read. Then a check that the data is still what it
was: the same query today counts the same rows. And forward: which weekly lists that model has scored. Every link is
a record the stack kept on its own; nothing here depends on anyone's memory.
"""
import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path

from kfp import Client

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "pipelines")]
from tools.stack import champion, connect, registry  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--registry", default="http://127.0.0.1:8081")
ap.add_argument("--kfp", default="http://127.0.0.1:8080")
a = ap.parse_args()


def mlmd(sql: str) -> list[list[str]]:
    """Rows from KFP's ML Metadata, in its MySQL database metadb (kubectl exec; KUBECTL sets the command)."""
    import os
    kubectl = shlex.split(os.environ.get("KUBECTL", "kubectl"))
    out = subprocess.run([*kubectl, "-n", "kubeflow", "exec", "deploy/mysql", "--", "mysql", "-u", "root", "-N",
                          "-e", sql], check=True, capture_output=True, text=True).stdout
    return [line.split("\t") for line in out.splitlines() if line]


# 1. what is served, and the registry's record of it
mr = registry(a.registry, author="lineage")
champ = champion(mr)
art = mr.get_model_artifact("gift-lapse-risk", champ.name)
p = champ.custom_properties
print(f"1. champion: gift-lapse-risk {champ.name} (registry id {champ.id}), stage {p['stage']}, test AUC "
      f"{p['test_roc_auc']}")
print(f"   files: {art.uri}")

# 2. who approved it, when and why
with connect() as conn:
    row = conn.execute("""SELECT promoted_at, approved_by, reason, candidate_auc, replaced, replaced_auc
        FROM ml.model_approvals WHERE version = %s ORDER BY promoted_at DESC LIMIT 1""", (champ.name,)).fetchone()
print(f"2. approved {row[0]:%Y-%m-%d %H:%M} UTC by {row[1]}; reason: {row[2]}")
print(f"   test AUC {row[3]:.4f}" + (f", replacing {row[4]} at {row[5]:.4f}" if row[4] else ""))

# 3. the pipeline run that trained it, and its settings
run_id = p["pipeline_run"]
client = Client(host=a.kfp)
run = client.get_run(run_id)
spec = run.pipeline_spec
spec = spec.get("pipeline_spec", spec)  # with Kubernetes settings (the secret), the spec comes wrapped
defaults = {k: v.get("defaultValue") for k, v in spec["root"]["inputDefinitions"]["parameters"].items()}
given = dict(run.runtime_config.parameters or {})
settings = {**defaults, **given}
print(f"3. trained by KFP run {run_id}")
print(f"   '{run.display_name}', {run.state}, {run.created_at:%Y-%m-%d %H:%M} to {run.finished_at:%H:%M} UTC, "
      f"pipeline '{spec['pipelineInfo']['name']}'")
print("   settings: " + ", ".join(f"{k}={settings[k]}" + ("" if k in given else " (default)")
                                  for k in sorted(settings)))

# 4. the training data that run read: the extract step's Dataset artifact in ML Metadata
rows = mlmd(f"""SELECT a.uri, ap.name, COALESCE(ap.string_value, ap.double_value, ap.int_value)
    FROM metadb.Context c JOIN metadb.Attribution at ON at.context_id = c.id
    JOIN metadb.Artifact a ON a.id = at.artifact_id JOIN metadb.Type t ON t.id = a.type_id
    LEFT JOIN metadb.ArtifactProperty ap ON ap.artifact_id = a.id AND ap.name IN ('rows', 'until')
    WHERE c.name = '{run_id}' AND t.name = 'system.Dataset'""")
uri = rows[0][0]
meta = {r[1]: r[2] for r in rows if r[1] != "NULL"}
print(f"4. training data: {float(meta['rows']):.0f} rows up to {meta['until']}")
print(f"   file: {uri}")

# 5. the exact SQL behind it, from the run's own pipeline spec (what ran, not what the repository says today)
sql = spec["root"]["dag"]["tasks"]["extract"]["inputs"]["parameters"]["sql"]["runtimeValue"]["constant"]
tables = sorted(set(re.findall(r"\b(gold\.\w+)", sql)))
print(f"5. the query ({len(sql.strip().splitlines())} lines) read {', '.join(tables)}:")
for line in sql.strip().splitlines()[:3]:
    print(f"     {line}")
print("     ...")
# the date the extract really used, from its artifact: a run with until=latest resolved it when it started
until = meta.get("until", settings["until"])
where = next(line for line in sql.strip().splitlines() if line.startswith("WHERE"))
print(f"     {where}    -- until = {until}" + (f" (the run asked for {settings['until']})"
                                                if settings["until"] != until else ""))

# 6. is the data still what it was? The same query, counted again today
with connect() as conn:
    now = conn.execute(f"SELECT count(*) FROM ({sql}) q", {"until": until}).fetchone()[0]
same = "the same" if now == int(float(meta["rows"])) else "DIFFERENT: the gold tables changed since training"
print(f"6. the same query today: {now} rows, {same}")

# 7. and forward: what that model has scored
with connect() as conn:
    lists = conn.execute("""SELECT score_week, count(*), min(scored_at), max(pipeline_run)
        FROM ml.weekly_at_risk WHERE model_version = %s GROUP BY 1 ORDER BY 1""", (champ.name,)).fetchall()
for week, n, at, prun in lists:
    print(f"7. weekly list {week}: {n} customers, scored {at:%Y-%m-%d %H:%M} UTC by run {prun}")
if not lists:
    print("7. no weekly list scored by this version yet")
