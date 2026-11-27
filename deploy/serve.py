"""Chapter 19: writes the KServe InferenceService for the champion in the Kubeflow Model Registry.

    python deploy/serve.py | kubectl apply -f -                         # the champion, all the traffic
    python deploy/serve.py --canary v2 --percent 10 | kubectl apply -f - # Chapter 20: a new version on 10%

It asks the registry which version is the champion and where its files are, and prints the YAML. It never decides
what to serve on its own: what it prints is what the registry says was approved (Chapter 16).
"""
import argparse
import sys

from model_registry import ModelRegistry

MODEL = "gift-lapse-risk"


def storage_uri(mr, version: str) -> str:
    uri = mr.get_model_artifact(MODEL, version).uri
    # KFP records its files as minio://bucket/path; that is the S3 protocol, so KServe reads it as s3://
    # the model file sits alone in serve/ (Chapter 10), because the XGBoost server wants one model file per folder
    return "s3://" + uri.split("://", 1)[1].rstrip("/") + "/serve"


def main(a) -> int:
    host, port = a.registry.rsplit(":", 1)
    mr = ModelRegistry(server_address=host, port=int(port), author="serve", is_secure=False)
    versions = {v.name: v for v in mr.get_model_versions(MODEL)}
    champion = next((v for v in versions.values() if v.custom_properties.get("stage") == "champion"), None)
    if champion is None:
        print("no champion in the registry: promote a version first (deploy/promote.py)", file=sys.stderr)
        return 1
    version = a.canary or champion.name
    if version not in versions:
        print(f"no version {version}", file=sys.stderr)
        return 1
    canary = f"\n    canaryTrafficPercent: {a.percent}" if a.canary else ""
    print(f"""apiVersion: serving.kserve.io/v1beta1
kind: InferenceService
metadata:
  name: gift-lapse-risk
  namespace: gift-serving
  labels:
    model-version: "{version}"
  annotations:
    gift/champion: "{champion.name}"
spec:
  predictor:
    serviceAccountName: gift-serving{canary}
    minReplicas: 1
    maxReplicas: 2
    model:
      modelFormat:
        name: xgboost
      storageUri: {storage_uri(mr, version)}
      resources:
        requests: {{cpu: 100m, memory: 256Mi}}
        limits: {{cpu: "1", memory: 1Gi}}""")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default="http://127.0.0.1:8081")
    ap.add_argument("--canary", help="a version to send part of the traffic to")
    ap.add_argument("--percent", type=int, default=10)
    sys.exit(main(ap.parse_args()))
