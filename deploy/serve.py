"""Chapter 19: writes the KServe InferenceService for the champion in the Kubeflow Model Registry.

    python deploy/serve.py | kubectl apply -f -                         # the champion, all the traffic
    python deploy/serve.py --canary v5 --percent 10 | kubectl apply -f - # Chapter 20: a new version on 10%

It asks the registry which version is the champion and where its files are, and prints the YAML. It never decides
what to serve on its own: what it prints is what the registry says was approved (Chapter 16).

The canary (Chapter 20). KServe's own canaryTrafficPercent splits traffic only in Serverless mode (Knative) or, from
v0.21, through Gateway API routes. This stack runs Standard mode with no ingress, and there the field does nothing
but roll the new version out to every call: the live test measured 500 of 500 calls answered by the challenger. So
--canary leaves the champion's InferenceService as it is and prints three more things, all labelled
gift/part=canary so they can be removed together:
  - a second InferenceService, gift-lapse-risk-canary, serving the challenger;
  - a small nginx router, gift-lapse-risk-split, that sends --percent of the calls (picked at random, by request id)
    to the challenger and the rest to the champion, and names the version in a response header, X-Model-Version.
    KServe names a model after its InferenceService, so the router also renames the path for the challenger
    (/v1/models/gift-lapse-risk-canary:predict); without that, the live test's challenger answered 404;
  - its Service, and a NodePort (30083) so the labs can reach it from the kind network.
make serve without CANARY deletes them, which is the rollback.
"""
import argparse
import logging
import sys
import warnings

from model_registry import ModelRegistry

MODEL = "gift-lapse-risk"
warnings.filterwarnings("ignore", message="User access token is missing")  # no login on a laptop
ROUTER_IMAGE = "nginx:1.27.4-alpine"


def storage_uri(mr, version: str) -> str:
    uri = mr.get_model_artifact(MODEL, version).uri
    # KFP records its files as minio://bucket/path; that is the S3 protocol, so KServe reads it as s3://
    # the model file sits alone in serve/ (Chapter 10), because the XGBoost server wants one model file per folder
    return "s3://" + uri.split("://", 1)[1].rstrip("/") + "/serve"


def inference_service(name: str, version: str, champion: str, uri: str, extra_labels: str = "") -> str:
    return f"""apiVersion: serving.kserve.io/v1beta1
kind: InferenceService
metadata:
  name: {name}
  namespace: gift-serving
  labels:
    model-version: "{version}"{extra_labels}
  annotations:
    gift/champion: "{champion}"
spec:
  predictor:
    serviceAccountName: gift-serving
    minReplicas: 1
    maxReplicas: 2
    model:
      modelFormat:
        name: xgboost
      storageUri: {uri}
      resources:
        requests: {{cpu: 100m, memory: 256Mi}}
        limits: {{cpu: "1", memory: 1Gi}}"""


def router(champion: str, challenger: str, percent: int) -> str:
    return f"""apiVersion: v1
kind: ConfigMap
metadata:
  name: gift-lapse-risk-split
  namespace: gift-serving
  labels: {{gift/part: canary}}
data:
  default.conf: |
    upstream champion {{ server {MODEL}-predictor.gift-serving.svc.cluster.local:80; }}
    upstream challenger {{ server {MODEL}-canary-predictor.gift-serving.svc.cluster.local:80; }}
    split_clients "${{request_id}}" $pool {{
      {percent}% challenger;
      * champion;
    }}
    map $pool $model_version {{
      challenger "{challenger}";
      champion "{champion}";
    }}
    # KServe names each model after its InferenceService, so the challenger answers as {MODEL}-canary
    map $pool $model_name {{
      challenger "{MODEL}-canary";
      champion "{MODEL}";
    }}
    server {{
      listen 8080;
      location ~ ^/v1/models/{MODEL}(:.*)?$ {{
        proxy_pass http://$pool/v1/models/$model_name$1;
        add_header X-Model-Version $model_version always;
      }}
    }}
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: gift-lapse-risk-split
  namespace: gift-serving
  labels: {{gift/part: canary}}
spec:
  replicas: 1
  selector:
    matchLabels: {{app: gift-lapse-risk-split}}
  template:
    metadata:
      labels: {{app: gift-lapse-risk-split, gift/part: canary}}
      annotations: {{gift/split: "{champion} {100 - percent}%, {challenger} {percent}%"}}
    spec:
      containers:
        - name: nginx
          image: {ROUTER_IMAGE}
          ports: [{{containerPort: 8080}}]
          resources:
            requests: {{cpu: 10m, memory: 16Mi}}
            limits: {{cpu: 500m, memory: 64Mi}}
          volumeMounts: [{{name: conf, mountPath: /etc/nginx/conf.d}}]
      volumes: [{{name: conf, configMap: {{name: gift-lapse-risk-split}}}}]
---
apiVersion: v1
kind: Service
metadata:
  name: gift-lapse-risk-split
  namespace: gift-serving
  labels: {{gift/part: canary}}
spec:
  selector: {{app: gift-lapse-risk-split}}
  ports: [{{port: 80, targetPort: 8080}}]
---
apiVersion: v1
kind: Service
metadata:
  name: gift-lapse-risk-split-nodeport
  namespace: gift-serving
  labels: {{gift/part: canary}}
spec:
  type: NodePort
  selector: {{app: gift-lapse-risk-split}}
  ports: [{{port: 80, targetPort: 8080, nodePort: 30083}}]"""


def main(a) -> int:
    host, port = a.registry.rsplit(":", 1)
    mr = ModelRegistry(server_address=host, port=int(port), author="serve", is_secure=False, log_level=logging.ERROR)
    versions = {v.name: v for v in mr.get_model_versions(MODEL)}
    champion = next((v for v in versions.values() if v.custom_properties.get("stage") == "champion"), None)
    if champion is None:
        print("no champion in the registry: promote a version first (deploy/promote.py)", file=sys.stderr)
        return 1
    docs = [inference_service(MODEL, champion.name, champion.name, storage_uri(mr, champion.name))]
    if a.canary:
        if a.canary not in versions:
            print(f"no version {a.canary}", file=sys.stderr)
            return 1
        if a.canary == champion.name:
            print(f"{a.canary} is the champion already: nothing to test", file=sys.stderr)
            return 1
        if not 0 < a.percent < 100:
            print("--percent must be between 1 and 99", file=sys.stderr)
            return 1
        docs.append(inference_service(f"{MODEL}-canary", a.canary, champion.name, storage_uri(mr, a.canary),
                                      "\n    gift/part: canary"))
        docs.append(router(champion.name, a.canary, a.percent))
    print("\n---\n".join(docs))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", default="http://127.0.0.1:8081")
    ap.add_argument("--canary", help="a version to send part of the traffic to")
    ap.add_argument("--percent", type=int, default=10)
    sys.exit(main(ap.parse_args()))
